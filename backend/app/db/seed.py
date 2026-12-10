"""Idempotent synthetic healthcare dataset generator for Tamil Nadu facilities."""

from datetime import date, datetime, timedelta, timezone
import json
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    AuditLog,
    ColdChainReading,
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    Notification,
    TransferHistory,
    TransferProposal,
    User,
)
from app.services.cold_chain_service import classify_temperature_alert


def seed_database(
    db: Session,
    demo_password: str | None = None,
    *,
    allow_production_manual_seed: bool = False,
) -> bool:
    """Populate the database with a realistic Tamil Nadu synthetic dataset if empty.

    Safe to rerun multiple times; exits without changes when already populated.
    Returns True if seeding ran, False if records already existed.
    """
    settings = get_settings()
    if settings.app_env == "production" and not allow_production_manual_seed:
        raise RuntimeError(
            "Synthetic demo data seeding is disabled in production. "
            "Use scripts/seed_db.py --allow-production-demo-seed for explicit manual demo initialization."
        )

    if db.scalar(select(Facility.id).limit(1)) is not None:
        return False

    seeded_password = demo_password or settings.demo_user_password
    if not seeded_password:
        raise RuntimeError(
            "Set DEMO_USER_PASSWORD in the environment before seeding synthetic accounts."
        )
    if len(seeded_password) < 12:
        raise RuntimeError("DEMO_USER_PASSWORD must contain at least 12 characters.")
    if settings.app_env == "production":
        lowered = seeded_password.lower()
        if any(
            token in lowered
            for token in ("change_me", "placeholder", "demo!2026", "password123")
        ):
            raise RuntimeError(
                "Production manual demo seeding requires a unique non-placeholder DEMO_USER_PASSWORD."
            )

    today = date.today()
    now_utc = datetime.now(timezone.utc)
    rng = np.random.default_rng(2026)

    # 1. Five fictional healthcare facilities across Tamil Nadu, India
    facilities_data = [
        {
            "facility_code": "TN-CHE-001",
            "facility_name": "Cauvery Metro Medical Centre",
            "facility_type": "Tertiary Care Hospital",
            "address": "42 Anna Salai, Teynampet",
            "city": "Chennai",
            "state": "Tamil Nadu",
            "latitude": 13.0827,
            "longitude": 80.2707,
            "contact_person": "Dr. Aravind Subramanian",
            "contact_number": "+91-44-2815-4100",
            "is_active": True,
        },
        {
            "facility_code": "TN-CBE-002",
            "facility_name": "Kovai Apex General Hospital",
            "facility_type": "Regional Referral Hospital",
            "address": "118 Avinashi Road, Peelamedu",
            "city": "Coimbatore",
            "state": "Tamil Nadu",
            "latitude": 11.0168,
            "longitude": 76.9558,
            "contact_person": "Dr. Meenakshi Sundaram",
            "contact_number": "+91-422-259-8200",
            "is_active": True,
        },
        {
            "facility_code": "TN-MDU-003",
            "facility_name": "Vaigai District Specialty Clinic",
            "facility_type": "Specialty & Trauma Clinic",
            "address": "19 Alagar Kovil Main Road, Tallakulam",
            "city": "Madurai",
            "state": "Tamil Nadu",
            "latitude": 9.9252,
            "longitude": 78.1198,
            "contact_person": "Dr. Karthikeyan Natarajan",
            "contact_number": "+91-452-253-6400",
            "is_active": True,
        },
        {
            "facility_code": "TN-TRY-004",
            "facility_name": "Rockfort Community Health Hub",
            "facility_type": "Community Hospital",
            "address": "74 Thillai Nagar 10th Cross",
            "city": "Tiruchirappalli",
            "state": "Tamil Nadu",
            "latitude": 10.7905,
            "longitude": 78.7047,
            "contact_person": "Dr. Kavitha Balasubramanian",
            "contact_number": "+91-431-274-3300",
            "is_active": True,
        },
        {
            "facility_code": "TN-SLM-005",
            "facility_name": "Yercaud Foothills Medical Center",
            "facility_type": "District General Hospital",
            "address": "205 Omalur Main Road, Fairlands",
            "city": "Salem",
            "state": "Tamil Nadu",
            "latitude": 11.6643,
            "longitude": 78.1460,
            "contact_person": "Dr. Senthil Kumaran",
            "contact_number": "+91-427-244-5500",
            "is_active": True,
        },
    ]
    facilities = [Facility(**item) for item in facilities_data]
    db.add_all(facilities)
    db.flush()

    # 2. Users (Admin + Facility & Inventory Managers)
    demo_hash = hash_password(seeded_password)
    users = [
        User(
            full_name="Priya Venkatesh",
            email="admin@medisync-tn.org",
            hashed_password=demo_hash,
            role="Admin",
            facility_id=None,
            is_active=True,
        ),
        User(
            full_name="Dr. Aravind Subramanian",
            email="aravind.chennai@medisync-tn.org",
            hashed_password=demo_hash,
            role="Facility Manager",
            facility_id=facilities[0].id,
            is_active=True,
        ),
        User(
            full_name="Ramesh Krishnan",
            email="inventory.coimbatore@medisync-tn.org",
            hashed_password=demo_hash,
            role="Inventory Manager",
            facility_id=facilities[1].id,
            is_active=True,
        ),
        User(
            full_name="Lakshmi Narayanan",
            email="inventory.madurai@medisync-tn.org",
            hashed_password=demo_hash,
            role="Inventory Manager",
            facility_id=facilities[2].id,
            is_active=True,
        ),
        User(
            full_name="Dr. Kavitha Balasubramanian",
            email="kavitha.trichy@medisync-tn.org",
            hashed_password=demo_hash,
            role="Facility Manager",
            facility_id=facilities[3].id,
            is_active=True,
        ),
    ]
    db.add_all(users)
    db.flush()

    # 3. Fifteen medicines (including cold-chain biologics/vaccines & varied lead times)
    medicines_data = [
        ("MED-AMX-001", "Amoxicillin 500mg", "Amoxicillin Trihydrate", "Antibiotic", "Capsule", "500mg", "capsules", False, 350, 500, 7, 12.50),
        ("MED-INS-002", "Insulin Glargine 100U/mL", "Insulin Glargine", "Endocrinology", "Pre-filled Pen", "100U/mL", "pens", True, 120, 180, 9, 480.00),
        ("MED-EPI-003", "Epinephrine 0.3mg", "Epinephrine", "Emergency", "Auto-Injector", "0.3mg", "units", False, 80, 120, 5, 950.00),
        ("MED-CEF-004", "Ceftriaxone 1g IV", "Ceftriaxone Sodium", "Antibiotic", "Vial", "1g", "vials", False, 180, 260, 6, 85.00),
        ("MED-PAR-005", "Paracetamol 500mg", "Acetaminophen", "Analgesic", "Tablet", "500mg", "tablets", False, 800, 1200, 3, 2.40),
        ("MED-MET-006", "Metformin 850mg", "Metformin Hydrochloride", "Endocrinology", "Tablet", "850mg", "tablets", False, 500, 750, 4, 4.20),
        ("MED-ALB-007", "Salbutamol 100mcg", "Albuterol Sulfate", "Respiratory", "Inhaler", "100mcg", "inhalers", False, 100, 150, 8, 195.00),
        ("MED-ENO-008", "Enoxaparin 40mg", "Enoxaparin Sodium", "Cardiovascular", "Syringe", "40mg/0.4mL", "syringes", False, 150, 220, 10, 310.00),
        ("MED-NSL-009", "Normal Saline 0.9%", "Sodium Chloride", "IV Fluid", "IV Bag", "1000mL", "bags", False, 400, 600, 4, 45.00),
        ("MED-HEP-010", "Heparin Sodium 5000U", "Heparin Sodium", "Cardiovascular", "Vial", "5000U/mL", "vials", False, 140, 200, 11, 160.00),
        ("MED-OND-011", "Ondansetron 4mg IV", "Ondansetron HCl", "Gastrointestinal", "Vial", "4mg/2mL", "vials", False, 200, 300, 5, 38.00),
        ("MED-MOR-012", "Morphine Sulfate 10mg", "Morphine Sulfate", "Analgesic", "Ampoule", "10mg/mL", "ampoules", False, 90, 140, 14, 210.00),
        ("MED-RAB-013", "Anti-Rabies Vaccine", "Purified Chick Embryo Cell", "Vaccine", "Vial", "2.5 IU", "vials", True, 90, 140, 8, 340.00),
        ("MED-OXY-014", "Oxytocin 10 IU", "Oxytocin", "Maternal Care", "Ampoule", "10 IU/mL", "ampoules", True, 110, 170, 7, 52.00),
        ("MED-TET-015", "Tetanus Toxoid 0.5mL", "Tetanus Toxoid", "Vaccine", "Vial", "0.5mL", "vials", True, 130, 200, 6, 36.00),
    ]

    medicines: list[Medicine] = []
    unit_cost_map: dict[str, float] = {}
    for (
        code,
        name,
        generic,
        cat,
        form,
        strength,
        uom,
        cold,
        min_lvl,
        safe_lvl,
        lead,
        cost,
    ) in medicines_data:
        unit_cost_map[code] = cost
        medicines.append(
            Medicine(
                medicine_code=code,
                medicine_name=name,
                generic_name=generic,
                category=cat,
                dosage_form=form,
                strength=strength,
                unit_of_measure=uom,
                requires_cold_chain=cold,
                minimum_stock_level=min_lvl,
                safety_stock_level=safe_lvl,
                standard_supplier_lead_time=lead,
            )
        )
    db.add_all(medicines)
    db.flush()

    med_by_code = {m.medicine_code: m for m in medicines}

    # 4. Inventory Batches (4 batches per medicine = 60 batches + scenario-specific batches)
    batches: list[InventoryBatch] = []
    expiry_windows = [22, 45, 78, 135, 210, 310, 420, 510]
    zones = ["Main Vault A1", "Dispensing Bay B2", "Reserve Rack R3", "Quarantine/Staging S1"]

    def make_batch(
        fac_idx: int,
        med: Medicine,
        batch_num: str,
        init_qty: int,
        avail_qty: int,
        res_qty: int,
        exp_days: int,
        mfg_days_ago: int,
        status: str = "ACTIVE",
        location: str | None = None,
    ) -> InventoryBatch:
        mfg = today - timedelta(days=mfg_days_ago)
        recv = mfg + timedelta(days=18)
        exp = today + timedelta(days=exp_days)
        loc = location or ("Cold Room C1 (2-8C)" if med.requires_cold_chain else zones[fac_idx % 4])
        return InventoryBatch(
            facility_id=facilities[fac_idx].id,
            medicine_id=med.id,
            batch_number=batch_num,
            manufacturing_date=mfg,
            expiry_date=exp,
            received_date=min(recv, today - timedelta(days=1)),
            initial_quantity=init_qty,
            available_quantity=avail_qty,
            reserved_quantity=res_qty,
            unit_cost=unit_cost_map[med.medicine_code],
            storage_location=loc,
            batch_status=status,
        )

    # Scenario 1: Predicted shortage at Facility A (Chennai) for MED-AMX-001
    amx = med_by_code["MED-AMX-001"]
    shortage_batch = make_batch(0, amx, "BN-CHE-AMX-01", 600, 90, 10, 145, 180)
    batches.append(shortage_batch)

    # Scenario 2 & 4: Surplus inventory at Facility B (Coimbatore) for MED-AMX-001
    surplus_batch_1 = make_batch(1, amx, "BN-CBE-AMX-01", 3000, 2800, 0, 240, 95)
    surplus_batch_2 = make_batch(1, amx, "BN-CBE-AMX-02", 1500, 1400, 0, 320, 60)
    batches.extend([surplus_batch_1, surplus_batch_2])

    # Scenario 3: Expiry risk at Facility C (Madurai) for MED-CEF-004
    cef = med_by_code["MED-CEF-004"]
    expiry_risk_batch = make_batch(2, cef, "BN-MDU-CEF-EXP", 900, 720, 0, 16, 340, "EXPIRING_SOON")
    batches.append(expiry_risk_batch)

    # Scenario 5: Cold-chain excursion batch at Facility D (Trichy) for MED-RAB-013
    rab = med_by_code["MED-RAB-013"]
    excursion_batch = make_batch(3, rab, "BN-TRY-RAB-CC1", 400, 310, 20, 190, 110, "QUARANTINE_REVIEW", "Cold Room C2 (2-8C)")
    batches.append(excursion_batch)

    # Generate remaining batches so every medicine has 4-5 batches across facilities
    seq = 100
    for m_idx, med in enumerate(medicines):
        existing_for_med = sum(1 for b in batches if b.medicine_id == med.id)
        needed = max(0, 4 - existing_for_med)
        for slot in range(needed):
            f_idx = (m_idx + slot + 1) % len(facilities)
            # Avoid duplicating Scenario 1 shortage on Facility A for AMX
            if med.medicine_code == "MED-AMX-001" and f_idx == 0:
                f_idx = 4
            exp_offset = expiry_windows[(m_idx * 3 + slot * 2) % len(expiry_windows)]
            init_qty = int(med.minimum_stock_level * rng.uniform(1.4, 2.8))
            reserved = int(init_qty * rng.uniform(0.02, 0.08))
            avail = max(25, init_qty - reserved - int(init_qty * rng.uniform(0.05, 0.2)))
            batches.append(
                make_batch(
                    f_idx,
                    med,
                    f"BN-TN-{today.year}-{seq}",
                    init_qty,
                    avail,
                    reserved,
                    exp_offset,
                    int(rng.integers(60, 240)),
                )
            )
            seq += 1

    db.add_all(batches)
    db.flush()

    # 5. 90 days of historical consumption records for all 5 facilities x 15 medicines
    consumption_rows: list[ConsumptionRecord] = []
    for day_offset in range(90, 0, -1):
        c_date = today - timedelta(days=day_offset)
        weekday_mult = 0.82 if c_date.weekday() >= 5 else 1.07
        for f_idx, fac in enumerate(facilities):
            fac_scale = [1.45, 1.15, 0.85, 0.75, 0.90][f_idx]
            for med in medicines:
                if f_idx == 0 and med.medicine_code == "MED-AMX-001":
                    # Scenario 1: High consumption (~42/day) vs 90 available -> ~2.1 days (< 7d lead time)
                    qty = int(max(30, round(42 * weekday_mult * rng.uniform(0.88, 1.15))))
                elif f_idx == 1 and med.medicine_code == "MED-AMX-001":
                    # Scenario 2: Moderate consumption (~16/day) vs 4,200 available -> large surplus
                    qty = int(max(8, round(16 * weekday_mult * rng.uniform(0.82, 1.18))))
                elif f_idx == 2 and med.medicine_code == "MED-CEF-004":
                    # Scenario 3: Low consumption (~8/day) vs 720 expiring in 16 days
                    qty = int(max(4, round(8 * weekday_mult * rng.uniform(0.80, 1.20))))
                else:
                    base = max(5.0, (med.minimum_stock_level / 22.0) * fac_scale)
                    qty = int(max(1, round(base * weekday_mult * rng.uniform(0.75, 1.25))))

                consumption_rows.append(
                    ConsumptionRecord(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        consumption_date=c_date,
                        quantity_consumed=qty,
                    )
                )

    db.bulk_save_objects(consumption_rows)

    # 6. Incoming Shipments (including Scenario 6 supplier delay)
    shipments = [
        IncomingShipment(
            facility_id=facilities[4].id,
            medicine_id=med_by_code["MED-INS-002"].id,
            batch_number="BN-SLM-INS-901",
            expected_quantity=220,
            expected_arrival_date=today + timedelta(days=6),
            actual_arrival_date=None,
            supplier_name="Bharat Biologics Distributors",
            shipment_status="DELAYED",
        ),
        IncomingShipment(
            facility_id=facilities[0].id,
            medicine_id=amx.id,
            batch_number="BN-CHE-AMX-902",
            expected_quantity=600,
            expected_arrival_date=today + timedelta(days=5),
            actual_arrival_date=None,
            supplier_name="Chennai MedSupply Corp",
            shipment_status="DELAYED",
        ),
        IncomingShipment(
            facility_id=facilities[1].id,
            medicine_id=med_by_code["MED-PAR-005"].id,
            batch_number="BN-CBE-PAR-903",
            expected_quantity=1500,
            expected_arrival_date=today + timedelta(days=2),
            actual_arrival_date=None,
            supplier_name="Southern Pharma Logistics",
            shipment_status="IN_TRANSIT",
        ),
        IncomingShipment(
            facility_id=facilities[2].id,
            medicine_id=med_by_code["MED-EPI-003"].id,
            batch_number="BN-MDU-EPI-904",
            expected_quantity=120,
            expected_arrival_date=today + timedelta(days=4),
            actual_arrival_date=None,
            supplier_name="Apex Lifesciences TN",
            shipment_status="SCHEDULED",
        ),
        IncomingShipment(
            facility_id=facilities[3].id,
            medicine_id=rab.id,
            batch_number="BN-TRY-RAB-905",
            expected_quantity=180,
            expected_arrival_date=today - timedelta(days=2),
            actual_arrival_date=today - timedelta(days=2),
            supplier_name="Bharat Biologics Distributors",
            shipment_status="RECEIVED",
        ),
    ]
    db.add_all(shipments)

    # 7. Operational Transfer Scenarios (Proposals & History for Scenario 4)
    p_completed = TransferProposal(
        source_facility_id=facilities[1].id,
        destination_facility_id=facilities[4].id,
        medicine_id=med_by_code["MED-NSL-009"].id,
        batch_id=next(b.id for b in batches if b.medicine_id == med_by_code["MED-NSL-009"].id),
        proposed_quantity=200,
        transport_duration_days=1,
        estimated_arrival_date=today - timedelta(days=4),
        recommendation_reason="Historical inter-facility stock balancing (Coimbatore to Salem).",
        priority="MEDIUM",
        approval_status="COMPLETED",
        donor_stock_before=1200,
        donor_stock_after=1000,
        receiver_stock_before=180,
        receiver_stock_after=380,
        expiry_suitability="Suitable (> 180 days shelf life on arrival)",
        approved_at=now_utc - timedelta(days=6),
    )
    p_opportunity = TransferProposal(
        source_facility_id=facilities[1].id,
        destination_facility_id=facilities[0].id,
        medicine_id=amx.id,
        batch_id=surplus_batch_1.id,
        proposed_quantity=450,
        transport_duration_days=1,
        estimated_arrival_date=today + timedelta(days=1),
        recommendation_reason=(
            "Facility TN-CBE-002 holds 4,200 surplus units of Amoxicillin 500mg (expiry in 240d); "
            "1-day road transit can cover TN-CHE-001 while supplier shipment is delayed."
        ),
        priority="HIGH",
        approval_status="PENDING_APPROVAL",
        donor_stock_before=4200,
        donor_stock_after=3750,
        receiver_stock_before=90,
        receiver_stock_after=540,
        expiry_suitability="Suitable (239 days remaining after 1-day arrival)",
        approved_at=None,
    )
    p_expiry_transfer = TransferProposal(
        source_facility_id=facilities[2].id,
        destination_facility_id=facilities[0].id,
        medicine_id=cef.id,
        batch_id=expiry_risk_batch.id,
        proposed_quantity=350,
        transport_duration_days=1,
        estimated_arrival_date=today + timedelta(days=1),
        recommendation_reason=(
            "Batch BN-MDU-CEF-EXP expires in 16 days at TN-MDU-003 with low local consumption; "
            "transferring to high-throughput tertiary hub avoids wastage."
        ),
        priority="HIGH",
        approval_status="PENDING_APPROVAL",
        donor_stock_before=720,
        donor_stock_after=370,
        receiver_stock_before=240,
        receiver_stock_after=590,
        expiry_suitability="Short-window usable (15 days remaining after 1-day arrival)",
        approved_at=None,
    )
    db.add_all([p_completed, p_opportunity, p_expiry_transfer])
    db.flush()

    db.add(
        TransferHistory(
            proposal_id=p_completed.id,
            dispatched_quantity=200,
            received_quantity=200,
            dispatch_date=today - timedelta(days=5),
            received_date=today - timedelta(days=4),
            transfer_status="COMPLETED",
        )
    )

    # 8. Cold-Chain Readings (Scenario 5: before, during, and after excursion + baseline batches)
    excursion_temps = [
        (4.1, 18),
        (4.6, 15),
        (5.2, 12),
        (9.1, 10),   # WARNING excursion begins
        (11.8, 8),   # CRITICAL excursion peak
        (13.2, 6),   # CRITICAL excursion peak
        (10.4, 4),   # CRITICAL cooling down
        (6.4, 3),    # Recovered
        (4.7, 2),    # Stabilized
        (4.3, 1),    # Normal
    ]
    cold_readings: list[ColdChainReading] = []
    for temp, hours_ago in excursion_temps:
        cold_readings.append(
            ColdChainReading(
                facility_id=facilities[3].id,
                inventory_batch_id=excursion_batch.id,
                temperature=temp,
                recorded_at=now_utc - timedelta(hours=hours_ago),
                acceptable_min_temperature=2.0,
                acceptable_max_temperature=8.0,
                sensor_status="ONLINE",
                alert_status=classify_temperature_alert(temp, 2.0, 8.0),
            )
        )

    # Add baseline readings for other cold-chain batches
    for b in batches:
        med = next(m for m in medicines if m.id == b.medicine_id)
        if med.requires_cold_chain and b.id != excursion_batch.id:
            for hours_ago in (12, 6, 1):
                temp = round(float(rng.uniform(3.2, 6.4)), 1)
                cold_readings.append(
                    ColdChainReading(
                        facility_id=b.facility_id,
                        inventory_batch_id=b.id,
                        temperature=temp,
                        recorded_at=now_utc - timedelta(hours=hours_ago),
                        acceptable_min_temperature=2.0,
                        acceptable_max_temperature=8.0,
                        sensor_status="ONLINE",
                        alert_status="NORMAL",
                    )
                )
    db.add_all(cold_readings)

    # 9. Operational Notifications aligned with demonstration scenarios
    notifications = [
        Notification(
            facility_id=facilities[0].id,
            medicine_id=amx.id,
            notification_type="LOW_STOCK_ALERT",
            severity="HIGH",
            title="Critical Low Stock: Amoxicillin 500mg",
            message="Cauvery Metro Medical Centre has 90 available units (~2.1 days supply vs 7-day lead time).",
            is_read=False,
        ),
        Notification(
            facility_id=facilities[2].id,
            medicine_id=cef.id,
            notification_type="EXPIRY_RISK_ALERT",
            severity="HIGH",
            title="Near-Expiry Risk: Ceftriaxone 1g IV",
            message="Batch BN-MDU-CEF-EXP (720 vials) expires in 16 days at Vaigai District Specialty Clinic.",
            is_read=False,
        ),
        Notification(
            facility_id=facilities[3].id,
            medicine_id=rab.id,
            notification_type="COLD_CHAIN_EXCURSION",
            severity="CRITICAL",
            title="Cold-Chain Excursion Detected: Anti-Rabies Vaccine",
            message="Batch BN-TRY-RAB-CC1 peaked at 13.2°C (permitted 2.0°C–8.0°C) before returning to 4.3°C.",
            is_read=False,
        ),
        Notification(
            facility_id=facilities[4].id,
            medicine_id=med_by_code["MED-INS-002"].id,
            notification_type="SUPPLIER_DELAY",
            severity="MEDIUM",
            title="Incoming Shipment Delayed: Insulin Glargine",
            message="Shipment BN-SLM-INS-901 to Yercaud Foothills Medical Center is delayed by supplier.",
            is_read=False,
        ),
    ]
    db.add_all(notifications)

    # 10. Initial immutable Audit Log entries
    audit_entries = [
        AuditLog(
            user_id=users[0].id,
            facility_id=b.facility_id,
            action="SEED_BATCH",
            entity_type="InventoryBatch",
            entity_id=b.id,
            previous_value=None,
            new_value=json.dumps(
                {
                    "batch_number": b.batch_number,
                    "available_quantity": b.available_quantity,
                    "reserved_quantity": b.reserved_quantity,
                    "expiry_date": b.expiry_date.isoformat(),
                }
            ),
        )
        for b in batches[:10]
    ]
    db.add_all(audit_entries)

    db.commit()
    return True
