"""Isolated comprehensive tests for Step F: Intelligent Procurement Recommendation Engine."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import math

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.migrations import initialize_schema
from app.db.session import get_db
from app.main import create_application
from app.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    ProcurementRecommendation,
    TransferProposal,
    User,
)


@pytest.fixture()
def proc_db(tmp_path):
    """Create an isolated SQLite DB with 2 facilities, 2 medicines, and role-based users."""
    db_file = tmp_path / "isolated_procurement.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    with SessionFactory() as db:
        f1 = Facility(
            facility_code="PRC-FAC-1",
            facility_name="Procurement Hub One",
            facility_type="General Hospital",
            address="10 Anna Salai",
            city="Chennai",
            state="Tamil Nadu",
            latitude=13.0827,
            longitude=80.2707,
            contact_person="Dr. P1",
            contact_number="111",
            is_active=True,
        )
        f2 = Facility(
            facility_code="PRC-FAC-2",
            facility_name="Procurement Clinic Two",
            facility_type="Clinic",
            address="20 Cross Rd",
            city="Madurai",
            state="Tamil Nadu",
            latitude=9.9252,
            longitude=78.1198,
            contact_person="Dr. P2",
            contact_number="222",
            is_active=True,
        )
        db.add_all([f1, f2])
        db.flush()

        pw_hash = hash_password("ProcureTest!2026")
        db.add_all(
            [
                User(
                    full_name="Network Admin",
                    email="admin@proc.org",
                    hashed_password=pw_hash,
                    role="Admin",
                    facility_id=None,
                    is_active=True,
                ),
                User(
                    full_name="Facility 1 Inv Mgr",
                    email="inv1@proc.org",
                    hashed_password=pw_hash,
                    role="Inventory Manager",
                    facility_id=f1.id,
                    is_active=True,
                ),
                User(
                    full_name="Facility 2 Inv Mgr",
                    email="inv2@proc.org",
                    hashed_password=pw_hash,
                    role="Inventory Manager",
                    facility_id=f2.id,
                    is_active=True,
                ),
                User(
                    full_name="Facility 1 Fac Mgr",
                    email="fm1@proc.org",
                    hashed_password=pw_hash,
                    role="Facility Manager",
                    facility_id=f1.id,
                    is_active=True,
                ),
            ]
        )

        # Med 1: safety=100, min=80, lead_time=5
        m1 = Medicine(
            medicine_code="PRC-MED-1",
            medicine_name="Amoxicillin 500mg",
            generic_name="Amoxicillin",
            category="Antibiotic",
            dosage_form="Capsule",
            strength="500mg",
            unit_of_measure="capsules",
            requires_cold_chain=False,
            minimum_stock_level=80,
            safety_stock_level=100,
            standard_supplier_lead_time=5,
        )
        # Med 2: safety=50, min=40, lead_time=7
        m2 = Medicine(
            medicine_code="PRC-MED-2",
            medicine_name="Paracetamol 500mg",
            generic_name="Acetaminophen",
            category="Analgesic",
            dosage_form="Tablet",
            strength="500mg",
            unit_of_measure="tablets",
            requires_cold_chain=False,
            minimum_stock_level=40,
            safety_stock_level=50,
            standard_supplier_lead_time=7,
        )
        db.add_all([m1, m2])
        db.commit()

    yield SessionFactory
    engine.dispose()


@pytest.fixture()
def proc_client(proc_db, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    app = create_application()

    def override_get_db():
        db = proc_db()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": "ProcureTest!2026"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _seed_consumption(db, facility_id: int, medicine_id: int, days: int, qty_per_day: int, today: date):
    for offset in range(1, days + 1):
        db.add(
            ConsumptionRecord(
                facility_id=facility_id,
                medicine_id=medicine_id,
                consumption_date=today - timedelta(days=offset),
                quantity_consumed=qty_per_day,
            )
        )


def test_deterministic_calculations_reserved_shipments_transfers_and_batch_exclusions(
    proc_client: TestClient, proc_db
):
    today = date.today()
    with proc_db() as db:
        # Fac 1, Med 1: steady 20/day for 30 days -> avg=20.0, forecast=20.0
        # Lead time = 5d -> lead_time_demand = 100.0
        # Safety stock = 100, min = 80 -> reorder_point = 100 + 100 = 200
        # Review period = 14d -> review_demand = 280.0 -> target_stock = 100 + 280 + 100 = 480
        _seed_consumption(db, 1, 1, 30, 20, today)

        # Active usable batch: available_quantity=60 (already excludes reserved=25!)
        db.add(
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="USABLE-1",
                manufacturing_date=today - timedelta(days=40),
                expiry_date=today + timedelta(days=120),
                received_date=today - timedelta(days=20),
                initial_quantity=100,
                available_quantity=60,
                reserved_quantity=25,
                unit_cost=5.0,
                storage_location="Vault A1",
                batch_status="ACTIVE",
            )
        )
        # Unusable batches (must be excluded): expired, quarantine, disposed
        db.add_all(
            [
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="EXP-1",
                    manufacturing_date=today - timedelta(days=100),
                    expiry_date=today - timedelta(days=2),
                    received_date=today - timedelta(days=90),
                    initial_quantity=500,
                    available_quantity=500,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault A1",
                    batch_status="EXPIRED",
                ),
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="QUAR-1",
                    manufacturing_date=today - timedelta(days=40),
                    expiry_date=today + timedelta(days=90),
                    received_date=today - timedelta(days=20),
                    initial_quantity=300,
                    available_quantity=300,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Quarantine",
                    batch_status="QUARANTINE",
                ),
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="DISP-1",
                    manufacturing_date=today - timedelta(days=40),
                    expiry_date=today + timedelta(days=90),
                    received_date=today - timedelta(days=20),
                    initial_quantity=200,
                    available_quantity=200,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Disposed",
                    batch_status="DISPOSED",
                ),
            ]
        )

        # Valid incoming shipment (IN_TRANSIT: +50) + duplicate batch (must NOT double count)
        # + CANCELLED (+999, excluded) + RECEIVED (+888, excluded) + REJECTED (+777, excluded)
        db.add_all(
            [
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-VALID-1",
                    expected_quantity=50,
                    expected_arrival_date=today + timedelta(days=3),
                    actual_arrival_date=None,
                    supplier_name="Supplier A",
                    shipment_status="IN_TRANSIT",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-VALID-1",
                    expected_quantity=50,
                    expected_arrival_date=today + timedelta(days=3),
                    actual_arrival_date=None,
                    supplier_name="Supplier A",
                    shipment_status="SCHEDULED",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-CANCEL-1",
                    expected_quantity=999,
                    expected_arrival_date=today + timedelta(days=2),
                    actual_arrival_date=None,
                    supplier_name="Supplier A",
                    shipment_status="CANCELLED",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-REJ-1",
                    expected_quantity=777,
                    expected_arrival_date=today + timedelta(days=2),
                    actual_arrival_date=None,
                    supplier_name="Supplier A",
                    shipment_status="REJECTED",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-REC-1",
                    expected_quantity=888,
                    expected_arrival_date=today - timedelta(days=1),
                    actual_arrival_date=today - timedelta(days=1),
                    supplier_name="Supplier A",
                    shipment_status="RECEIVED",
                ),
            ]
        )

        # Transfers to Fac 1: APPROVED (+40), PENDING_APPROVAL (+500 excluded), CANCELLED (+400 excluded)
        db.add_all(
            [
                TransferProposal(
                    source_facility_id=2,
                    destination_facility_id=1,
                    medicine_id=1,
                    batch_id=None,
                    proposed_quantity=40,
                    transport_duration_days=1,
                    estimated_arrival_date=today + timedelta(days=1),
                    recommendation_reason="Approved transfer",
                    priority="HIGH",
                    approval_status="APPROVED",
                ),
                TransferProposal(
                    source_facility_id=2,
                    destination_facility_id=1,
                    medicine_id=1,
                    batch_id=None,
                    proposed_quantity=500,
                    transport_duration_days=1,
                    estimated_arrival_date=today + timedelta(days=1),
                    recommendation_reason="Pending only",
                    priority="MEDIUM",
                    approval_status="PENDING_APPROVAL",
                ),
                TransferProposal(
                    source_facility_id=2,
                    destination_facility_id=1,
                    medicine_id=1,
                    batch_id=None,
                    proposed_quantity=400,
                    transport_duration_days=1,
                    estimated_arrival_date=today + timedelta(days=1),
                    recommendation_reason="Cancelled",
                    priority="LOW",
                    approval_status="CANCELLED",
                ),
            ]
        )
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    gen_res = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1, "lookback_days": 30, "review_period_days": 14},
        headers=admin_hdr,
    )
    assert gen_res.status_code == 200
    body = gen_res.json()
    assert body["generated_count"] == 1
    item = body["items"][0]

    # Usable = 60 (reserved=25 NOT subtracted twice!)
    assert item["current_usable_stock"] == 60
    assert item["reserved_stock"] == 25
    assert item["incoming_shipments_stock"] == 50
    assert item["approved_incoming_transfers"] == 40
    # Net Inventory Position = 60 + 50 + 40 = 150
    assert item["effective_inventory_position"] == 150
    assert item["average_daily_consumption"] == 20.0
    assert item["forecasted_daily_demand"] == 20.0
    assert item["forecasted_lead_time_demand"] == 100.0
    assert item["reorder_point"] == 200
    assert item["target_stock_level"] == 480
    # Suggested = 480 - 150 = 330
    assert item["suggested_quantity"] == 330
    assert item["urgency"] == "CRITICAL"  # 60/20 = 3.0d <= lead_time 5d, and 150/20 = 7.5d (usable <= critical)
    assert item["status"] == "PENDING_APPROVAL"


def test_missing_insufficient_and_zero_consumption_handling(proc_client: TestClient, proc_db):
    today = date.today()
    with proc_db() as db:
        # Fac 1, Med 1: missing consumption history (0 days)
        # Fac 1, Med 2: insufficient history (3 days)
        _seed_consumption(db, 1, 2, 3, 25, today)
        # Fac 2, Med 1: zero consumption across 15 recorded days
        _seed_consumption(db, 2, 1, 15, 0, today)
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    res = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={},
        headers=admin_hdr,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["generated_count"] == 0
    assert data["insufficient_data_count"] == 3  # (1,1), (1,2), and (2,2) have < 5 recorded days
    outcomes = {(n["facility_id"], n["medicine_id"]): n["outcome"] for n in data["notices"]}
    assert outcomes[(1, 1)] == "INSUFFICIENT_DATA"
    assert outcomes[(1, 2)] == "INSUFFICIENT_DATA"
    assert outcomes[(2, 1)] == "ZERO_DEMAND"


def test_duplicate_prevention_and_stale_superseding_preserve_decided_rows(
    proc_client: TestClient, proc_db
):
    today = date.today()
    with proc_db() as db:
        _seed_consumption(db, 1, 1, 30, 20, today)
        db.add(
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="DUP-BATCH-1",
                manufacturing_date=today - timedelta(days=30),
                expiry_date=today + timedelta(days=150),
                received_date=today - timedelta(days=10),
                initial_quantity=200,
                available_quantity=50,
                reserved_quantity=0,
                unit_cost=4.0,
                storage_location="Vault A1",
                batch_status="ACTIVE",
            )
        )
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")

    # 1st generation -> creates 1 PENDING_APPROVAL
    g1 = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    assert g1["generated_count"] == 1
    first_id = g1["items"][0]["id"]
    first_qty = g1["items"][0]["suggested_quantity"]

    # 2nd generation with unchanged state -> skips duplicate
    g2 = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    assert g2["generated_count"] == 0
    assert g2["skipped_duplicate_count"] == 1

    # Inventory rises by 60 -> still below ROP (200), but suggested quantity drops -> supersedes #1 and creates #2
    with proc_db() as db:
        b = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "DUP-BATCH-1"))
        b.available_quantity = 110
        db.commit()

    g3 = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    assert g3["generated_count"] == 1
    assert g3["superseded_count"] == 1
    second_id = g3["items"][0]["id"]
    assert second_id != first_id
    assert g3["items"][0]["suggested_quantity"] == first_qty - 60

    with proc_db() as db:
        old_row = db.get(ProcurementRecommendation, first_id)
        assert old_row.status == "SUPERSEDED"

    # Approve #2, then adjust stock -> #2 must NEVER be overwritten or superseded
    app_res = proc_client.post(
        f"/api/procurement/recommendations/{second_id}/approve",
        json={"notes": "Approved for Q4 purchase"},
        headers=admin_hdr,
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "APPROVED"

    # Physical inventory unchanged after approval!
    with proc_db() as db:
        b = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "DUP-BATCH-1"))
        assert b.available_quantity == 110
        # Raise stock above ROP (200)
        b.available_quantity = 500
        db.commit()

    g4 = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    assert g4["generated_count"] == 0

    with proc_db() as db:
        approved_row = db.get(ProcurementRecommendation, second_id)
        assert approved_row.status == "APPROVED"


def test_rbac_facility_isolation_filtering_and_invalid_inputs(proc_client: TestClient, proc_db):
    today = date.today()
    with proc_db() as db:
        _seed_consumption(db, 1, 1, 20, 20, today)
        _seed_consumption(db, 2, 1, 20, 20, today)
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    inv1_hdr = _login(proc_client, "inv1@proc.org")
    inv2_hdr = _login(proc_client, "inv2@proc.org")
    fm1_hdr = _login(proc_client, "fm1@proc.org")

    # Unauthenticated -> 401
    assert proc_client.get("/api/procurement/recommendations").status_code == 401
    assert proc_client.get("/api/procurement/summary").status_code == 401

    # Facility Manager cannot generate -> 403
    assert (
        proc_client.post(
            "/api/procurement/recommendations/generate",
            json={"facility_id": 1},
            headers=fm1_hdr,
        ).status_code
        == 403
    )

    # Inventory Manager 1 cannot generate for Facility 2 -> 403
    assert (
        proc_client.post(
            "/api/procurement/recommendations/generate",
            json={"facility_id": 2},
            headers=inv1_hdr,
        ).status_code
        == 403
    )

    # Admin generates for both facilities
    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={},
        headers=admin_hdr,
    )
    assert gen.status_code == 200
    assert gen.json()["generated_count"] == 2

    recs = proc_client.get("/api/procurement/recommendations", headers=admin_hdr).json()["items"]
    fac1_rec = next(r for r in recs if r["facility_id"] == 1)
    fac2_rec = next(r for r in recs if r["facility_id"] == 2)

    # Facility-scoped listing & summary
    inv1_list = proc_client.get("/api/procurement/recommendations", headers=inv1_hdr).json()
    assert inv1_list["total"] == 1
    assert inv1_list["items"][0]["facility_id"] == 1

    assert (
        proc_client.get("/api/procurement/recommendations?facility_id=2", headers=inv1_hdr).status_code
        == 403
    )
    assert (
        proc_client.get("/api/procurement/summary?facility_id=2", headers=inv1_hdr).status_code
        == 403
    )
    assert (
        proc_client.get(
            f"/api/procurement/recommendations/{fac2_rec['id']}", headers=inv1_hdr
        ).status_code
        == 403
    )

    # Facility Manager can read own facility summary & details, cannot approve/reject
    assert proc_client.get("/api/procurement/summary", headers=fm1_hdr).status_code == 200
    assert (
        proc_client.get(
            f"/api/procurement/recommendations/{fac1_rec['id']}", headers=fm1_hdr
        ).status_code
        == 200
    )
    assert (
        proc_client.post(
            f"/api/procurement/recommendations/{fac1_rec['id']}/approve", headers=fm1_hdr
        ).status_code
        == 403
    )
    assert (
        proc_client.post(
            f"/api/procurement/recommendations/{fac1_rec['id']}/reject", headers=fm1_hdr
        ).status_code
        == 403
    )

    # Inventory Manager 2 cannot approve Facility 1's recommendation -> 403
    assert (
        proc_client.post(
            f"/api/procurement/recommendations/{fac1_rec['id']}/approve", headers=inv2_hdr
        ).status_code
        == 403
    )

    # Filtering by urgency & status
    crit_list = proc_client.get(
        "/api/procurement/recommendations?urgency=CRITICAL&status=PENDING_APPROVAL",
        headers=admin_hdr,
    ).json()
    assert crit_list["total"] == 2

    # Invalid inputs: 404 & 422
    assert proc_client.get("/api/procurement/recommendations/99999", headers=admin_hdr).status_code == 404
    assert proc_client.get("/api/procurement/recommendations/0", headers=admin_hdr).status_code == 422
    assert (
        proc_client.get("/api/procurement/recommendations?urgency=INVALID", headers=admin_hdr).status_code
        == 422
    )
    assert (
        proc_client.post(
            "/api/procurement/recommendations/generate",
            json={"lookback_days": 2},
            headers=admin_hdr,
        ).status_code
        == 422
    )


def test_reject_prevents_approval_audit_logging_and_concurrent_approvals(
    proc_client: TestClient, proc_db
):
    today = date.today()
    with proc_db() as db:
        _seed_consumption(db, 1, 1, 20, 20, today)
        _seed_consumption(db, 2, 1, 20, 20, today)
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    inv1_hdr = _login(proc_client, "inv1@proc.org")
    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={},
        headers=admin_hdr,
    ).json()
    rec_fac1 = next(r for r in gen["items"] if r["facility_id"] == 1)
    rec_fac2 = next(r for r in gen["items"] if r["facility_id"] == 2)

    # Reject Fac 1 recommendation
    rej_res = proc_client.post(
        f"/api/procurement/recommendations/{rec_fac1['id']}/reject",
        json={"notes": "Covered by local budget freeze"},
        headers=inv1_hdr,
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == "REJECTED"
    assert rej_res.json()["decision_notes"] == "Covered by local budget freeze"

    # Subsequent approve or reject on rejected row -> 409 Conflict
    assert (
        proc_client.post(
            f"/api/procurement/recommendations/{rec_fac1['id']}/approve", headers=inv1_hdr
        ).status_code
        == 409
    )
    assert (
        proc_client.post(
            f"/api/procurement/recommendations/{rec_fac1['id']}/reject", headers=inv1_hdr
        ).status_code
        == 409
    )

    # Concurrent approvals on Fac 2 recommendation: 4 threads -> exactly 1 succeeds (200), 3 get 409
    def _try_approve(_i: int) -> int:
        return proc_client.post(
            f"/api/procurement/recommendations/{rec_fac2['id']}/approve",
            json={"notes": "Concurrent click"},
            headers=admin_hdr,
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_try_approve, range(4)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 3

    # Verify summary stats and AuditLog records
    summary = proc_client.get("/api/procurement/summary", headers=admin_hdr).json()
    assert summary["approved_count"] == 1
    assert summary["rejected_count"] == 1
    assert summary["pending_count"] == 0

    with proc_db() as db:
        logs = db.scalars(
            select(AuditLog).where(AuditLog.entity_type == "ProcurementRecommendation")
        ).all()
        actions = {log.action for log in logs}
        assert {"GENERATE_PROCUREMENT", "REJECT_PROCUREMENT", "APPROVE_PROCUREMENT"}.issubset(
            actions
        )


def test_migration_adds_procurement_columns_to_legacy_table(tmp_path):
    """Ensure initialize_schema cleanly upgrades an older procurement_recommendations schema."""
    db_file = tmp_path / "legacy_proc.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE facilities (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE medicines (id INTEGER PRIMARY KEY)"))
        conn.execute(
            text(
                "CREATE TABLE procurement_recommendations ("
                "id INTEGER PRIMARY KEY, facility_id INTEGER NOT NULL, medicine_id INTEGER NOT NULL, "
                "current_stock INTEGER NOT NULL, incoming_stock INTEGER NOT NULL DEFAULT 0, "
                "forecasted_demand FLOAT NOT NULL, suggested_quantity INTEGER NOT NULL, "
                "supplier_lead_time INTEGER NOT NULL, recommendation_reason TEXT NOT NULL, "
                "status VARCHAR(24) NOT NULL DEFAULT 'PENDING', created_at DATETIME NOT NULL)"
            )
        )
        conn.execute(text("INSERT INTO facilities (id) VALUES (1)"))
        conn.execute(text("INSERT INTO medicines (id) VALUES (1)"))
        conn.execute(
            text(
                "INSERT INTO procurement_recommendations "
                "(id, facility_id, medicine_id, current_stock, incoming_stock, forecasted_demand, "
                "suggested_quantity, supplier_lead_time, recommendation_reason, status, created_at) "
                "VALUES (1, 1, 1, 10, 0, 50.0, 100, 5, 'Legacy row', 'PENDING', '2026-12-01T00:00:00Z')"
            )
        )

    initialize_schema(engine)
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT status, urgency, stockout_risk, reorder_point FROM procurement_recommendations WHERE id = 1")
        ).fetchone()
        assert row[0] == "PENDING_APPROVAL"
        assert row[1] == "MEDIUM"
        assert row[2] == "LOW"
        assert row[3] == 0
    engine.dispose()


def _create_low_stock_scenario(proc_db, batch_number: str = "STALE-B1", available_qty: int = 50):
    today = date.today()
    with proc_db() as db:
        _seed_consumption(db, 1, 1, 30, 20, today)
        db.add(
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number=batch_number,
                manufacturing_date=today - timedelta(days=30),
                expiry_date=today + timedelta(days=150),
                received_date=today - timedelta(days=10),
                initial_quantity=300,
                available_quantity=available_qty,
                reserved_quantity=0,
                unit_cost=5.0,
                storage_location="Vault A1",
                batch_status="ACTIVE",
            )
        )
        db.commit()


def test_approval_blocked_when_adequately_stocked_and_audited(proc_client: TestClient, proc_db):
    _create_low_stock_scenario(proc_db, batch_number="ADQ-B1", available_qty=50)
    admin_hdr = _login(proc_client, "admin@proc.org")

    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    rec_id = gen["items"][0]["id"]

    # Stock rises above reorder point (200) -> recommendation becomes stale
    with proc_db() as db:
        batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "ADQ-B1"))
        batch.available_quantity = 350
        db.commit()

    res = proc_client.post(
        f"/api/procurement/recommendations/{rec_id}/approve",
        json={"notes": "Should be blocked"},
        headers=admin_hdr,
    )
    assert res.status_code == 409
    assert "stale" in res.json()["error"]["message"].lower()

    with proc_db() as db:
        rec = db.get(ProcurementRecommendation, rec_id)
        assert rec.status == "SUPERSEDED"
        batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "ADQ-B1"))
        assert batch.available_quantity == 350

        logs = db.scalars(
            select(AuditLog).where(
                AuditLog.entity_type == "ProcurementRecommendation",
                AuditLog.entity_id == rec_id,
            )
        ).all()
        actions = [l.action for l in logs]
        assert "SUPERSEDE_PROCUREMENT" in actions
        assert "APPROVE_PROCUREMENT" not in actions


def test_approval_blocked_when_incoming_shipment_arrives(proc_client: TestClient, proc_db):
    today = date.today()
    _create_low_stock_scenario(proc_db, batch_number="SHP-ARR-BASE", available_qty=40)
    with proc_db() as db:
        db.add(
            IncomingShipment(
                facility_id=1,
                medicine_id=1,
                batch_number="SHP-ARR-NEW",
                expected_quantity=60,
                expected_arrival_date=today + timedelta(days=2),
                actual_arrival_date=None,
                supplier_name="Supplier X",
                shipment_status="IN_TRANSIT",
            )
        )
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    rec_id = gen["items"][0]["id"]

    # Shipment arrives (marked RECEIVED and booked as an active batch of 250 units)
    with proc_db() as db:
        shp = db.scalar(select(IncomingShipment).where(IncomingShipment.batch_number == "SHP-ARR-NEW"))
        shp.shipment_status = "RECEIVED"
        shp.actual_arrival_date = today
        db.add(
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="SHP-ARR-NEW",
                manufacturing_date=today - timedelta(days=20),
                expiry_date=today + timedelta(days=200),
                received_date=today,
                initial_quantity=250,
                available_quantity=250,
                reserved_quantity=0,
                unit_cost=5.0,
                storage_location="Vault A1",
                batch_status="ACTIVE",
            )
        )
        db.commit()

    res = proc_client.post(f"/api/procurement/recommendations/{rec_id}/approve", headers=admin_hdr)
    assert res.status_code == 409
    with proc_db() as db:
        assert db.get(ProcurementRecommendation, rec_id).status == "SUPERSEDED"


def test_approval_blocked_when_incoming_transfer_status_changes(proc_client: TestClient, proc_db):
    today = date.today()
    _create_low_stock_scenario(proc_db, batch_number="XFER-B1", available_qty=50)
    with proc_db() as db:
        xfer = TransferProposal(
            source_facility_id=2,
            destination_facility_id=1,
            medicine_id=1,
            batch_id=None,
            proposed_quantity=180,
            transport_duration_days=1,
            estimated_arrival_date=today + timedelta(days=1),
            recommendation_reason="Pending transfer",
            priority="HIGH",
            approval_status="PENDING_APPROVAL",
        )
        db.add(xfer)
        db.commit()
        xfer_id = xfer.id

    admin_hdr = _login(proc_client, "admin@proc.org")
    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    rec_id = gen["items"][0]["id"]
    assert gen["items"][0]["approved_incoming_transfers"] == 0

    # Transfer gets APPROVED -> incoming transfer stock jumps from 0 to 180 -> net pos 230 > ROP 200
    with proc_db() as db:
        xfer = db.get(TransferProposal, xfer_id)
        xfer.approval_status = "APPROVED"
        db.commit()

    res = proc_client.post(f"/api/procurement/recommendations/{rec_id}/approve", headers=admin_hdr)
    assert res.status_code == 409
    with proc_db() as db:
        assert db.get(ProcurementRecommendation, rec_id).status == "SUPERSEDED"


def test_approval_blocked_when_consumption_changes(proc_client: TestClient, proc_db):
    today = date.today()
    _create_low_stock_scenario(proc_db, batch_number="CONS-CHG-B1", available_qty=50)
    admin_hdr = _login(proc_client, "admin@proc.org")

    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    rec_id = gen["items"][0]["id"]

    # Consumption surges in recent 7 days -> forecasted demand & suggested quantity increase
    with proc_db() as db:
        rows = db.scalars(
            select(ConsumptionRecord).where(
                ConsumptionRecord.facility_id == 1,
                ConsumptionRecord.medicine_id == 1,
                ConsumptionRecord.consumption_date >= today - timedelta(days=7),
            )
        ).all()
        for r in rows:
            r.quantity_consumed = 60
        db.commit()

    res = proc_client.post(f"/api/procurement/recommendations/{rec_id}/approve", headers=admin_hdr)
    assert res.status_code == 409
    assert "suggested quantity" in res.json()["error"]["message"].lower()
    with proc_db() as db:
        rec = db.get(ProcurementRecommendation, rec_id)
        assert rec.status == "SUPERSEDED"


def test_valid_recommendation_approves_and_concurrent_stale_approval_is_safe(
    proc_client: TestClient, proc_db
):
    _create_low_stock_scenario(proc_db, batch_number="VALID-CONC-B1", available_qty=50)
    admin_hdr = _login(proc_client, "admin@proc.org")
    inv1_hdr = _login(proc_client, "inv1@proc.org")

    gen = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 1, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    rec_id = gen["items"][0]["id"]

    # Still valid -> Facility 1 Inventory Manager approves cleanly
    ok = proc_client.post(
        f"/api/procurement/recommendations/{rec_id}/approve",
        json={"notes": "Confirmed still valid"},
        headers=inv1_hdr,
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "APPROVED"
    assert ok.json()["reviewed_by_user_id"] is not None
    assert ok.json()["reviewed_at"] is not None

    # Create another recommendation, make it stale, and try 4 concurrent approvals
    with proc_db() as db:
        _seed_consumption(db, 2, 1, 30, 20, date.today())
        db.commit()
    gen2 = proc_client.post(
        "/api/procurement/recommendations/generate",
        json={"facility_id": 2, "medicine_id": 1},
        headers=admin_hdr,
    ).json()
    stale_id = gen2["items"][0]["id"]

    with proc_db() as db:
        db.add(
            InventoryBatch(
                facility_id=2,
                medicine_id=1,
                batch_number="CONC-STALE-B2",
                manufacturing_date=date.today() - timedelta(days=20),
                expiry_date=date.today() + timedelta(days=120),
                received_date=date.today() - timedelta(days=5),
                initial_quantity=500,
                available_quantity=500,
                reserved_quantity=0,
                unit_cost=5.0,
                storage_location="Vault",
                batch_status="ACTIVE",
            )
        )
        db.commit()

    def _try_stale(_i: int) -> int:
        return proc_client.post(
            f"/api/procurement/recommendations/{stale_id}/approve", headers=admin_hdr
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_try_stale, range(4)))

    assert statuses == [409, 409, 409, 409]
    with proc_db() as db:
        assert db.get(ProcurementRecommendation, stale_id).status == "SUPERSEDED"
        sup_logs = db.scalars(
            select(AuditLog).where(
                AuditLog.entity_type == "ProcurementRecommendation",
                AuditLog.entity_id == stale_id,
                AuditLog.action == "SUPERSEDE_PROCUREMENT",
            )
        ).all()
        assert len(sup_logs) == 1


def test_sql_pagination_ordering_totals_and_rbac(proc_client: TestClient, proc_db):
    with proc_db() as db:
        rows = [
            ProcurementRecommendation(
                facility_id=1,
                medicine_id=1,
                current_stock=50,
                reserved_stock=0,
                incoming_stock=0,
                approved_incoming_transfers=0,
                average_daily_consumption=10.0,
                forecasted_daily_demand=10.0,
                forecasted_demand=50.0,
                review_period_days=14,
                reorder_point=150,
                target_stock_level=290,
                suggested_quantity=100,
                supplier_lead_time=5,
                stockout_risk="LOW",
                urgency="LOW",
                recommendation_reason="Low pending",
                status="PENDING_APPROVAL",
            ),
            ProcurementRecommendation(
                facility_id=1,
                medicine_id=2,
                current_stock=10,
                reserved_stock=0,
                incoming_stock=0,
                approved_incoming_transfers=0,
                average_daily_consumption=20.0,
                forecasted_daily_demand=20.0,
                forecasted_demand=140.0,
                review_period_days=14,
                reorder_point=190,
                target_stock_level=470,
                suggested_quantity=460,
                supplier_lead_time=7,
                stockout_risk="CRITICAL",
                urgency="CRITICAL",
                recommendation_reason="Crit pending small-id",
                status="PENDING_APPROVAL",
            ),
            ProcurementRecommendation(
                facility_id=2,
                medicine_id=1,
                current_stock=0,
                reserved_stock=0,
                incoming_stock=0,
                approved_incoming_transfers=0,
                average_daily_consumption=25.0,
                forecasted_daily_demand=25.0,
                forecasted_demand=125.0,
                review_period_days=14,
                reorder_point=225,
                target_stock_level=575,
                suggested_quantity=575,
                supplier_lead_time=5,
                stockout_risk="CRITICAL",
                urgency="CRITICAL",
                recommendation_reason="Crit pending largest qty",
                status="PENDING_APPROVAL",
            ),
            ProcurementRecommendation(
                facility_id=1,
                medicine_id=1,
                current_stock=20,
                reserved_stock=0,
                incoming_stock=0,
                approved_incoming_transfers=0,
                average_daily_consumption=15.0,
                forecasted_daily_demand=15.0,
                forecasted_demand=75.0,
                review_period_days=14,
                reorder_point=175,
                target_stock_level=385,
                suggested_quantity=365,
                supplier_lead_time=5,
                stockout_risk="HIGH",
                urgency="HIGH",
                recommendation_reason="Approved row",
                status="APPROVED",
            ),
            ProcurementRecommendation(
                facility_id=2,
                medicine_id=2,
                current_stock=30,
                reserved_stock=0,
                incoming_stock=0,
                approved_incoming_transfers=0,
                average_daily_consumption=12.0,
                forecasted_daily_demand=12.0,
                forecasted_demand=84.0,
                review_period_days=14,
                reorder_point=134,
                target_stock_level=302,
                suggested_quantity=272,
                supplier_lead_time=7,
                stockout_risk="MEDIUM",
                urgency="MEDIUM",
                recommendation_reason="Rejected row",
                status="REJECTED",
            ),
        ]
        db.add_all(rows)
        db.commit()

    admin_hdr = _login(proc_client, "admin@proc.org")
    inv1_hdr = _login(proc_client, "inv1@proc.org")

    p1 = proc_client.get("/api/procurement/recommendations?limit=2&offset=0", headers=admin_hdr).json()
    p2 = proc_client.get("/api/procurement/recommendations?limit=2&offset=2", headers=admin_hdr).json()
    p3 = proc_client.get("/api/procurement/recommendations?limit=2&offset=4", headers=admin_hdr).json()

    assert p1["total"] == 5
    assert p2["total"] == 5
    assert p3["total"] == 5
    assert len(p1["items"]) == 2
    assert len(p2["items"]) == 2
    assert len(p3["items"]) == 1

    ordered = p1["items"] + p2["items"] + p3["items"]
    assert [(i["status"], i["urgency"], i["suggested_quantity"]) for i in ordered] == [
        ("PENDING_APPROVAL", "CRITICAL", 575),
        ("PENDING_APPROVAL", "CRITICAL", 460),
        ("PENDING_APPROVAL", "LOW", 100),
        ("APPROVED", "HIGH", 365),
        ("REJECTED", "MEDIUM", 272),
    ]

    # RBAC scoped pagination & SQL summary
    inv1_page = proc_client.get("/api/procurement/recommendations?limit=10&offset=0", headers=inv1_hdr).json()
    assert inv1_page["total"] == 3
    assert all(item["facility_id"] == 1 for item in inv1_page["items"])

    inv1_sum = proc_client.get("/api/procurement/summary", headers=inv1_hdr).json()
    assert inv1_sum["total_recommendations"] == 3
    assert inv1_sum["pending_count"] == 2
    assert inv1_sum["approved_count"] == 1
    assert inv1_sum["total_suggested_quantity"] == 560
    assert inv1_sum["total_approved_quantity"] == 365
    assert inv1_sum["facilities_impacted"] == 1

