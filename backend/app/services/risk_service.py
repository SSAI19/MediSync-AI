"""Stockout risk intelligence service evaluating inventory, lead times, and incoming timing."""

from collections import defaultdict
from datetime import date, timedelta
import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.analytics_config import FORECAST_CONFIG, STOCKOUT_RISK_CONFIG
from app.models import IncomingShipment, InventoryBatch, Medicine, TransferProposal
from app.schemas.intelligence import (
    DataStatus,
    ForecastItem,
    MedicineRiskListResponse,
    MedicineRiskSummary,
    RiskLevel,
    StockoutRiskItem,
    StockoutRiskListResponse,
)
from app.services.forecasting_service import generate_forecasts_map

ACTIVE_INCOMING_SHIPMENT_STATUSES = {"SCHEDULED", "IN_TRANSIT", "DELAYED"}
ACTIVE_INCOMING_TRANSFER_STATUSES = {"APPROVED", "IN_TRANSIT"}
RISK_PRIORITY = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def evaluate_pair_stockout_risk(
    usable_quantity: int,
    reserved_quantity: int,
    forecast_daily_demand: float,
    average_daily_consumption: float,
    safety_stock_level: int,
    lead_time_days: int,
    incoming_quantity: int,
    earliest_incoming_arrival: date | None,
    today: date,
    data_status: DataStatus = "SUFFICIENT",
    only_expired_stock: bool = False,
    has_delayed_shipment: bool = False,
    has_unusable_shipment_dates: bool = False,
) -> tuple[float | None, date | None, bool | None, int, RiskLevel, str]:
    """Deterministically evaluate stockout risk and build a clear numeric explanation."""
    expired_note = (
        " Only expired or unusable stock remains on hand."
        if only_expired_stock and usable_quantity == 0
        else ""
    )
    delay_note = (
        " Includes delayed incoming shipment."
        if has_delayed_shipment
        else ""
    )
    missing_date_note = (
        " Past-due or undated shipment excluded from reliable arrival calculations."
        if has_unusable_shipment_dates
        else ""
    )

    if data_status == "INSUFFICIENT_DATA":
        risk_insuff: RiskLevel = "MEDIUM" if usable_quantity == 0 else "LOW"
        return (
            None,
            None,
            None,
            0,
            risk_insuff,
            (
                f"Usable stock={usable_quantity} (reserved={reserved_quantity}), but consumption "
                f"history is insufficient for reliable stockout projection.{expired_note}"
                f"{delay_note}{missing_date_note}"
            ),
        )

    if forecast_daily_demand <= 0 or not math.isfinite(forecast_daily_demand):
        if usable_quantity == 0:
            return (
                None,
                None,
                None,
                0,
                "MEDIUM",
                (
                    f"Zero usable stock (reserved={reserved_quantity}), with 0.00 forecast daily demand."
                    f"{expired_note}{delay_note}{missing_date_note}"
                ),
            )
        return (
            None,
            None,
            None,
            0,
            "LOW",
            (
                f"Usable stock={usable_quantity} units (reserved={reserved_quantity}) with 0.00 forecast "
                f"daily demand.{delay_note}{missing_date_note}"
            ),
        )

    days_of_stock = round(usable_quantity / forecast_daily_demand, 1)
    expected_stockout_date = today + timedelta(days=int(math.floor(days_of_stock)))

    arrives_before_stockout: bool | None = None
    if earliest_incoming_arrival is not None and incoming_quantity > 0:
        arrives_before_stockout = earliest_incoming_arrival <= expected_stockout_date

    # Projected shortage over gap before late arrival and over evaluation horizon
    horizon_days = STOCKOUT_RISK_CONFIG.shortage_evaluation_horizon_days
    horizon_end = today + timedelta(days=horizon_days)
    incoming_within_horizon = (
        incoming_quantity
        if earliest_incoming_arrival is not None and earliest_incoming_arrival <= horizon_end
        else 0
    )
    horizon_shortage = max(
        0,
        math.ceil(forecast_daily_demand * horizon_days - (usable_quantity + incoming_within_horizon)),
    )
    gap_shortage = 0
    if arrives_before_stockout is False and earliest_incoming_arrival is not None:
        gap_days = max(0, (earliest_incoming_arrival - expected_stockout_date).days)
        gap_shortage = max(0, math.ceil(gap_days * forecast_daily_demand))
    projected_shortage = max(gap_shortage, horizon_shortage)

    if usable_quantity == 0:
        risk: RiskLevel = "CRITICAL"
        timing_note = (
            f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()}, "
            "but facility is already out of usable stock."
            if earliest_incoming_arrival is not None and incoming_quantity > 0
            else "No active incoming replenishment."
        )
    elif arrives_before_stockout is True:
        post_arrival_stock = usable_quantity + incoming_quantity
        target_buffer = safety_stock_level + (forecast_daily_demand * lead_time_days)
        if days_of_stock <= STOCKOUT_RISK_CONFIG.razor_thin_buffer_days:
            risk = "HIGH"
            timing_note = (
                f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()} "
                f"before stockout ({expected_stockout_date.isoformat()}), but buffer is razor-thin ({days_of_stock:.1f}d)."
            )
        elif post_arrival_stock < target_buffer:
            risk = "MEDIUM"
            timing_note = (
                f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()} "
                f"before stockout, though post-arrival stock ({post_arrival_stock}) remains below "
                f"lead-time+safety buffer ({target_buffer:.0f})."
            )
        else:
            if has_delayed_shipment and usable_quantity < safety_stock_level:
                risk = "MEDIUM"
                timing_note = (
                    f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()} "
                    f"before projected stockout ({expected_stockout_date.isoformat()}), but shipment is delayed "
                    f"and usable stock ({usable_quantity}) is below safety stock ({safety_stock_level})."
                )
            else:
                risk = "LOW"
                timing_note = (
                    f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()} "
                    f"before projected stockout ({expected_stockout_date.isoformat()})."
                )
    else:
        critical_threshold = max(
            STOCKOUT_RISK_CONFIG.critical_min_days,
            lead_time_days * STOCKOUT_RISK_CONFIG.critical_lead_time_fraction,
        )
        if days_of_stock <= critical_threshold:
            risk = "CRITICAL"
        elif days_of_stock <= lead_time_days or usable_quantity < safety_stock_level:
            risk = "HIGH"
        elif (
            days_of_stock <= lead_time_days + STOCKOUT_RISK_CONFIG.medium_buffer_extra_days
            or usable_quantity <= int(safety_stock_level * STOCKOUT_RISK_CONFIG.medium_safety_stock_multiplier)
        ):
            risk = "MEDIUM"
        else:
            risk = "LOW"

        if earliest_incoming_arrival is not None and incoming_quantity > 0:
            timing_note = (
                f"Incoming {incoming_quantity} units arrive {earliest_incoming_arrival.isoformat()} "
                f"AFTER projected stockout ({expected_stockout_date.isoformat()})."
            )
        else:
            timing_note = "No incoming shipment or approved transfer scheduled."

    explanation = (
        f"Usable={usable_quantity} (reserved={reserved_quantity}), forecast={forecast_daily_demand:.2f}/day "
        f"(hist avg={average_daily_consumption:.2f}/day) -> {days_of_stock:.1f}d supply "
        f"(stockout {expected_stockout_date.isoformat()}, {horizon_days}d shortage={projected_shortage}). "
        f"Lead time={lead_time_days}d, safety stock={safety_stock_level}. {timing_note}"
        f"{expired_note}{delay_note}{missing_date_note}"
    )
    return (
        days_of_stock,
        expected_stockout_date,
        arrives_before_stockout,
        projected_shortage,
        risk,
        explanation,
    )


def compute_stockout_risks(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    today: date | None = None,
    precomputed_forecasts: tuple[
        dict[tuple[int, int], ForecastItem], dict[int, object], dict[int, Medicine]
    ]
    | None = None,
) -> list[StockoutRiskItem]:
    """Compute stockout risks across all relevant (facility, medicine) pairs."""
    ref_today = today or date.today()
    if precomputed_forecasts is not None:
        forecasts_map, _, medicines = precomputed_forecasts
    else:
        forecasts_map, _, medicines = generate_forecasts_map(
            db=db,
            facility_id=facility_id,
            medicine_id=medicine_id,
            lookback_days=lookback_days,
            today=ref_today,
        )

    if not forecasts_map:
        return []

    # Check whether pairs with zero usable stock actually hold expired/unusable batches
    expired_only_pairs: set[tuple[int, int]] = set()
    batch_stmt = select(
        InventoryBatch.facility_id,
        InventoryBatch.medicine_id,
        InventoryBatch.expiry_date,
        InventoryBatch.batch_status,
        InventoryBatch.available_quantity,
    )
    if facility_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.medicine_id == medicine_id)
    for fid_b, mid_b, exp_b, status_b, avail_b in db.execute(batch_stmt).all():
        if (exp_b < ref_today or status_b == "EXPIRED") and avail_b > 0:
            expired_only_pairs.add((fid_b, mid_b))

    incoming_qty_map: dict[tuple[int, int], int] = defaultdict(int)
    earliest_arrival_map: dict[tuple[int, int], date] = {}
    delayed_pairs: set[tuple[int, int]] = set()
    invalid_date_pairs: set[tuple[int, int]] = set()

    ship_stmt = select(IncomingShipment).where(
        IncomingShipment.shipment_status.in_(ACTIVE_INCOMING_SHIPMENT_STATUSES)
    )
    if facility_id is not None:
        ship_stmt = ship_stmt.where(IncomingShipment.facility_id == facility_id)
    if medicine_id is not None:
        ship_stmt = ship_stmt.where(IncomingShipment.medicine_id == medicine_id)
    for shp in db.scalars(ship_stmt).all():
        key = (shp.facility_id, shp.medicine_id)
        if shp.shipment_status == "DELAYED":
            delayed_pairs.add(key)
        if shp.expected_arrival_date is None or shp.expected_arrival_date < ref_today:
            invalid_date_pairs.add(key)
            continue
        incoming_qty_map[key] += shp.expected_quantity
        prev = earliest_arrival_map.get(key)
        if prev is None or shp.expected_arrival_date < prev:
            earliest_arrival_map[key] = shp.expected_arrival_date

    xfer_stmt = select(TransferProposal).where(
        TransferProposal.approval_status.in_(ACTIVE_INCOMING_TRANSFER_STATUSES)
    )
    if facility_id is not None:
        xfer_stmt = xfer_stmt.where(TransferProposal.destination_facility_id == facility_id)
    if medicine_id is not None:
        xfer_stmt = xfer_stmt.where(TransferProposal.medicine_id == medicine_id)
    for xfer in db.scalars(xfer_stmt).all():
        key = (xfer.destination_facility_id, xfer.medicine_id)
        if xfer.estimated_arrival_date is None or xfer.estimated_arrival_date < ref_today:
            invalid_date_pairs.add(key)
            continue
        incoming_qty_map[key] += xfer.proposed_quantity
        prev = earliest_arrival_map.get(key)
        if prev is None or xfer.estimated_arrival_date < prev:
            earliest_arrival_map[key] = xfer.estimated_arrival_date

    items: list[StockoutRiskItem] = []
    for key, fc in forecasts_map.items():
        med = medicines[fc.medicine_id]
        inc_qty = incoming_qty_map.get(key, 0)
        earliest_arr = earliest_arrival_map.get(key)
        only_expired = fc.usable_stock == 0 and key in expired_only_pairs

        (
            days_of_stock,
            stockout_date,
            arrives_before,
            projected_shortage,
            risk_level,
            explanation,
        ) = evaluate_pair_stockout_risk(
            usable_quantity=fc.usable_stock,
            reserved_quantity=fc.reserved_stock,
            forecast_daily_demand=fc.forecast_daily_demand,
            average_daily_consumption=fc.average_daily_consumption,
            safety_stock_level=med.safety_stock_level,
            lead_time_days=med.standard_supplier_lead_time,
            incoming_quantity=inc_qty,
            earliest_incoming_arrival=earliest_arr,
            today=ref_today,
            data_status=fc.data_status,
            only_expired_stock=only_expired,
            has_delayed_shipment=key in delayed_pairs,
            has_unusable_shipment_dates=key in invalid_date_pairs,
        )

        items.append(
            StockoutRiskItem(
                facility_id=fc.facility_id,
                facility_code=fc.facility_code,
                facility_name=fc.facility_name,
                medicine_id=fc.medicine_id,
                medicine_code=fc.medicine_code,
                medicine_name=fc.medicine_name,
                unit_of_measure=fc.unit_of_measure,
                current_usable_quantity=fc.usable_stock,
                reserved_quantity=fc.reserved_stock,
                only_expired_stock=only_expired,
                safety_stock_level=med.safety_stock_level,
                standard_supplier_lead_time=med.standard_supplier_lead_time,
                average_daily_consumption=fc.average_daily_consumption,
                forecast_daily_demand=fc.forecast_daily_demand,
                days_of_stock=days_of_stock,
                expected_stockout_date=stockout_date,
                projected_shortage_quantity=projected_shortage,
                incoming_quantity=inc_qty,
                earliest_incoming_arrival=earliest_arr,
                incoming_arrives_before_stockout=arrives_before,
                has_delayed_shipment=key in delayed_pairs,
                data_status=fc.data_status,
                risk_level=risk_level,
                explanation=explanation,
            )
        )

    items.sort(
        key=lambda r: (
            RISK_PRIORITY[r.risk_level],
            r.days_of_stock if r.days_of_stock is not None else float("inf"),
            r.facility_id,
            r.medicine_id,
        )
    )
    return items


def list_facility_stockout_risks(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    risk_level: RiskLevel | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    limit: int = 50,
    offset: int = 0,
    today: date | None = None,
) -> StockoutRiskListResponse:
    """Return paginated facility-medicine stockout risk assessments."""
    ref_today = today or date.today()
    items = compute_stockout_risks(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        today=ref_today,
    )
    crit = sum(1 for i in items if i.risk_level == "CRITICAL")
    high = sum(1 for i in items if i.risk_level == "HIGH")
    med_c = sum(1 for i in items if i.risk_level == "MEDIUM")
    low = sum(1 for i in items if i.risk_level == "LOW")

    filtered = [i for i in items if risk_level is None or i.risk_level == risk_level]
    return StockoutRiskListResponse(
        analysis_date=ref_today,
        items=filtered[offset : offset + limit],
        total=len(filtered),
        critical_count=crit,
        high_count=high,
        medium_count=med_c,
        low_count=low,
        limit=limit,
        offset=offset,
    )


def list_medicine_stockout_risks(
    db: Session,
    medicine_id: int | None = None,
    risk_level: RiskLevel | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    limit: int = 50,
    offset: int = 0,
) -> MedicineRiskListResponse:
    """Group stockout risks by medicine across the facility network."""
    items = compute_stockout_risks(
        db=db,
        facility_id=None,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
    )
    med_stmt = select(Medicine).order_by(Medicine.id)
    if medicine_id is not None:
        med_stmt = med_stmt.where(Medicine.id == medicine_id)
    meds = {m.id: m for m in db.scalars(med_stmt).all()}

    by_med: dict[int, list[StockoutRiskItem]] = defaultdict(list)
    for item in items:
        by_med[item.medicine_id].append(item)

    summaries: list[MedicineRiskSummary] = []
    for mid, fac_risks in by_med.items():
        med = meds[mid]
        highest = min(fac_risks, key=lambda r: RISK_PRIORITY[r.risk_level]).risk_level
        if risk_level is not None and highest != risk_level:
            continue
        summaries.append(
            MedicineRiskSummary(
                medicine_id=mid,
                medicine_code=med.medicine_code,
                medicine_name=med.medicine_name,
                category=med.category,
                highest_risk_level=highest,
                facilities_at_critical_or_high_risk=sum(
                    1 for r in fac_risks if r.risk_level in ("CRITICAL", "HIGH")
                ),
                total_usable_network_stock=sum(r.current_usable_quantity for r in fac_risks),
                total_incoming_stock=sum(r.incoming_quantity for r in fac_risks),
                facility_risks=fac_risks,
            )
        )

    summaries.sort(key=lambda s: (RISK_PRIORITY[s.highest_risk_level], s.medicine_code))
    return MedicineRiskListResponse(
        items=summaries[offset : offset + limit],
        total=len(summaries),
        limit=limit,
        offset=offset,
    )
