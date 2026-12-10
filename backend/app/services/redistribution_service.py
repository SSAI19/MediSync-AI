"""Deterministic medicine redistribution engine and transaction-safe transfer lifecycle."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import math

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.core.analytics_config import REDISTRIBUTION_CONFIG
from app.core.auth import ForbiddenError
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models import (
    AuditLog,
    Facility,
    InventoryBatch,
    Medicine,
    TransferHistory,
    TransferProposal,
    User,
)
from app.schemas.intelligence import (
    RedistributionGenerateResponse,
    RedistributionListResponse,
    RedistributionProposalRead,
    RejectedDonorAlternative,
    ShortageFacilitySummary,
    SurplusDonorSummary,
)
from app.services.expiry_service import evaluate_batch_expiry_alerts
from app.services.forecasting_service import (
    UNUSABLE_BATCH_STATUSES,
    generate_forecasts_map,
    is_batch_usable,
)
from app.services.risk_service import RISK_PRIORITY, compute_stockout_risks

OPEN_TRANSFER_STATUSES = {"PENDING_APPROVAL", "APPROVED", "IN_TRANSIT"}
PRIORITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def estimate_transport_days(donor: Facility, receiver: Facility) -> int:
    """Deterministically estimate inter-facility road transit days from coordinates."""
    dist_km = _haversine_km(donor.latitude, donor.longitude, receiver.latitude, receiver.longitude)
    if dist_km <= REDISTRIBUTION_CONFIG.tier1_distance_km:
        return 1
    if dist_km <= REDISTRIBUTION_CONFIG.tier2_distance_km:
        return 2
    return min(
        REDISTRIBUTION_CONFIG.max_transport_days,
        max(3, math.ceil(dist_km / REDISTRIBUTION_CONFIG.km_per_extra_day)),
    )


def _load_network_snapshots(
    db: Session,
    medicine_id: int | None = None,
    today: date | None = None,
):
    """Load forecasts, risks, expiry alerts, facilities, medicines, batches, and open proposals."""
    ref_today = today or date.today()
    precomputed = generate_forecasts_map(
        db=db,
        facility_id=None,
        medicine_id=medicine_id,
        today=ref_today,
    )
    forecasts_map, facilities, medicines = precomputed
    risks = compute_stockout_risks(
        db=db,
        facility_id=None,
        medicine_id=medicine_id,
        today=ref_today,
        precomputed_forecasts=precomputed,
    )
    expiry_alerts = evaluate_batch_expiry_alerts(
        db=db,
        facility_id=None,
        medicine_id=medicine_id,
        max_days_to_expiry=None,
        today=ref_today,
        precomputed_forecasts=precomputed,
    )

    batch_stmt = select(InventoryBatch)
    if medicine_id is not None:
        batch_stmt = batch_stmt.where(InventoryBatch.medicine_id == medicine_id)
    batches = {b.id: b for b in db.scalars(batch_stmt).all()}

    open_stmt = select(TransferProposal).where(
        TransferProposal.approval_status.in_(OPEN_TRANSFER_STATUSES)
    )
    if medicine_id is not None:
        open_stmt = open_stmt.where(TransferProposal.medicine_id == medicine_id)
    open_proposals = db.scalars(open_stmt).all()

    return (
        ref_today,
        forecasts_map,
        facilities,
        medicines,
        risks,
        expiry_alerts,
        batches,
        open_proposals,
    )


def _compute_network_overview(
    risks,
    expiry_alerts,
    medicines: dict[int, Medicine],
    batches: dict[int, InventoryBatch],
    facility_scope_id: int | None = None,
    today: date | None = None,
) -> tuple[list[ShortageFacilitySummary], list[SurplusDonorSummary]]:
    """Identify shortage receivers and surplus donors across the network."""
    ref_today = today or date.today()

    eligible_batch_counts: dict[tuple[int, int], int] = defaultdict(int)
    for alert in expiry_alerts:
        batch = batches.get(alert.batch_id)
        if batch is not None and is_batch_usable(batch, ref_today) and alert.is_transfer_eligible:
            eligible_batch_counts[(alert.facility_id, alert.medicine_id)] += 1

    shortages: list[ShortageFacilitySummary] = []
    donors: list[SurplusDonorSummary] = []

    for r in risks:
        if facility_scope_id is not None and r.facility_id != facility_scope_id:
            pass  # Donors can come from partner facilities; shortages filtered below if scoped
        med = medicines[r.medicine_id]
        if r.risk_level in ("CRITICAL", "HIGH") and (
            r.projected_shortage_quantity > 0 or r.current_usable_quantity < med.safety_stock_level
        ):
            if facility_scope_id is None or r.facility_id == facility_scope_id:
                need_qty = max(
                    r.projected_shortage_quantity,
                    max(0, med.safety_stock_level - r.current_usable_quantity - r.incoming_quantity),
                )
                if need_qty > 0:
                    shortages.append(
                        ShortageFacilitySummary(
                            facility_id=r.facility_id,
                            facility_code=r.facility_code,
                            facility_name=r.facility_name,
                            medicine_id=r.medicine_id,
                            medicine_code=r.medicine_code,
                            medicine_name=r.medicine_name,
                            unit_of_measure=r.unit_of_measure,
                            usable_stock=r.current_usable_quantity,
                            reserved_stock=r.reserved_quantity,
                            safety_stock_level=med.safety_stock_level,
                            forecast_daily_demand=r.forecast_daily_demand,
                            days_of_stock=r.days_of_stock,
                            expected_stockout_date=r.expected_stockout_date,
                            incoming_quantity=r.incoming_quantity,
                            projected_shortage_quantity=need_qty,
                            risk_level=r.risk_level,
                        )
                    )

        # Transferable quantity = Donor usable stock - Donor reserved stock - Donor safety stock
        transferable = max(0, r.current_usable_quantity - r.reserved_quantity - med.safety_stock_level)
        if transferable > 0 and r.risk_level in ("LOW", "MEDIUM"):
            donors.append(
                SurplusDonorSummary(
                    facility_id=r.facility_id,
                    facility_code=r.facility_code,
                    facility_name=r.facility_name,
                    medicine_id=r.medicine_id,
                    medicine_code=r.medicine_code,
                    medicine_name=r.medicine_name,
                    unit_of_measure=r.unit_of_measure,
                    usable_stock=r.current_usable_quantity,
                    reserved_stock=r.reserved_quantity,
                    safety_stock_level=med.safety_stock_level,
                    transferable_quantity=transferable,
                    eligible_batch_count=eligible_batch_counts.get((r.facility_id, r.medicine_id), 0),
                )
            )

    shortages.sort(
        key=lambda s: (
            RISK_PRIORITY[s.risk_level],
            s.days_of_stock if s.days_of_stock is not None else float("inf"),
            -s.projected_shortage_quantity,
        )
    )
    donors.sort(key=lambda d: (-d.transferable_quantity, d.facility_id, d.medicine_id))
    return shortages, donors


def _serialize_proposal(
    proposal: TransferProposal,
    risk_by_pair: dict[tuple[int, int], object] | None = None,
) -> RedistributionProposalRead:
    """Serialize a TransferProposal ORM row with batch, lifecycle, and risk context."""
    rejected_alts: list[RejectedDonorAlternative] = []
    if proposal.rejection_reasons_json:
        try:
            raw_list = json.loads(proposal.rejection_reasons_json)
            rejected_alts = [RejectedDonorAlternative(**item) for item in raw_list]
        except (ValueError, TypeError):
            rejected_alts = []

    latest_history = None
    if proposal.transfer_history_entries:
        latest_history = sorted(proposal.transfer_history_entries, key=lambda h: h.id)[-1]

    med = proposal.medicine
    src = proposal.source_facility
    dst = proposal.destination_facility
    batch = proposal.batch
    pair_risk = risk_by_pair.get((proposal.destination_facility_id, proposal.medicine_id)) if risk_by_pair else None

    receiver_demand = pair_risk.forecast_daily_demand if pair_risk is not None else 0.0
    shortage_date = pair_risk.expected_stockout_date if pair_risk is not None else None
    risk_level = pair_risk.risk_level if pair_risk is not None else proposal.priority

    donor_before = (
        proposal.donor_stock_before
        if proposal.donor_stock_before is not None
        else (batch.available_quantity if batch else 0)
    )
    donor_after = (
        proposal.donor_stock_after
        if proposal.donor_stock_after is not None
        else max(0, donor_before - proposal.proposed_quantity)
    )
    recv_before = proposal.receiver_stock_before if proposal.receiver_stock_before is not None else 0
    recv_after = (
        proposal.receiver_stock_after
        if proposal.receiver_stock_after is not None
        else recv_before + proposal.proposed_quantity
    )

    eligibility_status = (
        "REJECTED"
        if proposal.approval_status in {"REJECTED", "CANCELLED"}
        else "ELIGIBLE"
    )

    return RedistributionProposalRead(
        id=proposal.id,
        donor_facility_id=proposal.source_facility_id,
        donor_facility_code=src.facility_code,
        donor_facility_name=src.facility_name,
        receiver_facility_id=proposal.destination_facility_id,
        receiver_facility_code=dst.facility_code,
        receiver_facility_name=dst.facility_name,
        medicine_id=proposal.medicine_id,
        medicine_code=med.medicine_code,
        medicine_name=med.medicine_name,
        unit_of_measure=med.unit_of_measure,
        batch_id=proposal.batch_id,
        batch_number=batch.batch_number if batch else None,
        batch_expiry_date=batch.expiry_date if batch else None,
        recommended_quantity=proposal.proposed_quantity,
        donor_stock_before=donor_before,
        donor_stock_after=donor_after,
        donor_safety_stock=med.safety_stock_level,
        receiver_stock_before=recv_before,
        receiver_stock_after=recv_after,
        receiver_forecast_daily_demand=receiver_demand,
        expected_shortage_date=shortage_date,
        transport_duration_days=proposal.transport_duration_days,
        estimated_arrival_date=proposal.estimated_arrival_date,
        expiry_suitability=proposal.expiry_suitability or "Validated",
        priority=proposal.priority,
        risk_level=risk_level,
        eligibility_status=eligibility_status,
        approval_status=proposal.approval_status,
        reason=proposal.recommendation_reason,
        rejected_alternatives=rejected_alts,
        created_at=proposal.created_at,
        approved_at=proposal.approved_at,
        dispatch_date=latest_history.dispatch_date if latest_history else None,
        received_date=latest_history.received_date if latest_history else None,
        dispatched_quantity=latest_history.dispatched_quantity if latest_history else None,
        received_quantity=latest_history.received_quantity if latest_history else None,
    )


def _proposal_query():
    return select(TransferProposal).options(
        joinedload(TransferProposal.source_facility),
        joinedload(TransferProposal.destination_facility),
        joinedload(TransferProposal.medicine),
        joinedload(TransferProposal.batch),
        joinedload(TransferProposal.transfer_history_entries),
    )


def _filter_proposals_for_scope(
    proposals: list[TransferProposal],
    facility_scope_id: int | None,
    medicine_id: int | None,
    status_filter: str | None,
    priority_filter: str | None,
) -> list[TransferProposal]:
    filtered = proposals
    if facility_scope_id is not None:
        filtered = [
            p
            for p in filtered
            if p.source_facility_id == facility_scope_id
            or p.destination_facility_id == facility_scope_id
        ]
    if medicine_id is not None:
        filtered = [p for p in filtered if p.medicine_id == medicine_id]
    if status_filter:
        filtered = [p for p in filtered if p.approval_status == status_filter]
    if priority_filter:
        filtered = [p for p in filtered if p.priority == priority_filter]
    return filtered


def list_redistribution_recommendations(
    db: Session,
    facility_scope_id: int | None = None,
    medicine_id: int | None = None,
    status_filter: str | None = None,
    priority_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
    today: date | None = None,
) -> RedistributionListResponse:
    """List persisted redistribution recommendations alongside live shortage & donor context."""
    (
        ref_today,
        _forecasts_map,
        _facilities,
        medicines,
        risks,
        expiry_alerts,
        batches,
        _open_proposals,
    ) = _load_network_snapshots(db=db, medicine_id=medicine_id, today=today)

    risk_by_pair = {(r.facility_id, r.medicine_id): r for r in risks}
    shortages, donors = _compute_network_overview(
        risks=risks,
        expiry_alerts=expiry_alerts,
        medicines=medicines,
        batches=batches,
        facility_scope_id=facility_scope_id,
        today=ref_today,
    )

    stmt = _proposal_query().order_by(TransferProposal.id.desc())
    proposals = db.scalars(stmt).unique().all()
    filtered = _filter_proposals_for_scope(
        proposals, facility_scope_id, medicine_id, status_filter, priority_filter
    )
    filtered.sort(
        key=lambda p: (
            0 if p.approval_status == "PENDING_APPROVAL" else 1,
            PRIORITY_ORDER.get(p.priority, 9),
            -p.id,
        )
    )

    serialized = [_serialize_proposal(p, risk_by_pair) for p in filtered]
    return RedistributionListResponse(
        items=serialized[offset : offset + limit],
        total=len(serialized),
        limit=limit,
        offset=offset,
        shortage_facilities=shortages,
        surplus_donors=donors,
        rejected_recommendations=[],
    )


def get_recommendation_or_404(
    db: Session,
    proposal_id: int,
    current_user: User,
    today: date | None = None,
) -> RedistributionProposalRead:
    """Fetch a single redistribution proposal enforcing facility-level authorization."""
    proposal = db.scalar(_proposal_query().where(TransferProposal.id == proposal_id))
    if proposal is None:
        raise NotFoundError("TransferProposal", proposal_id)

    if current_user.role != "Admin":
        if current_user.facility_id is None or current_user.facility_id not in (
            proposal.source_facility_id,
            proposal.destination_facility_id,
        ):
            raise ForbiddenError(
                f"User is not authorized to view transfer proposal ID {proposal_id}."
            )

    risks = compute_stockout_risks(
        db=db,
        facility_id=proposal.destination_facility_id,
        medicine_id=proposal.medicine_id,
        today=today or date.today(),
    )
    risk_by_pair = {(r.facility_id, r.medicine_id): r for r in risks}
    return _serialize_proposal(proposal, risk_by_pair)


def generate_redistribution_recommendations(
    db: Session,
    current_user: User,
    facility_scope_id: int | None = None,
    medicine_id: int | None = None,
    today: date | None = None,
) -> RedistributionGenerateResponse:
    """Safely compute and persist PENDING_APPROVAL redistribution proposals without altering stock."""
    (
        ref_today,
        _forecasts_map,
        facilities,
        medicines,
        risks,
        expiry_alerts,
        batches,
        open_proposals,
    ) = _load_network_snapshots(db=db, medicine_id=medicine_id, today=today)

    risk_by_pair = {(r.facility_id, r.medicine_id): r for r in risks}
    shortages, donors = _compute_network_overview(
        risks=risks,
        expiry_alerts=expiry_alerts,
        medicines=medicines,
        batches=batches,
        facility_scope_id=facility_scope_id,
        today=ref_today,
    )

    # Track open (donor, receiver, medicine) tuples and already-committed batch units
    existing_open_pairs: set[tuple[int, int, int]] = set()
    committed_batch_qty: dict[int, int] = defaultdict(int)
    for op in open_proposals:
        existing_open_pairs.add((op.source_facility_id, op.destination_facility_id, op.medicine_id))
        if op.batch_id is not None and op.approval_status in {"PENDING_APPROVAL", "APPROVED"}:
            committed_batch_qty[op.batch_id] += op.proposed_quantity

    # Group batches per (facility, medicine) sorted FEFO
    batches_by_pair: dict[tuple[int, int], list[InventoryBatch]] = defaultdict(list)
    for b in batches.values():
        batches_by_pair[(b.facility_id, b.medicine_id)].append(b)
    for pair_list in batches_by_pair.values():
        pair_list.sort(key=lambda b: (b.expiry_date, b.id))

    donor_remaining_pool: dict[tuple[int, int], int] = {
        (d.facility_id, d.medicine_id): d.transferable_quantity for d in donors
    }

    created_proposals: list[TransferProposal] = []
    all_rejected: list[RejectedDonorAlternative] = []
    skipped_duplicates = 0

    for shortage in shortages:
        med = medicines[shortage.medicine_id]
        receiver_fac = facilities[shortage.facility_id]
        receiver_risk = risk_by_pair[(shortage.facility_id, shortage.medicine_id)]
        need_remaining = shortage.projected_shortage_quantity
        if need_remaining <= 0:
            continue

        candidate_donors = [
            d
            for d in donors
            if d.medicine_id == shortage.medicine_id
            and d.facility_id != shortage.facility_id
            and donor_remaining_pool.get((d.facility_id, d.medicine_id), 0) > 0
        ]

        # Also inspect non-surplus facilities holding batches of this medicine so rejected reasons are captured
        rejected_for_receiver: list[RejectedDonorAlternative] = []
        for fac_id, fac in facilities.items():
            if fac_id == shortage.facility_id:
                continue
            pair_batches = batches_by_pair.get((fac_id, shortage.medicine_id), [])
            if not pair_batches:
                continue
            pair_risk = risk_by_pair.get((fac_id, shortage.medicine_id))
            if pair_risk is None:
                continue
            transferable = donor_remaining_pool.get((fac_id, shortage.medicine_id), 0)
            if transferable <= 0 and not any(d.facility_id == fac_id for d in candidate_donors):
                rejected_for_receiver.append(
                    RejectedDonorAlternative(
                        donor_facility_id=fac_id,
                        donor_facility_code=fac.facility_code,
                        donor_facility_name=fac.facility_name,
                        receiver_facility_id=receiver_fac.id,
                        receiver_facility_code=receiver_fac.facility_code,
                        medicine_id=med.id,
                        medicine_code=med.medicine_code,
                        rejection_reason=(
                            f"Insufficient transferable stock ({pair_risk.current_usable_quantity} usable - "
                            f"{pair_risk.reserved_quantity} reserved - {med.safety_stock_level} safety <= 0)."
                        ),
                    )
                )

        # Sort candidate donors by fastest arrival then largest surplus
        candidate_donors.sort(
            key=lambda d: (
                estimate_transport_days(facilities[d.facility_id], receiver_fac),
                -donor_remaining_pool.get((d.facility_id, d.medicine_id), 0),
                d.facility_id,
            )
        )

        for donor in candidate_donors:
            if need_remaining <= 0:
                break

            # Cross-facility permission guard for scoped non-admin users
            if current_user.role != "Admin" and current_user.facility_id not in (
                donor.facility_id,
                receiver_fac.id,
            ):
                rejected_for_receiver.append(
                    RejectedDonorAlternative(
                        donor_facility_id=donor.facility_id,
                        donor_facility_code=donor.facility_code,
                        donor_facility_name=donor.facility_name,
                        receiver_facility_id=receiver_fac.id,
                        receiver_facility_code=receiver_fac.facility_code,
                        medicine_id=med.id,
                        medicine_code=med.medicine_code,
                        rejection_reason="Cross-facility transfer outside user's authorized facility scope.",
                    )
                )
                continue

            if (donor.facility_id, receiver_fac.id, med.id) in existing_open_pairs:
                skipped_duplicates += 1
                continue

            donor_fac = facilities[donor.facility_id]
            transport_days = estimate_transport_days(donor_fac, receiver_fac)
            est_arrival = ref_today + timedelta(days=transport_days)

            # Safety Check 7: Arrival must not exceed receiver's relevant shortage date
            if receiver_risk.current_usable_quantity > 0 and receiver_risk.expected_stockout_date is not None:
                if est_arrival > receiver_risk.expected_stockout_date:
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            rejection_reason=(
                                f"Estimated arrival ({est_arrival.isoformat()}, {transport_days}d transit) "
                                f"is after receiver projected stockout ({receiver_risk.expected_stockout_date.isoformat()})."
                            ),
                        )
                    )
                    continue
            elif receiver_risk.current_usable_quantity == 0:
                if est_arrival > ref_today + timedelta(days=med.standard_supplier_lead_time):
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            rejection_reason=(
                                f"Estimated arrival ({est_arrival.isoformat()}, {transport_days}d transit) "
                                f"exceeds standard lead time ({med.standard_supplier_lead_time}d) for stocked-out receiver."
                            ),
                        )
                    )
                    continue

            donor_pool_avail = donor_remaining_pool.get((donor.facility_id, med.id), 0)
            if donor_pool_avail <= 0:
                continue

            donor_batches = batches_by_pair.get((donor.facility_id, med.id), [])
            chosen_batch: InventoryBatch | None = None
            chosen_qty = 0
            shelf_life_days = 0

            for batch in donor_batches:
                if not is_batch_usable(batch, ref_today):
                    reason = (
                        "Batch is expired."
                        if batch.expiry_date < ref_today or batch.batch_status == "EXPIRED"
                        else f"Batch status '{batch.batch_status}' is excluded from redistribution."
                        if batch.batch_status in UNUSABLE_BATCH_STATUSES
                        else "Batch has no available quantity."
                    )
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            batch_number=batch.batch_number,
                            rejection_reason=reason,
                        )
                    )
                    continue

                uncommitted_batch_qty = max(
                    0, batch.available_quantity - committed_batch_qty.get(batch.id, 0)
                )
                if uncommitted_batch_qty <= 0:
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            batch_number=batch.batch_number,
                            rejection_reason="Batch available quantity is already committed to open transfers.",
                        )
                    )
                    continue

                days_after_arrival = (batch.expiry_date - est_arrival).days
                if days_after_arrival < REDISTRIBUTION_CONFIG.min_post_arrival_shelf_life_days:
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            batch_number=batch.batch_number,
                            rejection_reason=(
                                f"Insufficient shelf life after transit ({days_after_arrival}d remaining on arrival; "
                                f"minimum {REDISTRIBUTION_CONFIG.min_post_arrival_shelf_life_days}d required)."
                            ),
                        )
                    )
                    continue

                max_consumable = (
                    int(math.floor(receiver_risk.forecast_daily_demand * days_after_arrival))
                    if receiver_risk.forecast_daily_demand > 0
                    else uncommitted_batch_qty
                )
                if max_consumable <= 0:
                    rejected_for_receiver.append(
                        RejectedDonorAlternative(
                            donor_facility_id=donor.facility_id,
                            donor_facility_code=donor.facility_code,
                            donor_facility_name=donor.facility_name,
                            receiver_facility_id=receiver_fac.id,
                            receiver_facility_code=receiver_fac.facility_code,
                            medicine_id=med.id,
                            medicine_code=med.medicine_code,
                            batch_number=batch.batch_number,
                            rejection_reason="Batch would expire before receiver can consume a single unit.",
                        )
                    )
                    continue

                qty = min(uncommitted_batch_qty, donor_pool_avail, need_remaining, max_consumable)
                if qty > 0:
                    chosen_batch = batch
                    chosen_qty = qty
                    shelf_life_days = days_after_arrival
                    break

            if chosen_batch is None or chosen_qty <= 0:
                continue

            donor_before = donor.usable_stock
            donor_after = donor_before - chosen_qty
            recv_before = receiver_risk.current_usable_quantity
            recv_after = recv_before + chosen_qty

            reason_text = (
                f"{receiver_fac.facility_name} is at {receiver_risk.risk_level} stockout risk "
                f"({recv_before} usable vs {receiver_risk.forecast_daily_demand:.2f}/day demand, "
                f"shortage {shortage.projected_shortage_quantity}). "
                f"{donor_fac.facility_name} holds {donor_before} usable units (reserved={donor.reserved_stock}, "
                f"safety={med.safety_stock_level}, transferable={donor.transferable_quantity}). "
                f"Transferring {chosen_qty} {med.unit_of_measure} from FEFO batch {chosen_batch.batch_number} "
                f"preserves donor safety stock ({donor_after} remaining >= {med.safety_stock_level}) "
                f"and arrives in {transport_days}d ({est_arrival.isoformat()}) with {shelf_life_days}d shelf life."
            )

            proposal = TransferProposal(
                source_facility_id=donor_fac.id,
                destination_facility_id=receiver_fac.id,
                medicine_id=med.id,
                batch_id=chosen_batch.id,
                proposed_quantity=chosen_qty,
                transport_duration_days=transport_days,
                estimated_arrival_date=est_arrival,
                recommendation_reason=reason_text,
                priority=receiver_risk.risk_level,
                approval_status="PENDING_APPROVAL",
                donor_stock_before=donor_before,
                donor_stock_after=donor_after,
                receiver_stock_before=recv_before,
                receiver_stock_after=recv_after,
                expiry_suitability=f"Suitable ({shelf_life_days} days remaining after {transport_days}-day arrival)",
                rejection_reasons_json=json.dumps([r.model_dump() for r in rejected_for_receiver]),
                approved_at=None,
            )
            db.add(proposal)
            db.flush()

            db.add(
                AuditLog(
                    user_id=current_user.id,
                    facility_id=receiver_fac.id,
                    action="GENERATE_REDISTRIBUTION",
                    entity_type="TransferProposal",
                    entity_id=proposal.id,
                    previous_value=None,
                    new_value=json.dumps(
                        {
                            "source_facility_id": donor_fac.id,
                            "destination_facility_id": receiver_fac.id,
                            "medicine_id": med.id,
                            "batch_id": chosen_batch.id,
                            "proposed_quantity": chosen_qty,
                            "approval_status": "PENDING_APPROVAL",
                        }
                    ),
                )
            )

            existing_open_pairs.add((donor_fac.id, receiver_fac.id, med.id))
            committed_batch_qty[chosen_batch.id] += chosen_qty
            donor_remaining_pool[(donor_fac.id, med.id)] = donor_pool_avail - chosen_qty
            need_remaining -= chosen_qty
            created_proposals.append(proposal)

        all_rejected.extend(rejected_for_receiver)

    db.commit()

    created_ids = [p.id for p in created_proposals]
    loaded_created: list[TransferProposal] = []
    if created_ids:
        loaded_created = (
            db.scalars(_proposal_query().where(TransferProposal.id.in_(created_ids)))
            .unique()
            .all()
        )
    serialized = [_serialize_proposal(p, risk_by_pair) for p in loaded_created]

    return RedistributionGenerateResponse(
        generated_count=len(serialized),
        skipped_duplicate_count=skipped_duplicates,
        rejected_count=len(all_rejected),
        items=serialized,
        shortage_facilities=shortages,
        surplus_donors=donors,
        rejected_recommendations=all_rejected,
    )


def list_transfers(
    db: Session,
    facility_scope_id: int | None = None,
    medicine_id: int | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> RedistributionListResponse:
    """List transfer proposals with lifecycle tracking timestamps."""
    proposals = db.scalars(_proposal_query().order_by(TransferProposal.id.desc())).unique().all()
    filtered = _filter_proposals_for_scope(
        proposals, facility_scope_id, medicine_id, status_filter, None
    )
    serialized = [_serialize_proposal(p) for p in filtered]
    return RedistributionListResponse(
        items=serialized[offset : offset + limit],
        total=len(serialized),
        limit=limit,
        offset=offset,
    )


def _assert_transfer_actor_permission(
    current_user: User,
    proposal: TransferProposal,
    required_side: str,
) -> None:
    """Enforce role and facility-level permissions on transfer lifecycle transitions."""
    if current_user.role not in ("Admin", "Inventory Manager"):
        raise ForbiddenError(
            f"Role '{current_user.role}' is not permitted to perform transfer lifecycle actions."
        )
    if current_user.role == "Admin":
        return

    if required_side == "source":
        if current_user.facility_id != proposal.source_facility_id:
            raise ForbiddenError(
                f"User is not authorized to act for donor facility ID {proposal.source_facility_id}."
            )
    elif required_side == "destination":
        if current_user.facility_id != proposal.destination_facility_id:
            raise ForbiddenError(
                f"User is not authorized to receive transfer for destination facility ID {proposal.destination_facility_id}."
            )


def _get_proposal_or_404(db: Session, transfer_id: int) -> TransferProposal:
    proposal = db.scalar(_proposal_query().where(TransferProposal.id == transfer_id))
    if proposal is None:
        raise NotFoundError("TransferProposal", transfer_id)
    return proposal


def approve_transfer(
    db: Session,
    transfer_id: int,
    current_user: User,
    notes: str | None = None,
    today: date | None = None,
) -> RedistributionProposalRead:
    """Approve a PENDING_APPROVAL transfer and atomically reserve donor batch stock."""
    ref_today = today or date.today()
    proposal = _get_proposal_or_404(db, transfer_id)
    _assert_transfer_actor_permission(current_user, proposal, required_side="source")

    if proposal.approval_status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Transfer ID {transfer_id} cannot be approved from status '{proposal.approval_status}'."
        )
    if proposal.batch_id is None:
        raise AppError(
            message=f"Transfer ID {transfer_id} does not reference a valid donor inventory batch.",
            status_code=400,
            code="INVALID_TRANSFER_BATCH",
        )

    now_utc = datetime.now(timezone.utc)
    qty = proposal.proposed_quantity

    try:
        # 1. Atomic status lock: only ONE concurrent caller can transition PENDING_APPROVAL -> APPROVED
        lock_res = db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.id == transfer_id,
                TransferProposal.approval_status == "PENDING_APPROVAL",
            )
            .values(approval_status="APPROVED", approved_at=now_utc)
        )
        if lock_res.rowcount != 1:
            db.rollback()
            raise ConflictError(
                f"Transfer ID {transfer_id} was already processed concurrently."
            )

        # 2. Re-validate donor batch usability & expiry, then atomically reserve stock
        batch = db.get(InventoryBatch, proposal.batch_id)
        if batch is None or not is_batch_usable(batch, ref_today):
            db.rollback()
            raise ConflictError(
                f"Donor batch ID {proposal.batch_id} is expired, restricted, or unavailable."
            )

        reserve_res = db.execute(
            update(InventoryBatch)
            .where(
                InventoryBatch.id == proposal.batch_id,
                InventoryBatch.available_quantity >= qty,
                InventoryBatch.expiry_date >= ref_today,
                InventoryBatch.batch_status.notin_(UNUSABLE_BATCH_STATUSES),
            )
            .values(
                available_quantity=InventoryBatch.available_quantity - qty,
                reserved_quantity=InventoryBatch.reserved_quantity + qty,
                updated_at=now_utc,
            )
        )
        if reserve_res.rowcount != 1:
            db.rollback()
            raise ConflictError(
                f"Insufficient available stock in batch '{batch.batch_number}' to approve {qty} units."
            )

        # 3. Verify remaining donor usable stock still covers pre-existing reserved stock + safety stock
        med = db.get(Medicine, proposal.medicine_id)
        donor_batches = db.scalars(
            select(InventoryBatch).where(
                InventoryBatch.facility_id == proposal.source_facility_id,
                InventoryBatch.medicine_id == proposal.medicine_id,
            )
        ).all()
        remaining_donor_usable = sum(
            b.available_quantity for b in donor_batches if is_batch_usable(b, ref_today)
        )
        total_reserved_after = sum(
            b.reserved_quantity
            for b in donor_batches
            if b.expiry_date >= ref_today and b.batch_status not in {"EXPIRED", "DEPLETED", "DISPOSED"}
        )
        pre_existing_reserved = max(0, total_reserved_after - qty)
        if med is not None and remaining_donor_usable < (pre_existing_reserved + med.safety_stock_level):
            db.rollback()
            raise ConflictError(
                f"Approval rejected: remaining donor usable stock ({remaining_donor_usable}) "
                f"would fall below pre-existing reserved ({pre_existing_reserved}) + safety stock ({med.safety_stock_level})."
            )

        db.add(
            AuditLog(
                user_id=current_user.id,
                facility_id=proposal.source_facility_id,
                action="APPROVE_TRANSFER",
                entity_type="TransferProposal",
                entity_id=proposal.id,
                previous_value=json.dumps({"approval_status": "PENDING_APPROVAL"}),
                new_value=json.dumps(
                    {
                        "approval_status": "APPROVED",
                        "batch_id": proposal.batch_id,
                        "reserved_quantity_added": qty,
                        "notes": notes,
                    }
                ),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.expire_all()
    refreshed = _get_proposal_or_404(db, transfer_id)
    return _serialize_proposal(refreshed)


def reject_transfer(
    db: Session,
    transfer_id: int,
    current_user: User,
    notes: str | None = None,
) -> RedistributionProposalRead:
    """Reject a PENDING_APPROVAL transfer proposal without modifying inventory."""
    proposal = _get_proposal_or_404(db, transfer_id)
    _assert_transfer_actor_permission(current_user, proposal, required_side="source")

    if proposal.approval_status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Transfer ID {transfer_id} cannot be rejected from status '{proposal.approval_status}'."
        )

    res = db.execute(
        update(TransferProposal)
        .where(
            TransferProposal.id == transfer_id,
            TransferProposal.approval_status == "PENDING_APPROVAL",
        )
        .values(approval_status="REJECTED")
    )
    if res.rowcount != 1:
        db.rollback()
        raise ConflictError(f"Transfer ID {transfer_id} was already processed concurrently.")

    db.add(
        AuditLog(
            user_id=current_user.id,
            facility_id=proposal.source_facility_id,
            action="REJECT_TRANSFER",
            entity_type="TransferProposal",
            entity_id=proposal.id,
            previous_value=json.dumps({"approval_status": "PENDING_APPROVAL"}),
            new_value=json.dumps({"approval_status": "REJECTED", "notes": notes}),
        )
    )
    db.commit()
    db.expire_all()
    return _serialize_proposal(_get_proposal_or_404(db, transfer_id))


def cancel_transfer(
    db: Session,
    transfer_id: int,
    current_user: User,
    notes: str | None = None,
) -> RedistributionProposalRead:
    """Cancel a PENDING_APPROVAL or APPROVED transfer, releasing any reserved stock."""
    proposal = _get_proposal_or_404(db, transfer_id)
    _assert_transfer_actor_permission(current_user, proposal, required_side="source")

    if proposal.approval_status not in ("PENDING_APPROVAL", "APPROVED"):
        raise ConflictError(
            f"Transfer ID {transfer_id} cannot be cancelled from status '{proposal.approval_status}'."
        )

    previous_status = proposal.approval_status
    qty = proposal.proposed_quantity
    now_utc = datetime.now(timezone.utc)

    try:
        res = db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.id == transfer_id,
                TransferProposal.approval_status == previous_status,
            )
            .values(approval_status="CANCELLED")
        )
        if res.rowcount != 1:
            db.rollback()
            raise ConflictError(f"Transfer ID {transfer_id} was already modified concurrently.")

        if previous_status == "APPROVED" and proposal.batch_id is not None:
            release_res = db.execute(
                update(InventoryBatch)
                .where(
                    InventoryBatch.id == proposal.batch_id,
                    InventoryBatch.reserved_quantity >= qty,
                )
                .values(
                    available_quantity=InventoryBatch.available_quantity + qty,
                    reserved_quantity=InventoryBatch.reserved_quantity - qty,
                    updated_at=now_utc,
                )
            )
            if release_res.rowcount != 1:
                db.rollback()
                raise ConflictError(
                    f"Unable to release reserved stock on batch ID {proposal.batch_id}."
                )

        db.add(
            AuditLog(
                user_id=current_user.id,
                facility_id=proposal.source_facility_id,
                action="CANCEL_TRANSFER",
                entity_type="TransferProposal",
                entity_id=proposal.id,
                previous_value=json.dumps({"approval_status": previous_status}),
                new_value=json.dumps({"approval_status": "CANCELLED", "notes": notes}),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.expire_all()
    return _serialize_proposal(_get_proposal_or_404(db, transfer_id))


def dispatch_transfer(
    db: Session,
    transfer_id: int,
    current_user: User,
    notes: str | None = None,
    today: date | None = None,
) -> RedistributionProposalRead:
    """Dispatch an APPROVED transfer, deducting donor reserved stock and logging TransferHistory."""
    ref_today = today or date.today()
    proposal = _get_proposal_or_404(db, transfer_id)
    _assert_transfer_actor_permission(current_user, proposal, required_side="source")

    if proposal.approval_status != "APPROVED":
        raise ConflictError(
            f"Transfer ID {transfer_id} must be APPROVED before dispatch (current: '{proposal.approval_status}')."
        )
    if proposal.batch_id is None:
        raise AppError(
            message=f"Transfer ID {transfer_id} does not reference a valid donor inventory batch.",
            status_code=400,
            code="INVALID_TRANSFER_BATCH",
        )

    now_utc = datetime.now(timezone.utc)
    qty = proposal.proposed_quantity

    try:
        lock_res = db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.id == transfer_id,
                TransferProposal.approval_status == "APPROVED",
            )
            .values(approval_status="IN_TRANSIT")
        )
        if lock_res.rowcount != 1:
            db.rollback()
            raise ConflictError(f"Transfer ID {transfer_id} was already dispatched or modified.")

        deduct_res = db.execute(
            update(InventoryBatch)
            .where(
                InventoryBatch.id == proposal.batch_id,
                InventoryBatch.reserved_quantity >= qty,
            )
            .values(
                reserved_quantity=InventoryBatch.reserved_quantity - qty,
                updated_at=now_utc,
            )
        )
        if deduct_res.rowcount != 1:
            db.rollback()
            raise ConflictError(
                f"Reserved quantity in batch ID {proposal.batch_id} is insufficient for dispatch."
            )

        batch = db.get(InventoryBatch, proposal.batch_id)
        if batch is not None and batch.available_quantity == 0 and batch.reserved_quantity == 0:
            batch.batch_status = "DEPLETED"

        db.add(
            TransferHistory(
                proposal_id=proposal.id,
                dispatched_quantity=qty,
                received_quantity=0,
                dispatch_date=ref_today,
                received_date=None,
                transfer_status="IN_TRANSIT",
            )
        )
        db.add(
            AuditLog(
                user_id=current_user.id,
                facility_id=proposal.source_facility_id,
                action="DISPATCH_TRANSFER",
                entity_type="TransferProposal",
                entity_id=proposal.id,
                previous_value=json.dumps({"approval_status": "APPROVED"}),
                new_value=json.dumps(
                    {
                        "approval_status": "IN_TRANSIT",
                        "dispatched_quantity": qty,
                        "dispatch_date": ref_today.isoformat(),
                        "notes": notes,
                    }
                ),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.expire_all()
    return _serialize_proposal(_get_proposal_or_404(db, transfer_id))


def receive_transfer(
    db: Session,
    transfer_id: int,
    current_user: User,
    notes: str | None = None,
    today: date | None = None,
) -> RedistributionProposalRead:
    """Receive an IN_TRANSIT transfer at the destination facility and credit inventory atomically."""
    ref_today = today or date.today()
    proposal = _get_proposal_or_404(db, transfer_id)
    _assert_transfer_actor_permission(current_user, proposal, required_side="destination")

    if proposal.approval_status != "IN_TRANSIT":
        raise ConflictError(
            f"Transfer ID {transfer_id} must be IN_TRANSIT before receiving (current: '{proposal.approval_status}')."
        )
    if proposal.batch_id is None:
        raise AppError(
            message=f"Transfer ID {transfer_id} does not reference a source batch.",
            status_code=400,
            code="INVALID_TRANSFER_BATCH",
        )

    qty = proposal.proposed_quantity
    try:
        lock_res = db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.id == transfer_id,
                TransferProposal.approval_status == "IN_TRANSIT",
            )
            .values(approval_status="RECEIVED")
        )
        if lock_res.rowcount != 1:
            db.rollback()
            raise ConflictError(
                f"Transfer ID {transfer_id} was already received or modified concurrently."
            )

        donor_batch = db.get(InventoryBatch, proposal.batch_id)
        med = db.get(Medicine, proposal.medicine_id)
        if donor_batch is None or med is None:
            db.rollback()
            raise NotFoundError("InventoryBatch", proposal.batch_id)

        dest_batch_number = f"{donor_batch.batch_number}-TRF-{proposal.id}"
        dest_location = (
            "Cold Room C1 (2-8C)" if med.requires_cold_chain else "Main Vault A1"
        )
        dest_batch = InventoryBatch(
            facility_id=proposal.destination_facility_id,
            medicine_id=proposal.medicine_id,
            batch_number=dest_batch_number,
            manufacturing_date=donor_batch.manufacturing_date,
            expiry_date=donor_batch.expiry_date,
            received_date=max(ref_today, donor_batch.manufacturing_date),
            initial_quantity=qty,
            available_quantity=qty,
            reserved_quantity=0,
            unit_cost=donor_batch.unit_cost,
            storage_location=dest_location,
            batch_status="ACTIVE" if donor_batch.expiry_date >= ref_today else "EXPIRED",
        )
        db.add(dest_batch)
        db.flush()

        history = db.scalar(
            select(TransferHistory)
            .where(TransferHistory.proposal_id == proposal.id)
            .order_by(TransferHistory.id.desc())
        )
        if history is not None:
            history.received_quantity = qty
            history.received_date = ref_today
            history.transfer_status = "RECEIVED"
        else:
            db.add(
                TransferHistory(
                    proposal_id=proposal.id,
                    dispatched_quantity=qty,
                    received_quantity=qty,
                    dispatch_date=ref_today,
                    received_date=ref_today,
                    transfer_status="RECEIVED",
                )
            )

        db.add(
            AuditLog(
                user_id=current_user.id,
                facility_id=proposal.destination_facility_id,
                action="RECEIVE_TRANSFER",
                entity_type="TransferProposal",
                entity_id=proposal.id,
                previous_value=json.dumps({"approval_status": "IN_TRANSIT"}),
                new_value=json.dumps(
                    {
                        "approval_status": "RECEIVED",
                        "destination_batch_id": dest_batch.id,
                        "destination_batch_number": dest_batch.batch_number,
                        "received_quantity": qty,
                        "received_date": ref_today.isoformat(),
                        "notes": notes,
                    }
                ),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.expire_all()
    return _serialize_proposal(_get_proposal_or_404(db, transfer_id))
