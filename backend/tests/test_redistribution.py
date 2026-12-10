"""Isolated tests for Step E smart medicine redistribution and transfer lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    TransferHistory,
    TransferProposal,
    User,
)


@pytest.fixture()
def red_db(tmp_path):
    """Create an isolated SQLite DB with 3 facilities, role users, and 1 medicine."""
    db_file = tmp_path / "isolated_redistribution.db"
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
        # Fac 1 (Chennai) and Fac 2 (Vellore ~130 km -> 1 day transit)
        # Fac 3 (Delhi ~1750 km -> 7 days transit)
        f1 = Facility(
            facility_code="RED-FAC-1",
            facility_name="Receiver Medical Centre",
            facility_type="Hospital",
            address="1 Anna Salai",
            city="Chennai",
            state="Tamil Nadu",
            latitude=13.0827,
            longitude=80.2707,
            contact_person="Dr. R1",
            contact_number="111",
            is_active=True,
        )
        f2 = Facility(
            facility_code="RED-FAC-2",
            facility_name="Nearby Donor Hospital",
            facility_type="Hospital",
            address="2 Fort Road",
            city="Vellore",
            state="Tamil Nadu",
            latitude=12.9165,
            longitude=79.1325,
            contact_person="Dr. D2",
            contact_number="222",
            is_active=True,
        )
        f3 = Facility(
            facility_code="RED-FAC-3",
            facility_name="Distant Partner Hub",
            facility_type="Hospital",
            address="3 Ring Road",
            city="Delhi",
            state="Delhi",
            latitude=28.6139,
            longitude=77.2090,
            contact_person="Dr. D3",
            contact_number="333",
            is_active=True,
        )
        db.add_all([f1, f2, f3])
        db.flush()

        pw_hash = hash_password("RedistTest!2026")
        db.add_all(
            [
                User(
                    full_name="Network Admin",
                    email="admin@red.org",
                    hashed_password=pw_hash,
                    role="Admin",
                    facility_id=None,
                    is_active=True,
                ),
                User(
                    full_name="Receiver Inv Mgr",
                    email="inv1@red.org",
                    hashed_password=pw_hash,
                    role="Inventory Manager",
                    facility_id=f1.id,
                    is_active=True,
                ),
                User(
                    full_name="Donor Inv Mgr",
                    email="inv2@red.org",
                    hashed_password=pw_hash,
                    role="Inventory Manager",
                    facility_id=f2.id,
                    is_active=True,
                ),
                User(
                    full_name="Distant Inv Mgr",
                    email="inv3@red.org",
                    hashed_password=pw_hash,
                    role="Inventory Manager",
                    facility_id=f3.id,
                    is_active=True,
                ),
                User(
                    full_name="Facility Manager 1",
                    email="fm1@red.org",
                    hashed_password=pw_hash,
                    role="Facility Manager",
                    facility_id=f1.id,
                    is_active=True,
                ),
            ]
        )

        med = Medicine(
            medicine_code="RED-MED-1",
            medicine_name="Amoxicillin 500mg",
            generic_name="Amoxicillin",
            category="Antibiotic",
            dosage_form="Capsule",
            strength="500mg",
            unit_of_measure="capsules",
            requires_cold_chain=False,
            minimum_stock_level=100,
            safety_stock_level=200,
            standard_supplier_lead_time=7,
        )
        db.add(med)
        db.commit()

    yield SessionFactory
    engine.dispose()


@pytest.fixture()
def red_client(red_db, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    app = create_application()

    def override_get_db():
        db = red_db()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": "RedistTest!2026"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _add_consumption(db, facility_id: int, medicine_id: int, daily_qty: int, today: date):
    for d in range(1, 31):
        db.add(
            ConsumptionRecord(
                facility_id=facility_id,
                medicine_id=medicine_id,
                consumption_date=today - timedelta(days=d),
                quantity_consumed=daily_qty,
            )
        )
    db.commit()


def test_donor_safety_stock_exclusion_transit_cutoff_and_duplicate_prevention(red_client: TestClient, red_db):
    today = date.today()
    with red_db() as db:
        # Receiver (fac 1): 60 usable vs 20/day -> 3.0d stockout (today + 3), 30d shortage = 540
        _add_consumption(db, 1, 1, 20, today)
        # Nearby Donor (fac 2): 10/day demand, 1d transit (today + 1 <= today + 3)
        _add_consumption(db, 2, 1, 10, today)
        # Distant Hub (fac 3): 10/day demand, 7d transit (today + 7 > today + 3 -> rejected!)
        _add_consumption(db, 3, 1, 10, today)

        db.add_all(
            [
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="RCV-LOW",
                    manufacturing_date=today - timedelta(days=60),
                    expiry_date=today + timedelta(days=120),
                    received_date=today - timedelta(days=30),
                    initial_quantity=200,
                    available_quantity=60,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                # Fac 2 has: 1 expired batch, 1 quarantined batch, and 1 usable batch with 600 avail + 50 reserved
                # Transferable = 600 - 50 - 200 (safety) = 350 max!
                InventoryBatch(
                    facility_id=2,
                    medicine_id=1,
                    batch_number="DNR-EXPIRED",
                    manufacturing_date=today - timedelta(days=200),
                    expiry_date=today - timedelta(days=2),
                    received_date=today - timedelta(days=150),
                    initial_quantity=300,
                    available_quantity=300,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="EXPIRED",
                ),
                InventoryBatch(
                    facility_id=2,
                    medicine_id=1,
                    batch_number="DNR-QUAR",
                    manufacturing_date=today - timedelta(days=60),
                    expiry_date=today + timedelta(days=90),
                    received_date=today - timedelta(days=30),
                    initial_quantity=300,
                    available_quantity=300,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Quarantine",
                    batch_status="QUARANTINE",
                ),
                InventoryBatch(
                    facility_id=2,
                    medicine_id=1,
                    batch_number="DNR-GOOD",
                    manufacturing_date=today - timedelta(days=60),
                    expiry_date=today + timedelta(days=90),
                    received_date=today - timedelta(days=30),
                    initial_quantity=700,
                    available_quantity=600,
                    reserved_quantity=50,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                # Fac 3 (Distant): huge stock, but 7d transit arrives AFTER fac 1's 3d stockout
                InventoryBatch(
                    facility_id=3,
                    medicine_id=1,
                    batch_number="DIST-SURPLUS",
                    manufacturing_date=today - timedelta(days=60),
                    expiry_date=today + timedelta(days=180),
                    received_date=today - timedelta(days=30),
                    initial_quantity=2000,
                    available_quantity=2000,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
            ]
        )
        db.commit()

    admin_hdr = _login(red_client, "admin@red.org")
    gen_res = red_client.post("/api/redistribution/recommendations/generate", headers=admin_hdr)
    assert gen_res.status_code == 200
    body = gen_res.json()

    assert body["generated_count"] == 1
    rec = body["items"][0]
    assert rec["donor_facility_id"] == 2
    assert rec["receiver_facility_id"] == 1
    assert rec["batch_number"] == "DNR-GOOD"  # expired & quarantined excluded
    # Transferable = 600 - 50 - 200 = 350 (< 540 shortage)
    assert rec["recommended_quantity"] == 350
    assert rec["donor_stock_after"] == 250  # preserves 200 safety + 50 reserved
    assert rec["approval_status"] == "PENDING_APPROVAL"

    # Distant fac 3 and expired/quarantined batches must have explicit rejection reasons
    rej_reasons = " | ".join(r["rejection_reason"] for r in body["rejected_recommendations"])
    assert "after receiver projected stockout" in rej_reasons
    assert "expired" in rej_reasons.lower()
    assert "QUARANTINE" in rej_reasons

    # Inventory must NOT change upon recommendation generation
    with red_db() as db:
        good_batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "DNR-GOOD"))
        assert good_batch.available_quantity == 600
        assert good_batch.reserved_quantity == 50

    # Duplicate generation must NOT create a second proposal for the same open pair
    gen_res2 = red_client.post("/api/redistribution/recommendations/generate", headers=admin_hdr)
    assert gen_res2.status_code == 200
    assert gen_res2.json()["generated_count"] == 0
    assert gen_res2.json()["skipped_duplicate_count"] >= 1


def test_existing_incoming_shipment_and_insufficient_transferable_stock(red_client: TestClient, red_db):
    today = date.today()
    with red_db() as db:
        _add_consumption(db, 1, 1, 20, today)
        _add_consumption(db, 2, 1, 10, today)

        # Receiver has 60 usable (3d) + confirmed IN_TRANSIT shipment of 600 arriving tomorrow (covers 30d)
        db.add_all(
            [
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="RCV-COV",
                    manufacturing_date=today - timedelta(days=30),
                    expiry_date=today + timedelta(days=120),
                    received_date=today - timedelta(days=10),
                    initial_quantity=100,
                    available_quantity=60,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="SHP-EARLY",
                    expected_quantity=600,
                    expected_arrival_date=today + timedelta(days=1),
                    supplier_name="Supplier",
                    shipment_status="IN_TRANSIT",
                ),
                # Fac 2 only has 180 usable (< 200 safety stock) -> 0 transferable
                InventoryBatch(
                    facility_id=2,
                    medicine_id=1,
                    batch_number="DNR-LOW",
                    manufacturing_date=today - timedelta(days=30),
                    expiry_date=today + timedelta(days=120),
                    received_date=today - timedelta(days=10),
                    initial_quantity=200,
                    available_quantity=180,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
            ]
        )
        db.commit()

    admin_hdr = _login(red_client, "admin@red.org")
    res = red_client.post("/api/redistribution/recommendations/generate", headers=admin_hdr)
    assert res.status_code == 200
    assert res.json()["generated_count"] == 0


def test_full_transfer_lifecycle_inventory_updates_audit_and_duplicate_guards(red_client: TestClient, red_db):
    today = date.today()
    with red_db() as db:
        _add_consumption(db, 1, 1, 20, today)
        _add_consumption(db, 2, 1, 10, today)
        db.add_all(
            [
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="RCV-1",
                    manufacturing_date=today - timedelta(days=30),
                    expiry_date=today + timedelta(days=120),
                    received_date=today - timedelta(days=10),
                    initial_quantity=100,
                    available_quantity=60,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                InventoryBatch(
                    facility_id=2,
                    medicine_id=1,
                    batch_number="DNR-1",
                    manufacturing_date=today - timedelta(days=30),
                    expiry_date=today + timedelta(days=120),
                    received_date=today - timedelta(days=10),
                    initial_quantity=500,
                    available_quantity=500,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
            ]
        )
        db.commit()

    admin_hdr = _login(red_client, "admin@red.org")
    inv1_hdr = _login(red_client, "inv1@red.org")  # Receiver Inventory Manager
    inv2_hdr = _login(red_client, "inv2@red.org")  # Donor Inventory Manager
    inv3_hdr = _login(red_client, "inv3@red.org")  # Unrelated facility
    fm1_hdr = _login(red_client, "fm1@red.org")    # Facility Manager (read-only)

    gen = red_client.post("/api/redistribution/recommendations/generate", headers=admin_hdr).json()
    assert gen["generated_count"] == 1
    tid = gen["items"][0]["id"]
    qty = gen["items"][0]["recommended_quantity"]
    assert qty == 300  # 500 usable - 200 safety

    # Authorization checks:
    assert red_client.post(f"/api/transfers/{tid}/approve").status_code == 401
    assert red_client.post(f"/api/transfers/{tid}/approve", headers=fm1_hdr).status_code == 403
    assert red_client.post(f"/api/transfers/{tid}/approve", headers=inv3_hdr).status_code == 403
    assert red_client.post(f"/api/transfers/{tid}/approve", headers=inv1_hdr).status_code == 403  # receiver cannot approve donor stock
    assert red_client.get(f"/api/redistribution/recommendations/{tid}", headers=inv3_hdr).status_code == 403
    assert red_client.get("/api/transfers?facility_id=2", headers=inv1_hdr).status_code == 403

    # Approve by Donor Inventory Manager (inv2)
    app_res = red_client.post(
        f"/api/transfers/{tid}/approve",
        json={"notes": "Donor verified"},
        headers=inv2_hdr,
    )
    assert app_res.status_code == 200
    assert app_res.json()["approval_status"] == "APPROVED"

    # Duplicate approval must fail with 409
    assert red_client.post(f"/api/transfers/{tid}/approve", headers=inv2_hdr).status_code == 409

    # Donor batch: 500 - 300 = 200 available, 300 reserved
    with red_db() as db:
        dnr = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "DNR-1"))
        assert dnr.available_quantity == 200
        assert dnr.reserved_quantity == 300

    # Dispatch by Donor Inventory Manager (inv2)
    disp_res = red_client.post(f"/api/transfers/{tid}/dispatch", headers=inv2_hdr)
    assert disp_res.status_code == 200
    assert disp_res.json()["approval_status"] == "IN_TRANSIT"

    with red_db() as db:
        dnr = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "DNR-1"))
        assert dnr.available_quantity == 200
        assert dnr.reserved_quantity == 0

    # Wrong facility cannot receive
    assert red_client.post(f"/api/transfers/{tid}/receive", headers=inv2_hdr).status_code == 403

    # Receive by Receiver Inventory Manager (inv1)
    rec_res = red_client.post(
        f"/api/transfers/{tid}/receive",
        json={"notes": "Counted at receiving dock"},
        headers=inv1_hdr,
    )
    assert rec_res.status_code == 200
    assert rec_res.json()["approval_status"] == "RECEIVED"

    # Duplicate receiving must fail with 409
    assert red_client.post(f"/api/transfers/{tid}/receive", headers=inv1_hdr).status_code == 409

    # Verify destination inventory credited and TransferHistory + AuditLogs created
    with red_db() as db:
        dest_batch = db.scalar(
            select(InventoryBatch).where(InventoryBatch.batch_number == f"DNR-1-TRF-{tid}")
        )
        assert dest_batch is not None
        assert dest_batch.facility_id == 1
        assert dest_batch.available_quantity == 300

        hist = db.scalar(select(TransferHistory).where(TransferHistory.proposal_id == tid))
        assert hist is not None
        assert hist.dispatched_quantity == 300
        assert hist.received_quantity == 300
        assert hist.transfer_status == "RECEIVED"

        actions = {
            log.action
            for log in db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "TransferProposal",
                    AuditLog.entity_id == tid,
                )
            ).all()
        }
        assert {
            "GENERATE_REDISTRIBUTION",
            "APPROVE_TRANSFER",
            "DISPATCH_TRANSFER",
            "RECEIVE_TRANSFER",
        }.issubset(actions)


def test_reject_prevents_subsequent_approval_and_concurrent_approval_is_safe(red_client: TestClient, red_db):
    today = date.today()
    with red_db() as db:
        b = InventoryBatch(
            facility_id=2,
            medicine_id=1,
            batch_number="CONC-BATCH",
            manufacturing_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=120),
            received_date=today - timedelta(days=10),
            initial_quantity=500,
            available_quantity=500,
            reserved_quantity=0,
            unit_cost=5.0,
            storage_location="Vault",
            batch_status="ACTIVE",
        )
        db.add(b)
        db.flush()

        p_conc = TransferProposal(
            source_facility_id=2,
            destination_facility_id=1,
            medicine_id=1,
            batch_id=b.id,
            proposed_quantity=300,
            transport_duration_days=1,
            estimated_arrival_date=today + timedelta(days=1),
            recommendation_reason="Concurrent approval test",
            priority="CRITICAL",
            approval_status="PENDING_APPROVAL",
        )
        p_rej = TransferProposal(
            source_facility_id=2,
            destination_facility_id=1,
            medicine_id=1,
            batch_id=b.id,
            proposed_quantity=100,
            transport_duration_days=1,
            estimated_arrival_date=today + timedelta(days=1),
            recommendation_reason="Reject test",
            priority="HIGH",
            approval_status="PENDING_APPROVAL",
        )
        db.add_all([p_conc, p_rej])
        db.commit()
        conc_id = p_conc.id
        rej_id = p_rej.id

    admin_hdr = _login(red_client, "admin@red.org")

    # Rejecting prevents subsequent approval
    assert red_client.post(f"/api/transfers/{rej_id}/reject", headers=admin_hdr).status_code == 200
    assert red_client.post(f"/api/transfers/{rej_id}/approve", headers=admin_hdr).status_code == 409

    # Concurrent approvals: 4 threads attempt to approve the exact same proposal simultaneously
    def _try_approve(_i: int) -> int:
        return red_client.post(f"/api/transfers/{conc_id}/approve", headers=admin_hdr).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_try_approve, range(4)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 3

    with red_db() as db:
        batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_number == "CONC-BATCH"))
        assert batch.available_quantity == 200
        assert batch.reserved_quantity == 300
