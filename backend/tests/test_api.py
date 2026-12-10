"""Integration and database integrity tests for MediSync AI."""

from datetime import date, timedelta

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import seed_database
from app.db.session import get_db
from app.main import create_application
from app.models import (
    AuditLog,
    ColdChainReading,
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    Medicine,
)
from app.services.csv_import_service import validate_csv_payload

TEST_DEMO_PASSWORD = "SyntheticTestOnly!2026"


@pytest.fixture(scope="module")
def db_session_factory(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("db")
    db_file = tmp_path / "test_medisync.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    with SessionFactory() as db:
        assert seed_database(db, demo_password=TEST_DEMO_PASSWORD) is True

    return SessionFactory


@pytest.fixture()
def client(db_session_factory, monkeypatch):
    from app.core.config import get_settings
    from app.api.routes.auth import reset_login_rate_limits

    get_settings.cache_clear()
    reset_login_rate_limits()
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    app = create_application()

    def override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client


def test_seed_idempotency_and_minimum_counts(db_session_factory):
    with db_session_factory() as db:
        assert seed_database(db) is False  # Rerunning seed must be a safe no-op
        assert db.scalar(select(func.count(Facility.id))) == 5
        assert db.scalar(select(func.count(Medicine.id))) == 15
        assert db.scalar(select(func.count(InventoryBatch.id))) >= 55
        # 5 facilities * 15 medicines * 90 days = 6,750 consumption records
        assert db.scalar(select(func.count(ConsumptionRecord.id))) == 6750


def test_foreign_key_and_quantity_constraints(db_session_factory):
    with db_session_factory() as db:
        bad_batch = InventoryBatch(
            facility_id=9999,
            medicine_id=1,
            batch_number="BN-BAD-FK",
            manufacturing_date=date.today() - timedelta(days=30),
            expiry_date=date.today() + timedelta(days=90),
            received_date=date.today(),
            initial_quantity=100,
            available_quantity=100,
            reserved_quantity=0,
            unit_cost=10.0,
            storage_location="Vault A1",
            batch_status="ACTIVE",
        )
        db.add(bad_batch)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def _auth_headers(
    client: TestClient,
    email: str = "admin@medisync-tn.org",
    password: str = TEST_DEMO_PASSWORD,
) -> dict[str, str]:
    login_res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_all_required_api_endpoints(client: TestClient):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/facilities").status_code == 401

    headers = _auth_headers(client)

    fac_res = client.get("/api/facilities?limit=10&offset=0", headers=headers)
    assert fac_res.status_code == 200
    assert fac_res.json()["total"] == 5

    med_res = client.get("/api/medicines?limit=20&offset=0", headers=headers)
    assert med_res.status_code == 200
    assert med_res.json()["total"] == 15

    inv_res = client.get("/api/inventory?limit=10&offset=0", headers=headers)
    assert inv_res.status_code == 200
    inv_data = inv_res.json()
    assert inv_data["total"] >= 55
    first_id = inv_data["items"][0]["id"]

    item_res = client.get(f"/api/inventory/{first_id}", headers=headers)
    assert item_res.status_code == 200
    assert item_res.json()["id"] == first_id

    cons_res = client.get("/api/consumption?days=90&limit=50", headers=headers)
    assert cons_res.status_code == 200
    assert cons_res.json()["total_records"] == 6750
    assert len(cons_res.json()["daily_totals"]) == 90

    ship_res = client.get("/api/shipments", headers=headers)
    assert ship_res.status_code == 200
    assert any(s["shipment_status"] == "DELAYED" for s in ship_res.json()["items"])

    cc_res = client.get("/api/cold-chain/readings", headers=headers)
    assert cc_res.status_code == 200
    cc_data = cc_res.json()
    assert cc_data["excursion_count"] >= 3
    statuses = {r["alert_status"] for r in cc_data["items"]}
    assert {"NORMAL", "WARNING", "CRITICAL"}.issubset(statuses)

    notif_res = client.get("/api/notifications", headers=headers)
    assert notif_res.status_code == 200
    assert notif_res.json()["total"] >= 4


def test_smart_search_and_summary(client: TestClient):
    headers = _auth_headers(client)
    res = client.get("/api/inventory?search=Amoxicillin", headers=headers)
    assert res.status_code == 200
    assert res.json()["total"] >= 3

    sum_res = client.get("/api/inventory/summary", headers=headers)
    assert sum_res.status_code == 200
    summary = sum_res.json()
    assert summary["total_facilities"] == 5
    assert summary["total_medicines"] == 15
    assert summary["cold_chain_excursions"] >= 3
    assert summary["pending_procurement_recommendations"] == 0


def test_transaction_safe_adjustment_and_audit_trail(client: TestClient, db_session_factory):
    headers = _auth_headers(client)
    inv = client.get("/api/inventory?search=BN-CHE-AMX-01", headers=headers).json()
    batch_id = inv["items"][0]["id"]

    # Negative stock adjustment must be rejected cleanly
    bad = client.patch(
        f"/api/inventory/{batch_id}/adjust",
        json={"available_delta": -5000, "reserved_delta": 0, "reason": "Over-dispense test"},
        headers=headers,
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "NEGATIVE_STOCK_NOT_ALLOWED"

    # Valid adjustment updates quantity and writes an immutable AuditLog entry
    ok = client.patch(
        f"/api/inventory/{batch_id}/adjust",
        json={"available_delta": -10, "reserved_delta": 5, "reason": "Emergency ER allocation"},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["available_quantity"] == 80
    assert ok.json()["reserved_quantity"] == 15

    with db_session_factory() as db:
        logs = db.scalars(
            select(AuditLog).where(
                AuditLog.entity_type == "InventoryBatch",
                AuditLog.entity_id == batch_id,
                AuditLog.action == "ADJUST_STOCK",
            )
        ).all()
        assert len(logs) == 1


def test_validation_errors_and_csv_foundation(client: TestClient, db_session_factory):
    headers = _auth_headers(client)
    assert client.get("/api/facilities/99999", headers=headers).status_code == 404

    today = date.today()
    bad_batch = {
        "facility_id": 1,
        "medicine_id": 1,
        "batch_number": "BN-INVALID-DATE",
        "manufacturing_date": today.isoformat(),
        "expiry_date": (today - timedelta(days=2)).isoformat(),
        "received_date": today.isoformat(),
        "initial_quantity": 100,
        "available_quantity": 100,
        "reserved_quantity": 0,
        "unit_cost": 5.0,
        "storage_location": "Vault A1",
    }
    assert client.post("/api/inventory", json=bad_batch, headers=headers).status_code == 422

    with db_session_factory() as db:
        missing_col_csv = "facility_code,medicine_code\nTN-CHE-001,MED-AMX-001\n"
        res_missing = validate_csv_payload(db, "consumption", missing_col_csv)
        assert not res_missing.is_valid
        assert res_missing.errors[0].code == "MISSING_MANDATORY_COLUMNS"

        bad_rows_csv = (
            "facility_code,medicine_code,consumption_date,quantity_consumed\n"
            "UNKNOWN-FAC,UNKNOWN-MED,not-a-date,-15\n"
        )
        res_bad = validate_csv_payload(db, "consumption", bad_rows_csv)
        codes = {e.code for e in res_bad.errors}
        assert {
            "UNKNOWN_FACILITY_CODE",
            "UNKNOWN_MEDICINE_CODE",
            "INVALID_DATE",
            "NEGATIVE_QUANTITY",
        }.issubset(codes)


def test_facility_scoped_medicine_stock_and_cold_chain_batch_binding(
    client: TestClient, db_session_factory
):
    headers = _auth_headers(
        client,
        email="inventory.coimbatore@medisync-tn.org",
    )
    medicines = client.get("/api/medicines?search=MED-AMX-001", headers=headers)
    assert medicines.status_code == 200
    medicine = medicines.json()["items"][0]

    batches = client.get(
        f"/api/inventory?medicine_id={medicine['id']}&limit=200",
        headers=headers,
    )
    assert batches.status_code == 200
    own_batches = batches.json()["items"]
    assert own_batches
    assert medicine["total_available_units"] == sum(
        batch["available_quantity"] for batch in own_batches
    )
    assert medicine["facilities_stocking"] == 1

    detail = client.get(f"/api/medicines/{medicine['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["total_available_units"] == medicine["total_available_units"]

    batch = own_batches[0]
    with db_session_factory() as db:
        before_count = db.query(ColdChainReading).count()

    mismatch = client.post(
        "/api/cold-chain/readings",
        json={
            "facility_id": batch["facility_id"] + 1,
            "inventory_batch_id": batch["id"],
            "temperature": 10.0,
        },
        headers=headers,
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "FACILITY_BATCH_MISMATCH"

    with db_session_factory() as db:
        assert db.query(ColdChainReading).count() == before_count


def test_login_attempts_are_rate_limited(client: TestClient):
    from app.api.routes.auth import reset_login_rate_limits
    from app.core.config import get_settings

    reset_login_rate_limits()
    limit = get_settings().login_rate_limit_per_minute
    for _ in range(limit):
        response = client.post(
            "/api/auth/login",
            json={"email": "unknown@medisync-tn.org", "password": "wrong-password"},
        )
        assert response.status_code == 401

    limited = client.post(
        "/api/auth/login",
        json={"email": "unknown@medisync-tn.org", "password": "wrong-password"},
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "LOGIN_RATE_LIMITED"


def test_production_settings_require_a_strong_secret_and_disable_seeding():
    from app.core.config import Settings

    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(app_env="production", secret_key="", seed_on_startup=False)

    with pytest.raises(ValueError, match="seeding"):
        Settings(app_env="production", secret_key="s" * 40, seed_on_startup=True)

    settings = Settings(
        app_env="production",
        secret_key="s" * 40,
        seed_on_startup=False,
    )
    assert settings.app_env == "production"
