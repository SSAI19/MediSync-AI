"""Isolated tests for predictive forecasting, stockout risk, FEFO expiry, and analytics API."""

from datetime import date, timedelta
import math

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models import (
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    TransferProposal,
    User,
)
from app.services.expiry_service import evaluate_batch_expiry_alerts, list_expiry_alerts
from app.services.forecasting_service import generate_forecasts_map, list_forecasts
from app.services.risk_service import compute_stockout_risks


@pytest.fixture()
def isolated_db(tmp_path):
    """Create a fresh isolated SQLite database without using the seeded database."""
    db_file = tmp_path / "isolated_analytics.db"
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
        fac1 = Facility(
            facility_code="ISO-FAC-1",
            facility_name="Isolated Hospital One",
            facility_type="General Hospital",
            address="1 Test Road",
            city="Chennai",
            state="Tamil Nadu",
            latitude=13.0,
            longitude=80.0,
            contact_person="Dr. One",
            contact_number="111-111",
            is_active=True,
        )
        fac2 = Facility(
            facility_code="ISO-FAC-2",
            facility_name="Isolated Clinic Two",
            facility_type="Clinic",
            address="2 Test Road",
            city="Madurai",
            state="Tamil Nadu",
            latitude=9.9,
            longitude=78.1,
            contact_person="Dr. Two",
            contact_number="222-222",
            is_active=True,
        )
        db.add_all([fac1, fac2])
        db.flush()

        pw_hash = hash_password("TestSecret!2026")
        admin = User(
            full_name="Isolated Admin",
            email="admin@isolated.org",
            hashed_password=pw_hash,
            role="Admin",
            facility_id=None,
            is_active=True,
        )
        fm1 = User(
            full_name="Facility One Manager",
            email="fm1@isolated.org",
            hashed_password=pw_hash,
            role="Facility Manager",
            facility_id=fac1.id,
            is_active=True,
        )
        db.add_all([admin, fm1])

        med = Medicine(
            medicine_code="ISO-MED-1",
            medicine_name="Test Amoxicillin",
            generic_name="Amoxicillin",
            category="Antibiotic",
            dosage_form="Capsule",
            strength="500mg",
            unit_of_measure="capsules",
            requires_cold_chain=False,
            minimum_stock_level=100,
            safety_stock_level=150,
            standard_supplier_lead_time=7,
        )
        db.add(med)
        db.commit()

    yield SessionFactory
    engine.dispose()


@pytest.fixture()
def isolated_client(isolated_db, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    app = create_application()

    def override_get_db():
        db = isolated_db()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": "TestSecret!2026"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _seed_consumption(db, facility_id: int, medicine_id: int, quantities_by_offset: dict[int, int], today: date):
    for offset, qty in quantities_by_offset.items():
        db.add(
            ConsumptionRecord(
                facility_id=facility_id,
                medicine_id=medicine_id,
                consumption_date=today - timedelta(days=offset),
                quantity_consumed=qty,
            )
        )
    db.commit()


# ---------------------------------------------------------------------------
# 1. Forecasting tests
# ---------------------------------------------------------------------------


def test_forecast_normal_increasing_decreasing_and_reproducible(isolated_db):
    today = date.today()
    with isolated_db() as db:
        # Normal steady consumption: 20/day for 30 days at fac1
        _seed_consumption(db, 1, 1, {d: 20 for d in range(1, 31)}, today)
        f1 = list_forecasts(db, facility_id=1, medicine_id=1, horizon_days=14, today=today)
        f2 = list_forecasts(db, facility_id=1, medicine_id=1, horizon_days=14, today=today)
        assert f1.model_dump() == f2.model_dump()  # strictly reproducible

        item = f1.items[0]
        assert item.data_status == "SUFFICIENT"
        assert item.is_prediction is True
        assert item.average_daily_consumption == 20.0
        assert item.forecast_daily_demand == 20.0
        assert item.forecast_7d == 140.0
        assert item.forecast_14d == 280.0
        assert item.forecast_30d == 600.0
        assert item.projected_demand == 280.0
        assert item.trend_direction == "STABLE"

        # Increasing consumption at fac2: older 10/day -> recent 40/day
        inc_data = {d: (40 if d <= 7 else 10) for d in range(1, 31)}
        _seed_consumption(db, 2, 1, inc_data, today)
        inc_item = list_forecasts(db, facility_id=2, medicine_id=1, horizon_days=7, today=today).items[0]
        assert inc_item.trend_direction == "INCREASING"
        assert inc_item.forecast_daily_demand > inc_item.average_daily_consumption

        # Decreasing consumption: replace fac2 with older 40/day -> recent 10/day
        db.query(ConsumptionRecord).filter(ConsumptionRecord.facility_id == 2).delete()
        db.commit()
        dec_data = {d: (10 if d <= 7 else 40) for d in range(1, 31)}
        _seed_consumption(db, 2, 1, dec_data, today)
        dec_item = list_forecasts(db, facility_id=2, medicine_id=1, horizon_days=7, today=today).items[0]
        assert dec_item.trend_direction == "DECREASING"
        assert dec_item.forecast_daily_demand < dec_item.average_daily_consumption


def test_forecast_missing_dates_zero_consumption_and_insufficient_history(isolated_db):
    today = date.today()
    with isolated_db() as db:
        # Missing dates: 15 alternating days of 30 units across 30-day window at fac1
        sparse_data = {d: 30 for d in range(1, 30, 2)}
        _seed_consumption(db, 1, 1, sparse_data, today)
        sparse_item = list_forecasts(db, facility_id=1, medicine_id=1, today=today).items[0]
        assert sparse_item.data_status == "SUFFICIENT"
        assert sparse_item.recorded_days == 15
        assert sparse_item.missing_days == 15
        assert math.isfinite(sparse_item.forecast_daily_demand)
        assert sparse_item.forecast_daily_demand > 0

        # Zero consumption across 15 recorded days at fac2
        _seed_consumption(db, 2, 1, {d: 0 for d in range(1, 16)}, today)
        zero_item = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert zero_item.data_status == "SUFFICIENT"
        assert zero_item.average_daily_consumption == 0.0
        assert zero_item.forecast_daily_demand == 0.0
        assert zero_item.projected_demand == 0.0
        assert zero_item.days_of_stock_remaining is None
        assert zero_item.estimated_stockout_date is None

        # Insufficient history: 2 days only
        db.query(ConsumptionRecord).filter(ConsumptionRecord.facility_id == 2).delete()
        db.commit()
        _seed_consumption(db, 2, 1, {1: 25, 2: 25}, today)
        insuff_item = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert insuff_item.data_status == "INSUFFICIENT_DATA"
        assert insuff_item.projected_demand is None
        assert insuff_item.estimated_stockout_date is None
        assert insuff_item.confidence_level == "LOW"


# ---------------------------------------------------------------------------
# 2. Stockout risk tests
# ---------------------------------------------------------------------------


def test_stockout_risk_scenarios_and_edge_cases(isolated_db):
    today = date.today()
    with isolated_db() as db:
        # Add 20/day consumption for fac1, 0 consumption history for fac2 (no history)
        _seed_consumption(db, 1, 1, {d: 20 for d in range(1, 31)}, today)

        # Case A: Healthy stock (1000 usable -> 50 days > lead_time 7 + 7)
        b1 = InventoryBatch(
            facility_id=1,
            medicine_id=1,
            batch_number="ISO-HEALTHY",
            manufacturing_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=180),
            received_date=today - timedelta(days=10),
            initial_quantity=1000,
            available_quantity=1000,
            reserved_quantity=50,
            unit_cost=5.0,
            storage_location="Vault",
            batch_status="ACTIVE",
        )
        db.add(b1)
        db.commit()
        r_healthy = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert r_healthy.risk_level == "LOW"
        assert r_healthy.projected_shortage_quantity == 0
        assert r_healthy.days_of_stock == 50.0

        # Case B: Critical low stock (40 usable -> 2 days <= critical threshold)
        b1.available_quantity = 40
        db.commit()
        r_crit = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert r_crit.risk_level == "CRITICAL"
        assert r_crit.projected_shortage_quantity > 0

        # Case C: Incoming shipment arriving BEFORE stockout mitigates risk
        shp = IncomingShipment(
            facility_id=1,
            medicine_id=1,
            batch_number="ISO-IN-EARLY",
            expected_quantity=600,
            expected_arrival_date=today + timedelta(days=1),
            supplier_name="Early Supplier",
            shipment_status="IN_TRANSIT",
        )
        b1.available_quantity = 60  # 3.0 days -> arrives day 1 before stockout!
        db.add(shp)
        db.commit()
        r_mitigated = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert r_mitigated.incoming_arrives_before_stockout is True
        assert r_mitigated.risk_level == "LOW"
        assert r_mitigated.projected_shortage_quantity == 0

        # Case D: Delayed shipment arriving AFTER projected stockout
        shp.expected_arrival_date = today + timedelta(days=10)
        shp.shipment_status = "DELAYED"
        db.commit()
        r_late = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert r_late.incoming_arrives_before_stockout is False
        assert r_late.has_delayed_shipment is True
        assert r_late.risk_level == "CRITICAL"
        assert r_late.projected_shortage_quantity > 0

        # Case E: Only expired inventory excluded from usable stock + zero stock
        db.delete(shp)
        b1.expiry_date = today - timedelta(days=2)
        b1.batch_status = "EXPIRED"
        db.commit()
        r_expired_only = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert r_expired_only.current_usable_quantity == 0
        assert r_expired_only.only_expired_stock is True
        assert r_expired_only.risk_level == "CRITICAL"

        # Case F: No consumption history (fac2)
        r_no_hist = compute_stockout_risks(db, facility_id=2, medicine_id=1, today=today)[0]
        assert r_no_hist.data_status == "INSUFFICIENT_DATA"
        assert r_no_hist.days_of_stock is None
        assert r_no_hist.expected_stockout_date is None
        assert r_no_hist.projected_shortage_quantity == 0


# ---------------------------------------------------------------------------
# 3. Expiry intelligence tests
# ---------------------------------------------------------------------------


def test_expiry_windows_fefo_ordering_and_restricted_quantities(isolated_db):
    today = date.today()
    with isolated_db() as db:
        _seed_consumption(db, 1, 1, {d: 10 for d in range(1, 31)}, today)

        batches = [
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="EXP-PAST",
                manufacturing_date=today - timedelta(days=100),
                expiry_date=today - timedelta(days=3),
                received_date=today - timedelta(days=80),
                initial_quantity=100,
                available_quantity=50,
                reserved_quantity=0,
                unit_cost=5.0,
                storage_location="Vault",
                batch_status="EXPIRED",
            ),
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="EXP-7D",
                manufacturing_date=today - timedelta(days=100),
                expiry_date=today + timedelta(days=5),
                received_date=today - timedelta(days=80),
                initial_quantity=200,
                available_quantity=120,
                reserved_quantity=20,
                unit_cost=5.0,
                storage_location="Vault",
                batch_status="ACTIVE",
            ),
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="EXP-30D",
                manufacturing_date=today - timedelta(days=100),
                expiry_date=today + timedelta(days=20),
                received_date=today - timedelta(days=80),
                initial_quantity=300,
                available_quantity=250,
                reserved_quantity=0,
                unit_cost=5.0,
                storage_location="Vault",
                batch_status="ACTIVE",
            ),
            InventoryBatch(
                facility_id=1,
                medicine_id=1,
                batch_number="EXP-60D-QUAR",
                manufacturing_date=today - timedelta(days=100),
                expiry_date=today + timedelta(days=45),
                received_date=today - timedelta(days=80),
                initial_quantity=100,
                available_quantity=0,
                reserved_quantity=60,
                unit_cost=5.0,
                storage_location="Quarantine",
                batch_status="QUARANTINE_REVIEW",
            ),
        ]
        db.add_all(batches)
        db.commit()

        res_60 = list_expiry_alerts(db, facility_id=1, max_days_to_expiry=60, today=today)
        assert res_60.expired_count == 1
        assert res_60.within_7_days_count == 1
        assert res_60.within_30_days_count == 2
        assert res_60.within_60_days_count == 3

        by_num = {a.batch_number: a for a in res_60.items}
        # FEFO rank order by expiry date: EXP-PAST (1), EXP-7D (2), EXP-30D (3), EXP-60D-QUAR (4)
        assert by_num["EXP-PAST"].fefo_rank == 1
        assert by_num["EXP-PAST"].expiry_risk_level == "EXPIRED"
        assert by_num["EXP-PAST"].is_transfer_eligible is False

        assert by_num["EXP-7D"].fefo_rank == 2
        assert by_num["EXP-7D"].expiry_window == "WITHIN_7_DAYS"
        assert by_num["EXP-7D"].expiry_risk_level == "CRITICAL"
        # 5 days * 10/day = 50 consumed before expiry; 120 - 50 = 70 wastage
        assert by_num["EXP-7D"].expected_consumption_before_expiry == 50
        assert by_num["EXP-7D"].potential_wastage_quantity == 70

        assert by_num["EXP-30D"].fefo_rank == 3
        assert by_num["EXP-30D"].expiry_window == "WITHIN_30_DAYS"
        # First 5 days used by EXP-7D -> 15 remaining days * 10/day = 150 consumed; 250 - 150 = 100 wastage
        assert by_num["EXP-30D"].expected_consumption_before_expiry == 150
        assert by_num["EXP-30D"].potential_wastage_quantity == 100

        assert by_num["EXP-60D-QUAR"].fefo_rank == 4
        assert by_num["EXP-60D-QUAR"].expiry_window == "WITHIN_60_DAYS"
        assert by_num["EXP-60D-QUAR"].is_transfer_eligible is False
        assert by_num["EXP-60D-QUAR"].reserved_quantity == 60
        assert by_num["EXP-60D-QUAR"].restriction_reason is not None


# ---------------------------------------------------------------------------
# 4. API and security tests
# ---------------------------------------------------------------------------


def test_analytics_api_auth_rbac_validation_and_empty_sets(isolated_client: TestClient, isolated_db):
    today = date.today()
    with isolated_db() as db:
        _seed_consumption(db, 1, 1, {d: 15 for d in range(1, 31)}, today)

    endpoints = [
        "/api/analytics/forecast",
        "/api/analytics/stockout-risks",
        "/api/analytics/expiry-risks",
        "/api/analytics/summary",
    ]

    # Missing authentication token -> 401
    for path in endpoints:
        assert isolated_client.get(path).status_code == 401

    # Invalid / tampered token -> 401
    bad_headers = {"Authorization": "Bearer tampered.invalid.token"}
    for path in endpoints:
        assert isolated_client.get(path, headers=bad_headers).status_code == 401

    # Expired token -> 401
    settings = get_settings()
    expired_token = create_access_token(
        subject="1",
        role="Admin",
        facility_id=None,
        secret_key=settings.secret_key,
        expires_minutes=-5,
    )
    for path in endpoints:
        assert (
            isolated_client.get(
                path, headers={"Authorization": f"Bearer {expired_token}"}
            ).status_code
            == 401
        )

    # Admin authenticated requests -> 200
    admin_headers = _login(isolated_client, "admin@isolated.org")
    for path in endpoints:
        res = isolated_client.get(path, headers=admin_headers)
        assert res.status_code == 200

    # Facility Manager: allowed for own facility (1), automatically scoped when omitted, 403 for facility 2
    fm_headers = _login(isolated_client, "fm1@isolated.org")
    fm_forecast = isolated_client.get("/api/analytics/forecast", headers=fm_headers)
    assert fm_forecast.status_code == 200
    assert all(item["facility_id"] == 1 for item in fm_forecast.json()["items"])

    for path in endpoints:
        forbidden_res = isolated_client.get(f"{path}?facility_id=2", headers=fm_headers)
        assert forbidden_res.status_code == 403

    # Invalid query parameters -> 422
    assert isolated_client.get("/api/analytics/forecast?horizon_days=10", headers=admin_headers).status_code == 422
    assert isolated_client.get("/api/analytics/expiry-risks?days=45", headers=admin_headers).status_code == 422
    assert isolated_client.get("/api/analytics/stockout-risks?risk_level=BOGUS", headers=admin_headers).status_code == 422
    assert isolated_client.get("/api/analytics/forecast?facility_id=0", headers=admin_headers).status_code == 422

    # Empty result sets -> 200 with empty items
    empty_fc = isolated_client.get("/api/analytics/forecast?facility_id=9999", headers=admin_headers)
    assert empty_fc.status_code == 200
    assert empty_fc.json()["total"] == 0
    assert empty_fc.json()["items"] == []

    empty_exp = isolated_client.get("/api/analytics/expiry-risks?facility_id=9999&days=7", headers=admin_headers)
    assert empty_exp.status_code == 200
    assert empty_exp.json()["total"] == 0
    assert empty_exp.json()["items"] == []


# ---------------------------------------------------------------------------
# 5. Independent hand-calculated audit verification tests
# ---------------------------------------------------------------------------


def test_audit_hand_calculated_wma_window_clamp_missing_vs_zero_and_spikes(isolated_db):
    today = date.today()
    with isolated_db() as db:
        # Hand-calculated WMA: older 16d = 10/d, mid 7d = 20/d, recent 7d = 40/d
        # Plus extra 5 older days (offsets 30..34) that MUST be clamped outside 30-day window.
        # Expected WMA = 0.50*40 + 0.30*20 + 0.20*10 = 20 + 6 + 2 = 28.00
        # Expected SMA = (16*10 + 7*20 + 7*40) / 30 = 580 / 30 = 19.33
        series_35d = {}
        for offset in range(0, 35):
            if offset < 7:
                series_35d[offset] = 40
            elif offset < 14:
                series_35d[offset] = 20
            else:
                series_35d[offset] = 10
        _seed_consumption(db, 1, 1, series_35d, today)

        fc_7 = list_forecasts(db, facility_id=1, medicine_id=1, horizon_days=7, today=today).items[0]
        fc_14 = list_forecasts(db, facility_id=1, medicine_id=1, horizon_days=14, today=today).items[0]
        fc_30 = list_forecasts(db, facility_id=1, medicine_id=1, horizon_days=30, today=today).items[0]

        assert fc_30.recorded_days == 30
        assert fc_30.missing_days == 0
        assert fc_30.zero_consumption_days == 0
        assert fc_30.average_daily_consumption == 19.33
        assert fc_30.forecast_daily_demand == 28.0
        assert fc_30.spike_days_detected == 0  # sustained 7-day shift not dampened
        assert fc_7.projected_demand == round(28.0 * 7, 1) == 196.0
        assert fc_14.projected_demand == round(28.0 * 14, 1) == 392.0
        assert fc_30.projected_demand == round(28.0 * 30, 1) == 840.0

        # Distinguish missing dates from genuine zero-consumption days at fac2:
        # 15 alternating recorded days of 30/day -> 15 missing dates, 0 recorded zeros -> 30.0/day
        _seed_consumption(db, 2, 1, {d: 30 for d in range(1, 30, 2)}, today)
        missing_fc = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert missing_fc.recorded_days == 15
        assert missing_fc.missing_days == 15
        assert missing_fc.zero_consumption_days == 0
        assert missing_fc.average_daily_consumption == 30.0
        assert missing_fc.forecast_daily_demand == 30.0

        # Now explicitly record 0 on the even days -> 0 missing dates, 15 genuine zeros
        # Recent 7d (offsets 1..7) has 4x30 + 3x0 = 120/7; mid 7d (8..14) has 3x30 + 4x0 = 90/7; older 16d = 15.0
        # Exact WMA = 0.50*(120/7) + 0.30*(90/7) + 0.20*15.0 = 15.43
        _seed_consumption(db, 2, 1, {d: 0 for d in range(2, 31, 2)}, today)
        zero_fc = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert zero_fc.recorded_days == 30
        assert zero_fc.missing_days == 0
        assert zero_fc.zero_consumption_days == 15
        assert zero_fc.average_daily_consumption == 15.0
        assert zero_fc.forecast_daily_demand == round(0.5 * (120 / 7) + 0.3 * (90 / 7) + 0.2 * 15.0, 2)

        # Enforce minimum 5 recorded days boundary (4 days = INSUFFICIENT_DATA, 5 days = SUFFICIENT)
        db.query(ConsumptionRecord).filter(ConsumptionRecord.facility_id == 2).delete()
        db.commit()
        _seed_consumption(db, 2, 1, {1: 12, 2: 12, 3: 12, 4: 12}, today)
        four_days = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert four_days.data_status == "INSUFFICIENT_DATA"
        assert four_days.projected_demand is None

        _seed_consumption(db, 2, 1, {5: 12}, today)
        five_days = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert five_days.data_status == "SUFFICIENT"
        assert five_days.forecast_daily_demand == 12.0

        # Single extreme outlier spike dampened without NaN
        db.query(ConsumptionRecord).filter(ConsumptionRecord.facility_id == 2).delete()
        db.commit()
        spike_series = {d: 10 for d in range(1, 31)}
        spike_series[1] = 200
        _seed_consumption(db, 2, 1, spike_series, today)
        spike_fc = list_forecasts(db, facility_id=2, medicine_id=1, today=today).items[0]
        assert spike_fc.spike_days_detected == 1
        assert 10.0 < spike_fc.forecast_daily_demand < 30.0


def test_audit_stockout_reserved_delayed_and_no_double_counting(isolated_db):
    today = date.today()
    with isolated_db() as db:
        _seed_consumption(db, 1, 1, {d: 20 for d in range(1, 31)}, today)

        # Scenario G: Reserved stock (100 available + 80 reserved -> usable must be 100 -> 5.0d)
        batch = InventoryBatch(
            facility_id=1,
            medicine_id=1,
            batch_number="AUDIT-RES",
            manufacturing_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=180),
            received_date=today - timedelta(days=10),
            initial_quantity=200,
            available_quantity=100,
            reserved_quantity=80,
            unit_cost=5.0,
            storage_location="Vault",
            batch_status="ACTIVE",
        )
        db.add(batch)

        # Active incoming shipment (300) + APPROVED transfer (200) = 500
        # PENDING_APPROVAL transfer (400) and RECEIVED shipment (900) must NOT be counted
        db.add_all(
            [
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="AUDIT-SHP-DELAYED",
                    expected_quantity=300,
                    expected_arrival_date=today + timedelta(days=4),
                    supplier_name="Supplier A",
                    shipment_status="DELAYED",
                ),
                IncomingShipment(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="AUDIT-SHP-RCVD",
                    expected_quantity=900,
                    expected_arrival_date=today + timedelta(days=1),
                    supplier_name="Supplier B",
                    shipment_status="RECEIVED",
                ),
                TransferProposal(
                    source_facility_id=2,
                    destination_facility_id=1,
                    medicine_id=1,
                    batch_id=None,
                    proposed_quantity=200,
                    transport_duration_days=2,
                    estimated_arrival_date=today + timedelta(days=3),
                    recommendation_reason="Approved transfer",
                    priority="HIGH",
                    approval_status="APPROVED",
                ),
                TransferProposal(
                    source_facility_id=2,
                    destination_facility_id=1,
                    medicine_id=1,
                    batch_id=None,
                    proposed_quantity=400,
                    transport_duration_days=1,
                    estimated_arrival_date=today + timedelta(days=1),
                    recommendation_reason="Pending only",
                    priority="MEDIUM",
                    approval_status="PENDING_APPROVAL",
                ),
            ]
        )
        db.commit()

        risk = compute_stockout_risks(db, facility_id=1, medicine_id=1, today=today)[0]
        assert risk.current_usable_quantity == 100
        assert risk.reserved_quantity == 80
        assert risk.days_of_stock == 5.0
        assert risk.expected_stockout_date == today + timedelta(days=5)
        assert risk.incoming_quantity == 500  # 300 delayed + 200 approved; no pending/received
        assert risk.earliest_incoming_arrival == today + timedelta(days=3)
        assert risk.incoming_arrives_before_stockout is True
        assert risk.has_delayed_shipment is True
        # Usable (100) < safety_stock (150) with DELAYED shipment -> must not be rated LOW
        assert risk.risk_level == "MEDIUM"
        # 30d demand = 600, usable + incoming = 600 -> shortage = 0
        assert risk.projected_shortage_quantity == 0


def test_audit_hand_calculated_fefo_expiry(isolated_db):
    today = date.today()
    with isolated_db() as db:
        _seed_consumption(db, 1, 1, {d: 10 for d in range(1, 31)}, today)
        db.add_all(
            [
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="FEFO-1",
                    manufacturing_date=today - timedelta(days=90),
                    expiry_date=today + timedelta(days=5),
                    received_date=today - timedelta(days=60),
                    initial_quantity=100,
                    available_quantity=100,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="FEFO-2",
                    manufacturing_date=today - timedelta(days=90),
                    expiry_date=today + timedelta(days=15),
                    received_date=today - timedelta(days=60),
                    initial_quantity=120,
                    available_quantity=120,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Vault",
                    batch_status="ACTIVE",
                ),
                InventoryBatch(
                    facility_id=1,
                    medicine_id=1,
                    batch_number="FEFO-3-QUAR",
                    manufacturing_date=today - timedelta(days=90),
                    expiry_date=today + timedelta(days=25),
                    received_date=today - timedelta(days=60),
                    initial_quantity=80,
                    available_quantity=80,
                    reserved_quantity=0,
                    unit_cost=5.0,
                    storage_location="Quarantine",
                    batch_status="QUARANTINE",
                ),
            ]
        )
        db.commit()

        alerts = evaluate_batch_expiry_alerts(db, facility_id=1, medicine_id=1, today=today)
        by_num = {a.batch_number: a for a in alerts}

        # FEFO-1: 5 days * 10/d = 50 consumed -> 50 wastage
        assert by_num["FEFO-1"].fefo_rank == 1
        assert by_num["FEFO-1"].expected_consumption_before_expiry == 50
        assert by_num["FEFO-1"].potential_wastage_quantity == 50

        # FEFO-2: prior 5 days used by FEFO-1 -> 10 remaining days * 10/d = 100 consumed -> 20 wastage
        assert by_num["FEFO-2"].fefo_rank == 2
        assert by_num["FEFO-2"].expected_consumption_before_expiry == 100
        assert by_num["FEFO-2"].potential_wastage_quantity == 20

        # FEFO-3-QUAR: QUARANTINE -> 0 consumed -> 80 wastage, not transfer eligible
        assert by_num["FEFO-3-QUAR"].fefo_rank == 3
        assert by_num["FEFO-3-QUAR"].expected_consumption_before_expiry == 0
        assert by_num["FEFO-3-QUAR"].potential_wastage_quantity == 80
        assert by_num["FEFO-3-QUAR"].is_transfer_eligible is False

