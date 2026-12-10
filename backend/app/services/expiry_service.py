"""FEFO batch-level expiry intelligence service."""

from collections import defaultdict
from datetime import date
import math

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.analytics_config import EXPIRY_RISK_CONFIG, FORECAST_CONFIG
from app.models import InventoryBatch, Medicine
from app.schemas.intelligence import (
    BatchExpiryAlert,
    ExpiryAlertListResponse,
    ExpiryWindow,
    ForecastItem,
)
from app.services.forecasting_service import UNUSABLE_BATCH_STATUSES, generate_forecasts_map

RESTRICTED_TRANSFER_STATUSES = {"EXPIRED", "QUARANTINE", "QUARANTINE_REVIEW", "DEPLETED", "DISPOSED"}


def _classify_expiry_window(days_until_expiry: int, batch_status: str) -> ExpiryWindow:
    if days_until_expiry < 0 or batch_status == "EXPIRED":
        return "EXPIRED"
    if days_until_expiry <= EXPIRY_RISK_CONFIG.critical_days:
        return "WITHIN_7_DAYS"
    if days_until_expiry <= EXPIRY_RISK_CONFIG.high_days:
        return "WITHIN_30_DAYS"
    if days_until_expiry <= EXPIRY_RISK_CONFIG.medium_days:
        return "WITHIN_60_DAYS"
    return "BEYOND_60_DAYS"


def evaluate_batch_expiry_alerts(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    max_days_to_expiry: int | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    today: date | None = None,
    precomputed_forecasts: tuple[
        dict[tuple[int, int], ForecastItem], dict[int, object], dict[int, Medicine]
    ]
    | None = None,
) -> list[BatchExpiryAlert]:
    """Simulate FEFO consumption across batches and compute potential wastage."""
    ref_today = today or date.today()
    if precomputed_forecasts is not None:
        forecasts_map, _, _ = precomputed_forecasts
    else:
        forecasts_map, _, _ = generate_forecasts_map(
            db=db,
            facility_id=facility_id,
            medicine_id=medicine_id,
            lookback_days=lookback_days,
            today=ref_today,
        )

    stmt = (
        select(InventoryBatch)
        .options(joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine))
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.id.asc())
    )
    if facility_id is not None:
        stmt = stmt.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(InventoryBatch.medicine_id == medicine_id)

    batches = db.scalars(stmt).all()
    grouped: dict[tuple[int, int], list[InventoryBatch]] = defaultdict(list)
    for b in batches:
        grouped[(b.facility_id, b.medicine_id)].append(b)

    alerts: list[BatchExpiryAlert] = []
    for key, pair_batches in grouped.items():
        # FEFO order: earliest expiry first
        pair_batches.sort(key=lambda x: (x.expiry_date, x.id))
        fc = forecasts_map.get(key)
        daily_demand = fc.forecast_daily_demand if fc else 0.0

        # Track cumulative days already spoken for by earlier-expiring FEFO batches
        days_consumed_by_prior_batches = 0.0

        for rank, batch in enumerate(pair_batches, start=1):
            days_until_expiry = (batch.expiry_date - ref_today).days
            restriction_reason: str | None = None

            if batch.expiry_date < ref_today or batch.batch_status == "EXPIRED":
                restriction_reason = "Batch is already expired."
            elif batch.batch_status in RESTRICTED_TRANSFER_STATUSES:
                restriction_reason = f"Batch restricted under status '{batch.batch_status}'."
            elif batch.available_quantity <= 0:
                restriction_reason = "No unreserved available quantity remaining."
            elif days_until_expiry <= EXPIRY_RISK_CONFIG.min_transfer_remaining_days:
                restriction_reason = (
                    f"Too close to expiry ({days_until_expiry}d remaining) for inter-facility transfer."
                )

            is_usable = (
                batch.expiry_date >= ref_today
                and batch.batch_status not in UNUSABLE_BATCH_STATUSES
                and batch.available_quantity > 0
            )

            if not is_usable or daily_demand <= 0 or days_until_expiry <= 0:
                expected_consumed = 0
            else:
                remaining_window_days = max(
                    0.0, float(days_until_expiry) - days_consumed_by_prior_batches
                )
                max_consumable = int(math.floor(daily_demand * remaining_window_days))
                expected_consumed = min(batch.available_quantity, max_consumable)
                if batch.available_quantity > 0:
                    days_consumed_by_prior_batches += expected_consumed / daily_demand

            excess_qty = max(0, batch.available_quantity - expected_consumed)
            window = _classify_expiry_window(days_until_expiry, batch.batch_status)

            if window == "EXPIRED":
                potential_wastage = batch.available_quantity
                risk_level = "EXPIRED"
            elif window == "WITHIN_7_DAYS":
                potential_wastage = excess_qty
                risk_level = "CRITICAL"
            elif window == "WITHIN_30_DAYS":
                potential_wastage = excess_qty
                risk_level = "CRITICAL" if excess_qty > 0 else "HIGH"
            elif window == "WITHIN_60_DAYS":
                potential_wastage = excess_qty
                risk_level = "HIGH" if excess_qty > 0 else "MEDIUM"
            else:
                potential_wastage = 0
                risk_level = "LOW"

            if max_days_to_expiry is not None and days_until_expiry > max_days_to_expiry:
                continue

            is_transfer_eligible = (
                restriction_reason is None
                and days_until_expiry > EXPIRY_RISK_CONFIG.min_transfer_remaining_days
                and batch.available_quantity > 0
            )

            alerts.append(
                BatchExpiryAlert(
                    batch_id=batch.id,
                    batch_number=batch.batch_number,
                    facility_id=batch.facility_id,
                    facility_code=batch.facility.facility_code,
                    facility_name=batch.facility.facility_name,
                    medicine_id=batch.medicine_id,
                    medicine_code=batch.medicine.medicine_code,
                    medicine_name=batch.medicine.medicine_name,
                    unit_of_measure=batch.medicine.unit_of_measure,
                    batch_status=batch.batch_status,
                    available_quantity=batch.available_quantity,
                    reserved_quantity=batch.reserved_quantity,
                    expiry_date=batch.expiry_date,
                    days_until_expiry=days_until_expiry,
                    expiry_window=window,
                    fefo_rank=rank,
                    facility_daily_demand=daily_demand,
                    expected_consumption_before_expiry=expected_consumed,
                    estimated_excess_quantity=excess_qty,
                    potential_wastage_quantity=potential_wastage,
                    expiry_risk_level=risk_level,
                    is_transfer_eligible=is_transfer_eligible,
                    restriction_reason=restriction_reason,
                )
            )

    risk_order = {"EXPIRED": 0, "CRITICAL": 1, "HIGH": 2, "MEDIUM": 3, "LOW": 4}
    alerts.sort(key=lambda a: (risk_order[a.expiry_risk_level], a.days_until_expiry, a.batch_id))
    return alerts


def list_expiry_alerts(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    max_days_to_expiry: int | None = 30,
    limit: int = 50,
    offset: int = 0,
    today: date | None = None,
) -> ExpiryAlertListResponse:
    """Return paginated FEFO batch expiry risk alerts and 7/30/60-day bucket counts."""
    ref_today = today or date.today()
    # Evaluate all batches once so bucket counts (expired, <=7d, <=30d, <=60d) are always accurate
    all_alerts = evaluate_batch_expiry_alerts(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        max_days_to_expiry=None,
        today=ref_today,
    )

    expired_count = sum(1 for a in all_alerts if a.expiry_window == "EXPIRED")
    within_7_count = sum(
        1
        for a in all_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.critical_days
    )
    within_30_count = sum(
        1
        for a in all_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.high_days
    )
    within_60_count = sum(
        1
        for a in all_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.medium_days
    )

    filtered = [
        a
        for a in all_alerts
        if max_days_to_expiry is None
        or a.days_until_expiry <= max_days_to_expiry
        or a.expiry_window == "EXPIRED"
    ]
    total_qty_at_risk = sum(item.available_quantity for item in filtered)
    total_wastage = sum(item.potential_wastage_quantity for item in filtered)

    return ExpiryAlertListResponse(
        analysis_date=ref_today,
        window_days=max_days_to_expiry if max_days_to_expiry is not None else 365,
        expired_count=expired_count,
        within_7_days_count=within_7_count,
        within_30_days_count=within_30_count,
        within_60_days_count=within_60_count,
        total_quantity_at_risk=total_qty_at_risk,
        total_potential_wastage_units=total_wastage,
        items=filtered[offset : offset + limit],
        total=len(filtered),
        limit=limit,
        offset=offset,
    )
