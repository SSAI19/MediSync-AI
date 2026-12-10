"""Deterministic procurement recommendation engine and human-controlled approval workflow."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import math

from sqlalchemy import and_, case, distinct, func, select, update
from sqlalchemy.orm import Session, joinedload

from app.core.analytics_config import PROCUREMENT_CONFIG
from app.core.auth import assert_facility_access
from app.core.exceptions import ConflictError, NotFoundError
from app.models import (
    AuditLog,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    ProcurementRecommendation,
    TransferProposal,
    User,
)
from app.schemas.intelligence import (
    ForecastItem,
    ProcurementEvaluationNotice,
    ProcurementGenerateResponse,
    ProcurementListResponse,
    ProcurementRecommendationRead,
    ProcurementSummaryResponse,
    RiskLevel,
)
from app.services.forecasting_service import generate_forecasts_map
from app.services.risk_service import (
    ACTIVE_INCOMING_SHIPMENT_STATUSES,
    ACTIVE_INCOMING_TRANSFER_STATUSES,
    RISK_PRIORITY,
    compute_stockout_risks,
)

PENDING_PROCUREMENT_STATUSES = {"PENDING_APPROVAL", "PENDING"}


@dataclass(frozen=True)
class EvaluatedPairProcurement:
    """Deterministic replenishment metrics for a single (facility, medicine) pair."""

    facility_id: int
    facility_code: str
    medicine_id: int
    medicine_code: str
    unit_of_measure: str
    usable_stock: int
    reserved_stock: int
    incoming_shipments_stock: int
    approved_incoming_transfers: int
    effective_inventory_position: int
    average_daily_consumption: float
    forecasted_daily_demand: float
    lead_time_demand: float
    review_period_days: int
    review_period_demand: float
    supplier_lead_time: int
    minimum_stock_level: int
    safety_stock_level: int
    reorder_point: int
    target_stock_level: int
    suggested_quantity: int
    stockout_risk: RiskLevel
    urgency: RiskLevel
    data_status: str
    recorded_days: int
    forecast_explanation: str
    outcome: str | None  # None when replenishment is justified, else notice outcome

    @property
    def signature(self) -> tuple:
        return _snapshot_signature(
            current_stock=self.usable_stock,
            reserved_stock=self.reserved_stock,
            incoming_stock=self.incoming_shipments_stock,
            approved_incoming_transfers=self.approved_incoming_transfers,
            reorder_point=self.reorder_point,
            target_stock_level=self.target_stock_level,
            suggested_quantity=self.suggested_quantity,
            urgency=self.urgency,
            forecasted_demand=self.lead_time_demand,
        )


def classify_procurement_urgency(
    usable_stock: int,
    effective_position: int,
    forecasted_daily_demand: float,
    supplier_lead_time: int,
    safety_stock_level: int,
    reorder_point: int,
    stockout_risk: RiskLevel,
) -> RiskLevel:
    """Deterministically classify procurement urgency from stock coverage, lead time, and risk.

    Thresholds:
    - CRITICAL: usable stock is 0, stockout risk is CRITICAL, usable coverage <= max(3d, 0.5 * lead_time),
      or net inventory position coverage <= supplier_lead_time.
    - HIGH: stockout risk is HIGH, usable coverage <= supplier_lead_time, or net inventory < safety stock.
    - MEDIUM: stockout risk is MEDIUM, usable coverage <= lead_time + 7d, or net inventory <= 85% of ROP.
    - LOW: preventive replenishment triggered above those thresholds (net inventory <= reorder_point).
    """
    if forecasted_daily_demand <= 0 or not math.isfinite(forecasted_daily_demand):
        return "MEDIUM" if usable_stock == 0 else "LOW"

    usable_days = usable_stock / forecasted_daily_demand
    net_days = effective_position / forecasted_daily_demand
    critical_days = max(
        PROCUREMENT_CONFIG.critical_min_days,
        supplier_lead_time * PROCUREMENT_CONFIG.critical_lead_time_fraction,
    )

    if (
        usable_stock == 0
        or stockout_risk == "CRITICAL"
        or usable_days <= critical_days
        or net_days <= supplier_lead_time
    ):
        return "CRITICAL"
    if (
        stockout_risk == "HIGH"
        or usable_days <= supplier_lead_time
        or effective_position < safety_stock_level
    ):
        return "HIGH"
    if (
        stockout_risk == "MEDIUM"
        or usable_days <= (supplier_lead_time + PROCUREMENT_CONFIG.medium_extra_buffer_days)
        or effective_position <= int(reorder_point * PROCUREMENT_CONFIG.medium_reorder_ratio)
    ):
        return "MEDIUM"
    return "LOW"


def _recommendation_query():
    return select(ProcurementRecommendation).options(
        joinedload(ProcurementRecommendation.facility),
        joinedload(ProcurementRecommendation.medicine),
    )


def _serialize_recommendation(rec: ProcurementRecommendation) -> ProcurementRecommendationRead:
    med = rec.medicine
    fac = rec.facility
    effective_pos = (
        rec.current_stock + rec.incoming_stock + rec.approved_incoming_transfers
    )
    review_days = rec.review_period_days if rec.review_period_days and rec.review_period_days > 0 else 14
    review_demand = round(rec.forecasted_daily_demand * review_days, 2)
    normalized_status = "PENDING_APPROVAL" if rec.status == "PENDING" else rec.status
    return ProcurementRecommendationRead(
        id=rec.id,
        facility_id=rec.facility_id,
        facility_code=fac.facility_code,
        facility_name=fac.facility_name,
        medicine_id=rec.medicine_id,
        medicine_code=med.medicine_code,
        medicine_name=med.medicine_name,
        unit_of_measure=med.unit_of_measure,
        current_usable_stock=rec.current_stock,
        reserved_stock=rec.reserved_stock,
        incoming_shipments_stock=rec.incoming_stock,
        approved_incoming_transfers=rec.approved_incoming_transfers,
        effective_inventory_position=effective_pos,
        average_daily_consumption=round(rec.average_daily_consumption, 2),
        forecasted_daily_demand=round(rec.forecasted_daily_demand, 2),
        forecasted_lead_time_demand=round(rec.forecasted_demand, 2),
        review_period_days=review_days,
        review_period_demand=review_demand,
        minimum_stock_level=med.minimum_stock_level,
        safety_stock_level=med.safety_stock_level,
        reorder_point=rec.reorder_point,
        target_stock_level=rec.target_stock_level,
        suggested_quantity=rec.suggested_quantity,
        supplier_lead_time=rec.supplier_lead_time,
        stockout_risk=rec.stockout_risk,
        urgency=rec.urgency,
        recommendation_reason=rec.recommendation_reason,
        status=normalized_status,
        decision_notes=rec.decision_notes,
        reviewed_by_user_id=rec.reviewed_by_user_id,
        reviewed_at=rec.reviewed_at,
        created_at=rec.created_at,
    )


def _compute_incoming_supply_maps(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
) -> tuple[dict[tuple[int, int], int], dict[tuple[int, int], int]]:
    """Aggregate valid incoming shipments and approved/in-transit incoming transfers without double-counting."""
    batch_stmt = select(
        InventoryBatch.facility_id,
        InventoryBatch.medicine_id,
        InventoryBatch.batch_number,
    )
    if facility_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.medicine_id == medicine_id)

    existing_batch_numbers: dict[tuple[int, int], set[str]] = defaultdict(set)
    for fid_b, mid_b, batch_num in db.execute(batch_stmt).all():
        existing_batch_numbers[(fid_b, mid_b)].add(batch_num)

    # 1. Valid active supplier shipments (SCHEDULED, IN_TRANSIT, DELAYED; never RECEIVED/CANCELLED/REJECTED)
    ship_stmt = (
        select(IncomingShipment)
        .where(
            IncomingShipment.shipment_status.in_(ACTIVE_INCOMING_SHIPMENT_STATUSES),
            IncomingShipment.actual_arrival_date.is_(None),
        )
        .order_by(IncomingShipment.id.asc())
    )
    if facility_id is not None:
        ship_stmt = ship_stmt.where(IncomingShipment.facility_id == facility_id)
    if medicine_id is not None:
        ship_stmt = ship_stmt.where(IncomingShipment.medicine_id == medicine_id)

    incoming_shipments_map: dict[tuple[int, int], int] = defaultdict(int)
    seen_shipment_batches: set[tuple[int, int, str]] = set()
    for shp in db.scalars(ship_stmt).all():
        if shp.expected_quantity <= 0:
            continue
        pair = (shp.facility_id, shp.medicine_id)
        if shp.batch_number in existing_batch_numbers.get(pair, set()):
            continue
        dedup_key = (shp.facility_id, shp.medicine_id, shp.batch_number)
        if dedup_key in seen_shipment_batches:
            continue
        seen_shipment_batches.add(dedup_key)
        incoming_shipments_map[pair] += shp.expected_quantity

    # 2. Valid incoming inter-facility transfers (APPROVED, IN_TRANSIT; never PENDING/REJECTED/CANCELLED/RECEIVED)
    xfer_stmt = select(TransferProposal).where(
        TransferProposal.approval_status.in_(ACTIVE_INCOMING_TRANSFER_STATUSES)
    )
    if facility_id is not None:
        xfer_stmt = xfer_stmt.where(TransferProposal.destination_facility_id == facility_id)
    if medicine_id is not None:
        xfer_stmt = xfer_stmt.where(TransferProposal.medicine_id == medicine_id)

    incoming_transfers_map: dict[tuple[int, int], int] = defaultdict(int)
    for xfer in db.scalars(xfer_stmt).all():
        if xfer.proposed_quantity <= 0:
            continue
        pair = (xfer.destination_facility_id, xfer.medicine_id)
        trf_suffix = f"-TRF-{xfer.id}"
        if any(bn.endswith(trf_suffix) for bn in existing_batch_numbers.get(pair, set())):
            continue
        incoming_transfers_map[pair] += xfer.proposed_quantity

    return incoming_shipments_map, incoming_transfers_map


def _validate_filter_entities(
    db: Session,
    facility_id: int | None,
    medicine_id: int | None,
) -> None:
    if facility_id is not None and db.get(Facility, facility_id) is None:
        raise NotFoundError("Facility", facility_id)
    if medicine_id is not None and db.get(Medicine, medicine_id) is None:
        raise NotFoundError("Medicine", medicine_id)


def _snapshot_signature(
    current_stock: int,
    reserved_stock: int,
    incoming_stock: int,
    approved_incoming_transfers: int,
    reorder_point: int,
    target_stock_level: int,
    suggested_quantity: int,
    urgency: str,
    forecasted_demand: float,
) -> tuple:
    return (
        current_stock,
        reserved_stock,
        incoming_stock,
        approved_incoming_transfers,
        reorder_point,
        target_stock_level,
        suggested_quantity,
        urgency,
        round(forecasted_demand, 2),
    )


def _calculate_pair_procurement(
    fac: Facility,
    med: Medicine,
    fc: ForecastItem,
    stockout_risk: RiskLevel,
    incoming_ship: int,
    incoming_xfer: int,
    review_period_days: int,
) -> EvaluatedPairProcurement:
    """Shared deterministic calculation used by both generation and pre-approval revalidation."""
    usable_stock = fc.usable_stock
    reserved_stock = fc.reserved_stock
    effective_pos = usable_stock + incoming_ship + incoming_xfer

    lead_time = med.standard_supplier_lead_time
    avg_daily = fc.average_daily_consumption
    forecast_daily = fc.forecast_daily_demand
    lead_time_demand = round(forecast_daily * lead_time, 2)
    review_demand = round(forecast_daily * review_period_days, 2)
    reorder_point = max(
        med.minimum_stock_level,
        math.ceil(lead_time_demand) + med.safety_stock_level,
    )
    target_stock = max(
        reorder_point,
        math.ceil(lead_time_demand + review_demand) + med.safety_stock_level,
    )

    outcome: str | None = None
    suggested_qty = 0
    if fc.data_status == "INSUFFICIENT_DATA":
        outcome = "INSUFFICIENT_DATA"
    elif forecast_daily <= 0:
        outcome = "ZERO_DEMAND"
    elif effective_pos > reorder_point:
        outcome = "ADEQUATE_STOCK"
    else:
        suggested_qty = max(0, target_stock - effective_pos)
        if suggested_qty <= 0:
            outcome = "ADEQUATE_STOCK"

    urgency = classify_procurement_urgency(
        usable_stock=usable_stock,
        effective_position=effective_pos,
        forecasted_daily_demand=forecast_daily,
        supplier_lead_time=lead_time,
        safety_stock_level=med.safety_stock_level,
        reorder_point=reorder_point,
        stockout_risk=stockout_risk,
    )

    return EvaluatedPairProcurement(
        facility_id=fac.id,
        facility_code=fac.facility_code,
        medicine_id=med.id,
        medicine_code=med.medicine_code,
        unit_of_measure=med.unit_of_measure,
        usable_stock=usable_stock,
        reserved_stock=reserved_stock,
        incoming_shipments_stock=incoming_ship,
        approved_incoming_transfers=incoming_xfer,
        effective_inventory_position=effective_pos,
        average_daily_consumption=avg_daily,
        forecasted_daily_demand=forecast_daily,
        lead_time_demand=lead_time_demand,
        review_period_days=review_period_days,
        review_period_demand=review_demand,
        supplier_lead_time=lead_time,
        minimum_stock_level=med.minimum_stock_level,
        safety_stock_level=med.safety_stock_level,
        reorder_point=reorder_point,
        target_stock_level=target_stock,
        suggested_quantity=suggested_qty,
        stockout_risk=stockout_risk,
        urgency=urgency,
        data_status=fc.data_status,
        recorded_days=fc.recorded_days,
        forecast_explanation=fc.explanation,
        outcome=outcome,
    )


def _evaluate_procurement_pairs(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = PROCUREMENT_CONFIG.default_lookback_days,
    review_period_days: int = PROCUREMENT_CONFIG.default_review_period_days,
    today: date | None = None,
) -> dict[tuple[int, int], EvaluatedPairProcurement]:
    """Evaluate procurement metrics in bulk for the requested facility/medicine scope."""
    ref_today = today or date.today()
    precomputed = generate_forecasts_map(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        today=ref_today,
    )
    forecasts_map, facilities, medicines = precomputed
    risks = compute_stockout_risks(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        today=ref_today,
        precomputed_forecasts=precomputed,
    )
    risk_by_pair = {(r.facility_id, r.medicine_id): r for r in risks}
    incoming_shipments_map, incoming_transfers_map = _compute_incoming_supply_maps(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
    )

    evaluated: dict[tuple[int, int], EvaluatedPairProcurement] = {}
    for key, fc in sorted(forecasts_map.items()):
        fid, mid = key
        pair_risk = risk_by_pair.get(key)
        stockout_risk: RiskLevel = pair_risk.risk_level if pair_risk is not None else "LOW"
        evaluated[key] = _calculate_pair_procurement(
            fac=facilities[fid],
            med=medicines[mid],
            fc=fc,
            stockout_risk=stockout_risk,
            incoming_ship=incoming_shipments_map.get(key, 0),
            incoming_xfer=incoming_transfers_map.get(key, 0),
            review_period_days=review_period_days,
        )
    return evaluated


def generate_procurement_recommendations(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    lookback_days: int = PROCUREMENT_CONFIG.default_lookback_days,
    review_period_days: int = PROCUREMENT_CONFIG.default_review_period_days,
    today: date | None = None,
) -> ProcurementGenerateResponse:
    """Deterministically evaluate replenishment requirements and persist PENDING_APPROVAL recommendations.

    Does not modify inventory or automatically submit purchase orders.
    """
    _validate_filter_entities(db, facility_id, medicine_id)
    ref_today = today or date.today()
    now_utc = datetime.now(timezone.utc)

    evaluated_map = _evaluate_procurement_pairs(
        db=db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        lookback_days=lookback_days,
        review_period_days=review_period_days,
        today=ref_today,
    )

    pending_stmt = (
        select(ProcurementRecommendation)
        .where(ProcurementRecommendation.status.in_(PENDING_PROCUREMENT_STATUSES))
        .order_by(ProcurementRecommendation.id.asc())
    )
    if facility_id is not None:
        pending_stmt = pending_stmt.where(ProcurementRecommendation.facility_id == facility_id)
    if medicine_id is not None:
        pending_stmt = pending_stmt.where(ProcurementRecommendation.medicine_id == medicine_id)

    pending_by_pair: dict[tuple[int, int], list[ProcurementRecommendation]] = defaultdict(list)
    for row in db.scalars(pending_stmt).all():
        pending_by_pair[(row.facility_id, row.medicine_id)].append(row)

    created_rows: list[ProcurementRecommendation] = []
    notices: list[ProcurementEvaluationNotice] = []
    superseded_count = 0
    skipped_duplicate_count = 0
    insufficient_data_count = 0

    def _supersede_rows(rows: list[ProcurementRecommendation], reason_note: str) -> int:
        count = 0
        for stale in rows:
            prev_status = stale.status
            stale.status = "SUPERSEDED"
            stale.decision_notes = reason_note
            stale.reviewed_by_user_id = current_user.id
            stale.reviewed_at = now_utc
            db.add(
                AuditLog(
                    user_id=current_user.id,
                    facility_id=stale.facility_id,
                    action="SUPERSEDE_PROCUREMENT",
                    entity_type="ProcurementRecommendation",
                    entity_id=stale.id,
                    previous_value=json.dumps({"status": prev_status}),
                    new_value=json.dumps({"status": "SUPERSEDED", "reason": reason_note}),
                )
            )
            count += 1
        return count

    for key, ev in sorted(evaluated_map.items()):
        fid, mid = key
        existing_pending = pending_by_pair.get(key, [])

        if ev.outcome == "INSUFFICIENT_DATA":
            insufficient_data_count += 1
            if existing_pending:
                superseded_count += _supersede_rows(
                    existing_pending,
                    "Superseded: historical consumption data is insufficient for reliable projection.",
                )
            notices.append(
                ProcurementEvaluationNotice(
                    facility_id=fid,
                    facility_code=ev.facility_code,
                    medicine_id=mid,
                    medicine_code=ev.medicine_code,
                    outcome="INSUFFICIENT_DATA",
                    reason=ev.forecast_explanation,
                )
            )
            continue

        if ev.outcome == "ZERO_DEMAND":
            if existing_pending:
                superseded_count += _supersede_rows(
                    existing_pending,
                    "Superseded: zero forecasted consumption demand in lookback window.",
                )
            notices.append(
                ProcurementEvaluationNotice(
                    facility_id=fid,
                    facility_code=ev.facility_code,
                    medicine_id=mid,
                    medicine_code=ev.medicine_code,
                    outcome="ZERO_DEMAND",
                    reason=(
                        f"Zero forecasted daily demand ({ev.recorded_days} recorded days); "
                        "replenishment order not justified."
                    ),
                )
            )
            continue

        if ev.outcome == "ADEQUATE_STOCK" or ev.suggested_quantity <= 0:
            if existing_pending:
                superseded_count += _supersede_rows(
                    existing_pending,
                    (
                        f"Superseded: net inventory position ({ev.effective_inventory_position}) now exceeds "
                        f"reorder point ({ev.reorder_point})."
                    ),
                )
            notices.append(
                ProcurementEvaluationNotice(
                    facility_id=fid,
                    facility_code=ev.facility_code,
                    medicine_id=mid,
                    medicine_code=ev.medicine_code,
                    outcome="ADEQUATE_STOCK",
                    reason=(
                        f"Net inventory position ({ev.effective_inventory_position} = {ev.usable_stock} usable + "
                        f"{ev.incoming_shipments_stock} shipments + {ev.approved_incoming_transfers} transfers) "
                        f"exceeds reorder point ({ev.reorder_point})."
                    ),
                )
            )
            continue

        new_sig = ev.signature

        if existing_pending:
            latest_pending = existing_pending[-1]
            if len(existing_pending) > 1:
                superseded_count += _supersede_rows(
                    existing_pending[:-1],
                    "Superseded duplicate older pending procurement recommendation.",
                )
            existing_sig = _snapshot_signature(
                current_stock=latest_pending.current_stock,
                reserved_stock=latest_pending.reserved_stock,
                incoming_stock=latest_pending.incoming_stock,
                approved_incoming_transfers=latest_pending.approved_incoming_transfers,
                reorder_point=latest_pending.reorder_point,
                target_stock_level=latest_pending.target_stock_level,
                suggested_quantity=latest_pending.suggested_quantity,
                urgency=latest_pending.urgency,
                forecasted_demand=latest_pending.forecasted_demand,
            )
            if existing_sig == new_sig:
                skipped_duplicate_count += 1
                notices.append(
                    ProcurementEvaluationNotice(
                        facility_id=fid,
                        facility_code=ev.facility_code,
                        medicine_id=mid,
                        medicine_code=ev.medicine_code,
                        outcome="DUPLICATE_SKIPPED",
                        reason=f"Existing pending recommendation #{latest_pending.id} matches current figures.",
                    )
                )
                continue

            superseded_count += _supersede_rows(
                [latest_pending],
                "Superseded due to updated inventory position or consumption forecast.",
            )

        reason = (
            f"Net inventory position={ev.effective_inventory_position} {ev.unit_of_measure} "
            f"(usable={ev.usable_stock}, reserved={ev.reserved_stock} excluded from available, "
            f"incoming shipments={ev.incoming_shipments_stock}, approved/in-transit transfers={ev.approved_incoming_transfers}) "
            f"is at or below reorder point={ev.reorder_point} "
            f"(lead-time demand {ev.lead_time_demand:.1f} over {ev.supplier_lead_time}d at WMA {ev.forecasted_daily_demand:.2f}/day "
            f"[SMA {ev.average_daily_consumption:.2f}/day across {ev.recorded_days}d] + safety stock {ev.safety_stock_level}). "
            f"Target stock={ev.target_stock_level} (+{ev.review_period_days}d review demand {ev.review_period_demand:.1f}) -> "
            f"suggested purchase={ev.suggested_quantity} {ev.unit_of_measure}. "
            f"Stockout risk={ev.stockout_risk}; urgency={ev.urgency}."
        )

        rec = ProcurementRecommendation(
            facility_id=fid,
            medicine_id=mid,
            current_stock=ev.usable_stock,
            reserved_stock=ev.reserved_stock,
            incoming_stock=ev.incoming_shipments_stock,
            approved_incoming_transfers=ev.approved_incoming_transfers,
            average_daily_consumption=ev.average_daily_consumption,
            forecasted_daily_demand=ev.forecasted_daily_demand,
            forecasted_demand=ev.lead_time_demand,
            review_period_days=ev.review_period_days,
            reorder_point=ev.reorder_point,
            target_stock_level=ev.target_stock_level,
            suggested_quantity=ev.suggested_quantity,
            supplier_lead_time=ev.supplier_lead_time,
            stockout_risk=ev.stockout_risk,
            urgency=ev.urgency,
            recommendation_reason=reason,
            status="PENDING_APPROVAL",
        )
        db.add(rec)
        db.flush()

        db.add(
            AuditLog(
                user_id=current_user.id,
                facility_id=fid,
                action="GENERATE_PROCUREMENT",
                entity_type="ProcurementRecommendation",
                entity_id=rec.id,
                previous_value=None,
                new_value=json.dumps(
                    {
                        "facility_id": fid,
                        "medicine_id": mid,
                        "suggested_quantity": ev.suggested_quantity,
                        "reorder_point": ev.reorder_point,
                        "target_stock_level": ev.target_stock_level,
                        "urgency": ev.urgency,
                        "status": "PENDING_APPROVAL",
                    }
                ),
            )
        )
        created_rows.append(rec)

    db.commit()

    loaded: list[ProcurementRecommendation] = []
    if created_rows:
        created_ids = [r.id for r in created_rows]
        loaded = (
            db.scalars(_recommendation_query().where(ProcurementRecommendation.id.in_(created_ids)))
            .unique()
            .all()
        )
    serialized = [_serialize_recommendation(r) for r in loaded]
    serialized.sort(
        key=lambda item: (
            RISK_PRIORITY.get(item.urgency, 9),
            -item.suggested_quantity,
            item.facility_id,
            item.medicine_id,
        )
    )

    return ProcurementGenerateResponse(
        generated_count=len(serialized),
        superseded_count=superseded_count,
        skipped_duplicate_count=skipped_duplicate_count,
        insufficient_data_count=insufficient_data_count,
        items=serialized,
        notices=notices,
    )


def _apply_procurement_filters(
    stmt,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    urgency: RiskLevel | None = None,
    status_filter: str | None = None,
):
    if facility_id is not None:
        stmt = stmt.where(ProcurementRecommendation.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(ProcurementRecommendation.medicine_id == medicine_id)
    if urgency is not None:
        stmt = stmt.where(ProcurementRecommendation.urgency == urgency)
    if status_filter is not None:
        if status_filter == "PENDING_APPROVAL":
            stmt = stmt.where(ProcurementRecommendation.status.in_(PENDING_PROCUREMENT_STATUSES))
        else:
            stmt = stmt.where(ProcurementRecommendation.status == status_filter)
    return stmt


def list_procurement_recommendations(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    urgency: RiskLevel | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ProcurementListResponse:
    """List persisted procurement recommendations using SQL filtering, ordering, count, and pagination."""
    count_stmt = _apply_procurement_filters(
        select(func.count(ProcurementRecommendation.id)),
        facility_id=facility_id,
        medicine_id=medicine_id,
        urgency=urgency,
        status_filter=status_filter,
    )
    total = int(db.scalar(count_stmt) or 0)

    status_rank = case(
        (ProcurementRecommendation.status.in_(PENDING_PROCUREMENT_STATUSES), 0),
        (ProcurementRecommendation.status == "APPROVED", 1),
        (ProcurementRecommendation.status == "REJECTED", 2),
        (ProcurementRecommendation.status == "SUPERSEDED", 3),
        else_=9,
    )
    urgency_rank = case(
        (ProcurementRecommendation.urgency == "CRITICAL", 0),
        (ProcurementRecommendation.urgency == "HIGH", 1),
        (ProcurementRecommendation.urgency == "MEDIUM", 2),
        (ProcurementRecommendation.urgency == "LOW", 3),
        else_=9,
    )

    items_stmt = (
        _apply_procurement_filters(
            _recommendation_query(),
            facility_id=facility_id,
            medicine_id=medicine_id,
            urgency=urgency,
            status_filter=status_filter,
        )
        .order_by(
            status_rank.asc(),
            urgency_rank.asc(),
            ProcurementRecommendation.suggested_quantity.desc(),
            ProcurementRecommendation.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    rows = db.scalars(items_stmt).all()
    return ProcurementListResponse(
        items=[_serialize_recommendation(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_procurement_recommendation_or_404(
    db: Session,
    recommendation_id: int,
    current_user: User,
) -> ProcurementRecommendationRead:
    """Retrieve a single procurement recommendation enforcing facility-level authorization."""
    rec = db.scalar(
        _recommendation_query().where(ProcurementRecommendation.id == recommendation_id)
    )
    if rec is None:
        raise NotFoundError("ProcurementRecommendation", recommendation_id)
    assert_facility_access(current_user, rec.facility_id)
    return _serialize_recommendation(rec)


def get_procurement_summary(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
) -> ProcurementSummaryResponse:
    """Compute live procurement status and urgency statistics via a single SQL aggregate query."""
    is_pending = ProcurementRecommendation.status.in_(PENDING_PROCUREMENT_STATUSES)
    stmt = select(
        func.count(ProcurementRecommendation.id).label("total_recommendations"),
        func.coalesce(func.sum(case((is_pending, 1), else_=0)), 0).label("pending_count"),
        func.coalesce(
            func.sum(case((ProcurementRecommendation.status == "APPROVED", 1), else_=0)), 0
        ).label("approved_count"),
        func.coalesce(
            func.sum(case((ProcurementRecommendation.status == "REJECTED", 1), else_=0)), 0
        ).label("rejected_count"),
        func.coalesce(
            func.sum(case((ProcurementRecommendation.status == "SUPERSEDED", 1), else_=0)), 0
        ).label("superseded_count"),
        func.coalesce(
            func.sum(
                case(
                    (and_(is_pending, ProcurementRecommendation.urgency == "CRITICAL"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("critical_pending_count"),
        func.coalesce(
            func.sum(
                case(
                    (and_(is_pending, ProcurementRecommendation.urgency == "HIGH"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("high_pending_count"),
        func.coalesce(
            func.sum(
                case(
                    (and_(is_pending, ProcurementRecommendation.urgency == "MEDIUM"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("medium_pending_count"),
        func.coalesce(
            func.sum(
                case(
                    (and_(is_pending, ProcurementRecommendation.urgency == "LOW"), 1),
                    else_=0,
                )
            ),
            0,
        ).label("low_pending_count"),
        func.coalesce(
            func.sum(case((is_pending, ProcurementRecommendation.suggested_quantity), else_=0)),
            0,
        ).label("total_suggested_quantity"),
        func.coalesce(
            func.sum(
                case(
                    (
                        ProcurementRecommendation.status == "APPROVED",
                        ProcurementRecommendation.suggested_quantity,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("total_approved_quantity"),
        func.count(
            distinct(case((is_pending, ProcurementRecommendation.facility_id), else_=None))
        ).label("facilities_impacted"),
    )
    if facility_id is not None:
        stmt = stmt.where(ProcurementRecommendation.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(ProcurementRecommendation.medicine_id == medicine_id)

    row = db.execute(stmt).one()
    return ProcurementSummaryResponse(
        total_recommendations=int(row.total_recommendations or 0),
        pending_count=int(row.pending_count or 0),
        approved_count=int(row.approved_count or 0),
        rejected_count=int(row.rejected_count or 0),
        superseded_count=int(row.superseded_count or 0),
        critical_pending_count=int(row.critical_pending_count or 0),
        high_pending_count=int(row.high_pending_count or 0),
        medium_pending_count=int(row.medium_pending_count or 0),
        low_pending_count=int(row.low_pending_count or 0),
        total_suggested_quantity=int(row.total_suggested_quantity or 0),
        total_approved_quantity=int(row.total_approved_quantity or 0),
        facilities_impacted=int(row.facilities_impacted or 0),
    )


def _describe_staleness(
    rec_snapshot: dict,
    ev: EvaluatedPairProcurement | None,
) -> str | None:
    """Return a clear explanation if a pending recommendation is no longer valid, else None."""
    if ev is None:
        return "Facility or medicine is no longer active or eligible for procurement."
    if ev.outcome is not None or ev.suggested_quantity <= 0:
        if ev.outcome == "ADEQUATE_STOCK":
            return (
                f"Net inventory position ({ev.effective_inventory_position}) now exceeds "
                f"reorder point ({ev.reorder_point}); suggested quantity is now 0."
            )
        if ev.outcome == "ZERO_DEMAND":
            return "Forecasted demand is now 0.0/day; replenishment is no longer justified."
        if ev.outcome == "INSUFFICIENT_DATA":
            return "Consumption history is insufficient for reliable demand projection."
        return "Replenishment is no longer required under current inventory and demand."

    old_sig = _snapshot_signature(
        current_stock=rec_snapshot["current_stock"],
        reserved_stock=rec_snapshot["reserved_stock"],
        incoming_stock=rec_snapshot["incoming_stock"],
        approved_incoming_transfers=rec_snapshot["approved_incoming_transfers"],
        reorder_point=rec_snapshot["reorder_point"],
        target_stock_level=rec_snapshot["target_stock_level"],
        suggested_quantity=rec_snapshot["suggested_quantity"],
        urgency=rec_snapshot["urgency"],
        forecasted_demand=rec_snapshot["forecasted_demand"],
    )
    if ev.signature == old_sig:
        return None

    diffs: list[str] = []
    if ev.usable_stock != rec_snapshot["current_stock"]:
        diffs.append(f"usable stock {rec_snapshot['current_stock']} -> {ev.usable_stock}")
    if ev.reserved_stock != rec_snapshot["reserved_stock"]:
        diffs.append(f"reserved stock {rec_snapshot['reserved_stock']} -> {ev.reserved_stock}")
    if ev.incoming_shipments_stock != rec_snapshot["incoming_stock"]:
        diffs.append(
            f"incoming shipments {rec_snapshot['incoming_stock']} -> {ev.incoming_shipments_stock}"
        )
    if ev.approved_incoming_transfers != rec_snapshot["approved_incoming_transfers"]:
        diffs.append(
            f"incoming transfers {rec_snapshot['approved_incoming_transfers']} -> {ev.approved_incoming_transfers}"
        )
    if round(ev.lead_time_demand, 2) != round(rec_snapshot["forecasted_demand"], 2):
        diffs.append(
            f"lead-time demand {rec_snapshot['forecasted_demand']:.2f} -> {ev.lead_time_demand:.2f}"
        )
    if ev.reorder_point != rec_snapshot["reorder_point"]:
        diffs.append(f"reorder point {rec_snapshot['reorder_point']} -> {ev.reorder_point}")
    if ev.target_stock_level != rec_snapshot["target_stock_level"]:
        diffs.append(f"target stock {rec_snapshot['target_stock_level']} -> {ev.target_stock_level}")
    if ev.suggested_quantity != rec_snapshot["suggested_quantity"]:
        diffs.append(
            f"suggested quantity {rec_snapshot['suggested_quantity']} -> {ev.suggested_quantity}"
        )
    if ev.urgency != rec_snapshot["urgency"]:
        diffs.append(f"urgency {rec_snapshot['urgency']} -> {ev.urgency}")

    detail = "; ".join(diffs) if diffs else "underlying inventory or forecast inputs changed"
    return f"Underlying supply/demand changed ({detail})."


def _decide_procurement_recommendation(
    db: Session,
    recommendation_id: int,
    current_user: User,
    target_status: str,
    audit_action: str,
    notes: str | None = None,
    today: date | None = None,
) -> ProcurementRecommendationRead:
    rec = db.scalar(
        _recommendation_query().where(ProcurementRecommendation.id == recommendation_id)
    )
    if rec is None:
        raise NotFoundError("ProcurementRecommendation", recommendation_id)
    assert_facility_access(current_user, rec.facility_id)

    if rec.status not in PENDING_PROCUREMENT_STATUSES:
        verb = "approved" if target_status == "APPROVED" else "rejected"
        raise ConflictError(
            f"Procurement recommendation ID {recommendation_id} cannot be {verb} from status '{rec.status}'."
        )

    previous_status = rec.status
    facility_id = rec.facility_id
    medicine_id = rec.medicine_id
    review_period_days = (
        rec.review_period_days if rec.review_period_days and rec.review_period_days > 0 else 14
    )
    rec_snapshot = {
        "current_stock": rec.current_stock,
        "reserved_stock": rec.reserved_stock,
        "incoming_stock": rec.incoming_stock,
        "approved_incoming_transfers": rec.approved_incoming_transfers,
        "reorder_point": rec.reorder_point,
        "target_stock_level": rec.target_stock_level,
        "suggested_quantity": rec.suggested_quantity,
        "urgency": rec.urgency,
        "forecasted_demand": rec.forecasted_demand,
    }
    now_utc = datetime.now(timezone.utc)
    clean_notes = notes.strip() if notes and notes.strip() else None

    # Release the initial read-only snapshot so the conditional UPDATE acquires the SQLite
    # write lock against the latest committed inventory, shipment, transfer, and consumption state.
    db.rollback()

    stale_error_message: str | None = None
    try:
        # 1. Atomic status lock: only ONE concurrent caller can claim PENDING_APPROVAL.
        lock_res = db.execute(
            update(ProcurementRecommendation)
            .where(
                ProcurementRecommendation.id == recommendation_id,
                ProcurementRecommendation.status.in_(PENDING_PROCUREMENT_STATUSES),
            )
            .values(
                status=target_status,
                decision_notes=clean_notes,
                reviewed_by_user_id=current_user.id,
                reviewed_at=now_utc,
            )
        )
        if lock_res.rowcount != 1:
            db.rollback()
            raise ConflictError(
                f"Procurement recommendation ID {recommendation_id} was already processed concurrently."
            )

        # 2. Before committing an APPROVAL, revalidate inside the locked transaction.
        if target_status == "APPROVED":
            evaluated_map = _evaluate_procurement_pairs(
                db=db,
                facility_id=facility_id,
                medicine_id=medicine_id,
                lookback_days=PROCUREMENT_CONFIG.default_lookback_days,
                review_period_days=review_period_days,
                today=today,
            )
            ev = evaluated_map.get((facility_id, medicine_id))
            stale_reason = _describe_staleness(rec_snapshot, ev)
            if stale_reason is not None:
                supersede_note = (
                    f"Superseded during approval validation: {stale_reason} "
                    "Generate a fresh procurement recommendation."
                )
                db.execute(
                    update(ProcurementRecommendation)
                    .where(ProcurementRecommendation.id == recommendation_id)
                    .values(
                        status="SUPERSEDED",
                        decision_notes=supersede_note,
                        reviewed_by_user_id=current_user.id,
                        reviewed_at=now_utc,
                    )
                )
                db.add(
                    AuditLog(
                        user_id=current_user.id,
                        facility_id=facility_id,
                        action="SUPERSEDE_PROCUREMENT",
                        entity_type="ProcurementRecommendation",
                        entity_id=recommendation_id,
                        previous_value=json.dumps({"status": previous_status}),
                        new_value=json.dumps(
                            {
                                "status": "SUPERSEDED",
                                "blocked_approval_attempt": True,
                                "reason": stale_reason,
                                "recalculated_suggested_quantity": ev.suggested_quantity if ev else 0,
                            }
                        ),
                    )
                )
                db.commit()
                stale_error_message = (
                    f"Procurement recommendation #{recommendation_id} is stale and was marked SUPERSEDED: "
                    f"{stale_reason} Please generate a fresh recommendation."
                )

        if stale_error_message is None:
            db.add(
                AuditLog(
                    user_id=current_user.id,
                    facility_id=facility_id,
                    action=audit_action,
                    entity_type="ProcurementRecommendation",
                    entity_id=recommendation_id,
                    previous_value=json.dumps({"status": previous_status}),
                    new_value=json.dumps(
                        {
                            "status": target_status,
                            "suggested_quantity": rec_snapshot["suggested_quantity"],
                            "notes": clean_notes,
                        }
                    ),
                )
            )
            db.commit()
    except Exception:
        db.rollback()
        raise

    if stale_error_message is not None:
        raise ConflictError(stale_error_message)

    db.expire_all()
    refreshed = db.scalar(
        _recommendation_query().where(ProcurementRecommendation.id == recommendation_id)
    )
    return _serialize_recommendation(refreshed)


def approve_procurement_recommendation(
    db: Session,
    recommendation_id: int,
    current_user: User,
    notes: str | None = None,
) -> ProcurementRecommendationRead:
    """Approve a pending procurement recommendation after live revalidation (no auto-PO or stock mutation)."""
    return _decide_procurement_recommendation(
        db=db,
        recommendation_id=recommendation_id,
        current_user=current_user,
        target_status="APPROVED",
        audit_action="APPROVE_PROCUREMENT",
        notes=notes,
    )


def reject_procurement_recommendation(
    db: Session,
    recommendation_id: int,
    current_user: User,
    notes: str | None = None,
) -> ProcurementRecommendationRead:
    """Reject a pending procurement recommendation without modifying physical inventory."""
    return _decide_procurement_recommendation(
        db=db,
        recommendation_id=recommendation_id,
        current_user=current_user,
        target_status="REJECTED",
        audit_action="REJECT_PROCUREMENT",
        notes=notes,
    )
