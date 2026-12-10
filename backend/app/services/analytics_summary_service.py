"""Aggregate operational predictive intelligence summary service."""

from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from app.core.analytics_config import EXPIRY_RISK_CONFIG, FORECAST_CONFIG
from app.schemas.intelligence import AnalyticsSummaryResponse, AttentionMedicineItem
from app.services.expiry_service import evaluate_batch_expiry_alerts
from app.services.forecasting_service import generate_forecasts_map
from app.services.risk_service import RISK_PRIORITY, compute_stockout_risks


def get_analytics_summary(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = FORECAST_CONFIG.default_lookback_days,
    today: date | None = None,
    attention_limit: int = 12,
) -> AnalyticsSummaryResponse:
    """Compute unified predictive KPIs in a single pass without redundant forecast calculations."""
    ref_today = today or date.today()
    precomputed = generate_forecasts_map(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        today=ref_today,
    )

    risks = compute_stockout_risks(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        today=ref_today,
        precomputed_forecasts=precomputed,
    )
    expiry_alerts = evaluate_batch_expiry_alerts(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        max_days_to_expiry=None,
        lookback_days=lookback_days,
        today=ref_today,
        precomputed_forecasts=precomputed,
    )

    crit_count = sum(1 for r in risks if r.risk_level == "CRITICAL")
    high_count = sum(1 for r in risks if r.risk_level == "HIGH")
    med_count = sum(1 for r in risks if r.risk_level == "MEDIUM")
    low_count = sum(1 for r in risks if r.risk_level == "LOW")
    approaching_stockout = sum(
        1
        for r in risks
        if r.risk_level in ("CRITICAL", "HIGH")
        or (r.days_of_stock is not None and r.days_of_stock <= 14.0)
    )

    expired_batches = sum(1 for a in expiry_alerts if a.expiry_window == "EXPIRED")
    exp_7 = sum(
        1
        for a in expiry_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.critical_days
    )
    exp_30 = sum(
        1
        for a in expiry_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.high_days
    )
    exp_60 = sum(
        1
        for a in expiry_alerts
        if a.expiry_window != "EXPIRED" and 0 <= a.days_until_expiry <= EXPIRY_RISK_CONFIG.medium_days
    )

    at_risk_alerts = [
        a
        for a in expiry_alerts
        if a.expiry_window == "EXPIRED" or a.days_until_expiry <= EXPIRY_RISK_CONFIG.medium_days
    ]
    total_qty_at_expiry_risk = sum(a.available_quantity for a in at_risk_alerts)
    total_wastage = sum(a.potential_wastage_quantity for a in at_risk_alerts)

    expiry_by_pair: dict[tuple[int, int], list] = defaultdict(list)
    for alert in at_risk_alerts:
        expiry_by_pair[(alert.facility_id, alert.medicine_id)].append(alert)

    attention_items: list[AttentionMedicineItem] = []
    for r in risks:
        key = (r.facility_id, r.medicine_id)
        pair_exp = expiry_by_pair.get(key, [])
        reasons: list[str] = []

        if r.risk_level in ("CRITICAL", "HIGH"):
            reasons.append(f"{r.risk_level} stockout risk ({r.days_of_stock or 0:.1f}d remaining)")
        if r.has_delayed_shipment:
            reasons.append("Delayed incoming shipment")
        if r.only_expired_stock:
            reasons.append("Only expired stock on hand")

        exp_qty = sum(a.available_quantity for a in pair_exp if a.available_quantity > 0)
        wastage_qty = sum(a.potential_wastage_quantity for a in pair_exp)
        earliest_exp = min((a.expiry_date for a in pair_exp), default=None)
        if exp_qty > 0 and (wastage_qty > 0 or any(a.days_until_expiry <= 30 for a in pair_exp)):
            reasons.append(
                f"{exp_qty} units expiring/expired ({wastage_qty} potential wastage)"
            )

        if not reasons:
            continue

        attention_items.append(
            AttentionMedicineItem(
                facility_id=r.facility_id,
                facility_code=r.facility_code,
                facility_name=r.facility_name,
                medicine_id=r.medicine_id,
                medicine_code=r.medicine_code,
                medicine_name=r.medicine_name,
                attention_reasons=reasons,
                stockout_risk_level=r.risk_level,
                days_of_stock=r.days_of_stock,
                expected_stockout_date=r.expected_stockout_date,
                projected_shortage_quantity=r.projected_shortage_quantity,
                expiring_quantity_at_risk=exp_qty,
                earliest_expiry_date=earliest_exp,
            )
        )

    attention_items.sort(
        key=lambda item: (
            RISK_PRIORITY[item.stockout_risk_level],
            item.days_of_stock if item.days_of_stock is not None else float("inf"),
            -item.expiring_quantity_at_risk,
            item.facility_id,
            item.medicine_id,
        )
    )

    return AnalyticsSummaryResponse(
        analysis_date=ref_today,
        history_window_days=lookback_days,
        total_combinations_analyzed=len(risks),
        critical_stockout_risks=crit_count,
        high_stockout_risks=high_count,
        medium_stockout_risks=med_count,
        low_stockout_risks=low_count,
        medicines_approaching_stockout=approaching_stockout,
        expired_batches=expired_batches,
        expiring_within_7_days=exp_7,
        expiring_within_30_days=exp_30,
        expiring_within_60_days=exp_60,
        total_expiring_batches=len(at_risk_alerts),
        total_quantity_at_expiry_risk=total_qty_at_expiry_risk,
        total_potential_wastage_units=total_wastage,
        medicines_requiring_attention=attention_items[:attention_limit],
    )
