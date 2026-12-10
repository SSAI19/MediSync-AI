"""Deterministic baseline demand forecasting service."""

from collections import defaultdict
from datetime import date, timedelta
import math

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.analytics_config import FORECAST_CONFIG
from app.models import ConsumptionRecord, Facility, InventoryBatch, Medicine
from app.schemas.intelligence import (
    ConfidenceLevel,
    ForecastItem,
    ForecastListResponse,
    TrendDirection,
)

UNUSABLE_BATCH_STATUSES = {"EXPIRED", "QUARANTINE", "QUARANTINE_REVIEW", "DEPLETED", "DISPOSED"}


def is_batch_usable(batch: InventoryBatch, today: date) -> bool:
    """Return True if batch has non-expired, unrestricted available stock."""
    if batch.available_quantity <= 0:
        return False
    if batch.expiry_date < today:
        return False
    if batch.batch_status in UNUSABLE_BATCH_STATUSES:
        return False
    return True


def _safe_round(value: float, digits: int = 2) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(float(value), digits)


def _classify_trend(series: np.ndarray) -> TrendDirection:
    if len(series) < 4:
        return "STABLE"
    split_idx = max(1, len(series) - min(7, len(series) // 2))
    prior = series[:split_idx]
    recent = series[split_idx:]
    prior_mean = float(prior.mean()) if len(prior) > 0 else 0.0
    recent_mean = float(recent.mean()) if len(recent) > 0 else 0.0
    if prior_mean <= 0:
        return "INCREASING" if recent_mean > 0 else "STABLE"
    delta_ratio = (recent_mean - prior_mean) / prior_mean
    if delta_ratio >= FORECAST_CONFIG.trend_delta_ratio:
        return "INCREASING"
    if delta_ratio <= -FORECAST_CONFIG.trend_delta_ratio:
        return "DECREASING"
    return "STABLE"


def compute_series_forecast(
    daily_series: list[int],
    recorded_days: int,
    usable_stock: int,
    today: date,
    lookback_days: int | None = None,
    horizon_days: int = 30,
    day_ages: list[int] | None = None,
) -> dict:
    """Compute transparent SMA & recency-weighted WMA forecast from recorded daily observations.

    `daily_series` is ordered oldest -> newest across actually recorded dates (so missing
    calendar dates are NOT fabricated as zero consumption). `day_ages`, when provided, holds
    the calendar age (0 = most recent day in window) for each observation so recency weights
    (last 7d / prior 7d / older) align with calendar recency even when dates are missing.
    """
    effective_lookback = lookback_days if lookback_days is not None else len(daily_series)
    sanitized = [max(0, int(v)) for v in daily_series]
    historical_total = int(sum(sanitized))
    missing_days = max(0, effective_lookback - recorded_days)
    zero_days = sum(1 for v in sanitized if v == 0)

    if recorded_days < FORECAST_CONFIG.min_reliable_recorded_days:
        hist_avg = _safe_round(historical_total / max(1, len(sanitized)), 2) if sanitized else 0.0
        reason = (
            "No historical consumption recorded in lookback window; forecast not projected."
            if recorded_days == 0
            else (
                f"Insufficient consumption history ({recorded_days} recorded day(s), minimum "
                f"{FORECAST_CONFIG.min_reliable_recorded_days} required); forecast not projected."
            )
        )
        return {
            "recorded_days": recorded_days,
            "missing_days": missing_days,
            "zero_consumption_days": zero_days,
            "historical_total_consumed": historical_total,
            "average_daily_consumption": hist_avg,
            "weighted_moving_average_daily": 0.0,
            "forecast_daily_demand": 0.0,
            "projected_demand": None,
            "forecast_7d": 0.0,
            "forecast_14d": 0.0,
            "forecast_30d": 0.0,
            "days_of_stock_remaining": None,
            "estimated_stockout_date": None,
            "spike_days_detected": 0,
            "confidence_level": "LOW",
            "reliability_score": 0.15 if recorded_days == 0 else 0.25,
            "data_status": "INSUFFICIENT_DATA",
            "trend_direction": "STABLE",
            "explanation": reason,
        }

    if not sanitized or historical_total == 0:
        return {
            "recorded_days": recorded_days,
            "missing_days": missing_days,
            "zero_consumption_days": zero_days,
            "historical_total_consumed": 0,
            "average_daily_consumption": 0.0,
            "weighted_moving_average_daily": 0.0,
            "forecast_daily_demand": 0.0,
            "projected_demand": 0.0,
            "forecast_7d": 0.0,
            "forecast_14d": 0.0,
            "forecast_30d": 0.0,
            "days_of_stock_remaining": None,
            "estimated_stockout_date": None,
            "spike_days_detected": 0,
            "confidence_level": "MEDIUM" if recorded_days >= 7 else "LOW",
            "reliability_score": 0.60 if recorded_days >= 14 else 0.45,
            "data_status": "SUFFICIENT",
            "trend_direction": "STABLE",
            "explanation": (
                f"Zero consumption across {recorded_days} recorded day(s) in {effective_lookback}-day window; "
                "projected demand is 0.0 and stockout date is not projected."
            ),
        }

    arr = np.array(sanitized, dtype=np.float64)
    sma_daily = float(historical_total / max(1, len(sanitized)))

    # Detect sudden demand spikes (> mean + 2 * std) and dampen for baseline WMA
    mean_val = float(arr.mean())
    std_val = float(arr.std())
    spike_threshold = (
        mean_val + FORECAST_CONFIG.spike_std_multiplier * std_val if std_val > 0 else float("inf")
    )
    spike_count = int(np.sum(arr > spike_threshold)) if std_val > 0 else 0
    dampened = np.where(arr > spike_threshold, spike_threshold, arr) if spike_count > 0 else arr

    # Recency-weighted moving average: last 7d (0.50), prior 7d (0.30), older days (0.20)
    if day_ages is not None and len(day_ages) == len(dampened):
        ages_arr = np.array(day_ages, dtype=np.int64)
        recent_7 = dampened[ages_arr < 7]
        mid_7 = dampened[(ages_arr >= 7) & (ages_arr < 14)]
        older = dampened[ages_arr >= 14]
    else:
        recent_7 = dampened[-7:]
        mid_7 = dampened[-14:-7] if len(dampened) > 7 else np.array([], dtype=np.float64)
        older = dampened[:-14] if len(dampened) > 14 else np.array([], dtype=np.float64)

    weighted_parts: list[tuple[float, float]] = []
    if len(recent_7) > 0:
        weighted_parts.append((float(recent_7.mean()), FORECAST_CONFIG.wma_recent_7d_weight))
    if len(mid_7) > 0:
        weighted_parts.append((float(mid_7.mean()), FORECAST_CONFIG.wma_prior_7d_weight))
    if len(older) > 0:
        weighted_parts.append((float(older.mean()), FORECAST_CONFIG.wma_older_weight))

    total_weight = sum(w for _, w in weighted_parts)
    wma_daily = (
        sum(val * w for val, w in weighted_parts) / total_weight if total_weight > 0 else sma_daily
    )

    forecast_daily = _safe_round(wma_daily, 2)
    sma_rounded = _safe_round(sma_daily, 2)
    trend_direction = _classify_trend(dampened)

    if forecast_daily > 0:
        days_remaining = _safe_round(usable_stock / forecast_daily, 1)
        stockout_date = today + timedelta(days=int(math.floor(days_remaining)))
    else:
        days_remaining = None
        stockout_date = None

    # Reliability score based on coverage, stability (CV), and spike count
    coverage_ratio = min(1.0, recorded_days / max(1, effective_lookback))
    cv = (std_val / mean_val) if mean_val > 0 else 1.0
    stability_score = max(0.0, 1.0 - min(1.0, cv))
    spike_penalty = min(0.25, spike_count * 0.05)
    reliability = _safe_round(
        max(0.1, min(0.98, 0.5 * coverage_ratio + 0.5 * stability_score - spike_penalty)),
        2,
    )

    if recorded_days >= 21 and reliability >= 0.65:
        confidence: ConfidenceLevel = "HIGH"
    elif recorded_days >= 7 and reliability >= 0.40:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    forecast_7d = _safe_round(forecast_daily * 7, 1)
    forecast_14d = _safe_round(forecast_daily * 14, 1)
    forecast_30d = _safe_round(forecast_daily * 30, 1)
    projected_for_horizon = _safe_round(forecast_daily * horizon_days, 1)

    gap_note = (
        f", {missing_days} missing calendar date(s) excluded from zero-padding"
        if missing_days > 0
        else ""
    )
    zero_note = f", {zero_days} recorded zero-use day(s)" if zero_days > 0 else ""
    explanation = (
        f"Baseline WMA={forecast_daily:.2f}/day (vs SMA={sma_rounded:.2f}/day across "
        f"{recorded_days} recorded day(s){gap_note}{zero_note}; trend={trend_direction}; "
        f"{spike_count} spike day(s) dampened). Usable stock={usable_stock} units -> "
        f"{days_remaining:.1f} days remaining (est. stockout {stockout_date.isoformat()})."
        if days_remaining is not None and stockout_date is not None
        else f"Baseline WMA={forecast_daily:.2f}/day across {recorded_days} recorded day(s){gap_note}{zero_note}."
    )

    return {
        "recorded_days": recorded_days,
        "missing_days": missing_days,
        "zero_consumption_days": zero_days,
        "historical_total_consumed": historical_total,
        "average_daily_consumption": sma_rounded,
        "weighted_moving_average_daily": forecast_daily,
        "forecast_daily_demand": forecast_daily,
        "projected_demand": projected_for_horizon,
        "forecast_7d": forecast_7d,
        "forecast_14d": forecast_14d,
        "forecast_30d": forecast_30d,
        "days_of_stock_remaining": days_remaining,
        "estimated_stockout_date": stockout_date,
        "spike_days_detected": spike_count,
        "confidence_level": confidence,
        "reliability_score": reliability,
        "data_status": "SUFFICIENT",
        "trend_direction": trend_direction,
        "explanation": explanation,
    }


def generate_forecasts_map(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    horizon_days: int = 30,
    today: date | None = None,
) -> tuple[dict[tuple[int, int], ForecastItem], dict[int, Facility], dict[int, Medicine]]:
    """Compute forecasts for all relevant (facility, medicine) pairs in bulk (no N+1 queries)."""
    ref_today = today or date.today()
    start_date = ref_today - timedelta(days=lookback_days)

    fac_stmt = select(Facility).where(Facility.is_active.is_(True)).order_by(Facility.id)
    if facility_id is not None:
        fac_stmt = fac_stmt.where(Facility.id == facility_id)
    facilities = {f.id: f for f in db.scalars(fac_stmt).all()}

    med_stmt = select(Medicine).order_by(Medicine.id)
    if medicine_id is not None:
        med_stmt = med_stmt.where(Medicine.id == medicine_id)
    medicines = {m.id: m for m in db.scalars(med_stmt).all()}

    if not facilities or not medicines:
        return {}, facilities, medicines

    batch_stmt = select(InventoryBatch)
    if facility_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.medicine_id == medicine_id)
    batches = db.scalars(batch_stmt).all()

    usable_map: dict[tuple[int, int], int] = defaultdict(int)
    reserved_map: dict[tuple[int, int], int] = defaultdict(int)
    for b in batches:
        key = (b.facility_id, b.medicine_id)
        if is_batch_usable(b, ref_today):
            usable_map[key] += b.available_quantity
        if b.expiry_date >= ref_today and b.batch_status not in {"EXPIRED", "DEPLETED", "DISPOSED"}:
            reserved_map[key] += b.reserved_quantity

    cons_stmt = select(ConsumptionRecord).where(
        ConsumptionRecord.consumption_date >= start_date,
        ConsumptionRecord.consumption_date <= ref_today,
    )
    if facility_id is not None:
        cons_stmt = cons_stmt.where(ConsumptionRecord.facility_id == facility_id)
    if medicine_id is not None:
        cons_stmt = cons_stmt.where(ConsumptionRecord.medicine_id == medicine_id)
    records = db.scalars(cons_stmt).all()

    by_pair_date: dict[tuple[int, int], dict[date, int]] = defaultdict(dict)
    for r in records:
        if r.quantity_consumed is not None and r.quantity_consumed >= 0:
            by_pair_date[(r.facility_id, r.medicine_id)][r.consumption_date] = r.quantity_consumed

    has_today_records = any(r.consumption_date == ref_today for r in records)
    history_end = ref_today if has_today_records else ref_today - timedelta(days=1)
    history_start = history_end - timedelta(days=lookback_days - 1)
    forecast_start = ref_today
    forecast_end = ref_today + timedelta(days=horizon_days - 1)

    forecasts: dict[tuple[int, int], ForecastItem] = {}

    for fid, fac in facilities.items():
        for mid, med in medicines.items():
            key = (fid, mid)
            raw_counts = by_pair_date.get(key, {})
            pair_end = ref_today if ref_today in raw_counts else ref_today - timedelta(days=1)
            pair_start = pair_end - timedelta(days=lookback_days - 1)
            date_counts = {
                d: q for d, q in raw_counts.items() if pair_start <= d <= pair_end
            }
            sorted_dates = sorted(date_counts.keys())
            recorded_days = len(sorted_dates)
            daily_series = [date_counts[d] for d in sorted_dates]
            day_ages = [(pair_end - d).days for d in sorted_dates]

            usable = usable_map.get(key, 0)
            reserved = reserved_map.get(key, 0)

            calc = compute_series_forecast(
                daily_series=daily_series,
                recorded_days=recorded_days,
                usable_stock=usable,
                today=ref_today,
                lookback_days=lookback_days,
                horizon_days=horizon_days,
                day_ages=day_ages,
            )

            forecasts[key] = ForecastItem(
                facility_id=fid,
                facility_code=fac.facility_code,
                facility_name=fac.facility_name,
                medicine_id=mid,
                medicine_code=med.medicine_code,
                medicine_name=med.medicine_name,
                unit_of_measure=med.unit_of_measure,
                usable_stock=usable,
                reserved_stock=reserved,
                lookback_days=lookback_days,
                recorded_days=calc["recorded_days"],
                missing_days=calc["missing_days"],
                zero_consumption_days=calc["zero_consumption_days"],
                historical_total_consumed=calc["historical_total_consumed"],
                average_daily_consumption=calc["average_daily_consumption"],
                weighted_moving_average_daily=calc["weighted_moving_average_daily"],
                forecast_daily_demand=calc["forecast_daily_demand"],
                horizon_days=horizon_days,
                projected_demand=calc["projected_demand"],
                forecast_7d=calc["forecast_7d"],
                forecast_14d=calc["forecast_14d"],
                forecast_30d=calc["forecast_30d"],
                days_of_stock_remaining=calc["days_of_stock_remaining"],
                estimated_stockout_date=calc["estimated_stockout_date"],
                spike_days_detected=calc["spike_days_detected"],
                confidence_level=calc["confidence_level"],
                reliability_score=calc["reliability_score"],
                data_status=calc["data_status"],
                trend_direction=calc["trend_direction"],
                is_prediction=True,
                history_start_date=history_start,
                history_end_date=history_end,
                forecast_start_date=forecast_start,
                forecast_end_date=forecast_end,
                forecast_method="Weighted Moving Average (50/30/20 recency buckets) vs 30d SMA baseline",
                explanation=calc["explanation"],
            )

    return forecasts, facilities, medicines


def list_forecasts(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    horizon_days: int = 30,
    limit: int = 50,
    offset: int = 0,
    today: date | None = None,
) -> ForecastListResponse:
    """Return paginated forecast summaries sorted by earliest projected stockout."""
    ref_today = today or date.today()
    forecasts_map, _, _ = generate_forecasts_map(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        horizon_days=horizon_days,
        today=ref_today,
    )
    items = sorted(
        forecasts_map.values(),
        key=lambda f: (
            0 if f.data_status == "SUFFICIENT" else 1,
            f.days_of_stock_remaining if f.days_of_stock_remaining is not None else float("inf"),
            f.facility_id,
            f.medicine_id,
        ),
    )
    if items:
        h_start = items[0].history_start_date
        h_end = items[0].history_end_date
        f_start = items[0].forecast_start_date
        f_end = items[0].forecast_end_date
    else:
        h_end = ref_today - timedelta(days=1)
        h_start = h_end - timedelta(days=lookback_days - 1)
        f_start = ref_today
        f_end = ref_today + timedelta(days=horizon_days - 1)

    return ForecastListResponse(
        horizon_days=horizon_days,
        history_start_date=h_start,
        history_end_date=h_end,
        forecast_start_date=f_start,
        forecast_end_date=f_end,
        items=items[offset : offset + limit],
        total=len(items),
        limit=limit,
        offset=offset,
    )
