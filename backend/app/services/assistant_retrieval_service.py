"""Controlled, permission-checked retrieval layer for MediSync Intelligence Assistant.

All functions reuse existing MediSync services and ORM queries, enforce JWT user
authentication and facility-level RBAC, bound result sizes, and return compact
structured dictionaries paired with verified AssistantSourceReference entries.
"""

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import assert_facility_access, resolve_facility_scope
from app.core.exceptions import NotFoundError
from app.models import Facility, TransferProposal, User
from app.schemas.assistant import AssistantContentType, AssistantSourceReference
from app.services.analytics_summary_service import get_analytics_summary
from app.services.expiry_service import list_expiry_alerts
from app.services.forecasting_service import list_forecasts
from app.services.inventory_service import (
    get_inventory_summary as _core_get_inventory_summary,
    list_incoming_shipments,
)
from app.services.notification_service import list_notifications
from app.services.procurement_service import (
    get_procurement_recommendation_or_404,
    get_procurement_summary,
    list_procurement_recommendations,
)
from app.services.redistribution_service import (
    get_recommendation_or_404 as get_redistribution_recommendation_or_404,
    list_redistribution_recommendations,
)
from app.services.risk_service import ACTIVE_INCOMING_SHIPMENT_STATUSES, list_facility_stockout_risks


def _scope_note(db: Session, scoped_facility_id: int | None) -> str:
    if scoped_facility_id is None:
        return "Network-wide (all active facilities)"
    fac = db.get(Facility, scoped_facility_id)
    if fac is None:
        raise NotFoundError("Facility", scoped_facility_id)
    return f"{fac.facility_name} ({fac.facility_code})"


def get_inventory_summary(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
) -> dict:
    """Retrieve facility-scoped inventory KPIs without exposing unrelated facilities."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    summary = _core_get_inventory_summary(db, facility_id=scoped_fid)

    # Ensure pending procurement & transfer counts are strictly facility-scoped for non-Admin users
    if scoped_fid is not None:
        proc_sum = get_procurement_summary(db, facility_id=scoped_fid)
        pending_proc = proc_sum.pending_count
        pending_xfer = int(
            db.scalar(
                select(func.count(TransferProposal.id)).where(
                    TransferProposal.approval_status == "PENDING_APPROVAL",
                    (TransferProposal.source_facility_id == scoped_fid)
                    | (TransferProposal.destination_facility_id == scoped_fid),
                )
            )
            or 0
        )
        fac_breakdown = [
            f.model_dump(mode="json")
            for f in summary.stock_by_facility
            if f.facility_id == scoped_fid
        ]
    else:
        pending_proc = summary.pending_procurement_recommendations
        pending_xfer = summary.pending_transfer_proposals
        fac_breakdown = [f.model_dump(mode="json") for f in summary.stock_by_facility[:10]]

    data = {
        "scope": scope_label,
        "scoped_facility_id": scoped_fid,
        "total_facilities": summary.total_facilities,
        "total_medicines": summary.total_medicines,
        "total_batches": summary.total_batches,
        "total_stock_units": summary.total_stock_units,
        "total_inventory_value": summary.total_inventory_value,
        "expired_batches": summary.expired_batches,
        "expiring_within_30_days": summary.expiring_within_30_days,
        "expiring_within_90_days": summary.expiring_within_90_days,
        "low_stock_batches": summary.low_stock_batches,
        "active_incoming_shipments": summary.active_incoming_shipments,
        "cold_chain_excursions": summary.cold_chain_excursions,
        "unread_notifications": summary.unread_notifications,
        "pending_transfer_proposals": pending_xfer,
        "pending_procurement_recommendations": pending_proc,
        "stock_by_facility": fac_breakdown,
        "stock_by_category": [c.model_dump(mode="json") for c in summary.stock_by_category[:10]],
    }
    sources = [
        AssistantSourceReference(
            source_type="INVENTORY",
            label=f"Inventory Summary ({scope_label})",
            facility_id=scoped_fid,
            summary=(
                f"{summary.total_stock_units} usable units across {summary.total_batches} batches; "
                f"{summary.low_stock_batches} low-stock batches."
            ),
        )
    ]
    return {
        "data": data,
        "sources": sources,
        "content_types": ["VERIFIED_DATA"],
        "warnings": [],
        "record_count": summary.total_batches,
    }


def get_low_stock_medicines(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    limit: int = 12,
) -> dict:
    """Retrieve facility-scoped critical, high, or below-safety-stock medicine pairs."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    capped_limit = max(1, min(limit, 20))

    risk_resp = list_facility_stockout_risks(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        limit=100,
        offset=0,
    )
    flagged = [
        item
        for item in risk_resp.items
        if item.risk_level in ("CRITICAL", "HIGH")
        or item.current_usable_quantity <= item.safety_stock_level
    ][:capped_limit]

    items_data = [
        {
            "facility_id": r.facility_id,
            "facility_code": r.facility_code,
            "facility_name": r.facility_name,
            "medicine_id": r.medicine_id,
            "medicine_code": r.medicine_code,
            "medicine_name": r.medicine_name,
            "unit_of_measure": r.unit_of_measure,
            "current_usable_quantity": r.current_usable_quantity,
            "reserved_quantity": r.reserved_quantity,
            "only_expired_stock": r.only_expired_stock,
            "safety_stock_level": r.safety_stock_level,
            "standard_supplier_lead_time": r.standard_supplier_lead_time,
            "incoming_quantity": r.incoming_quantity,
            "earliest_incoming_arrival": (
                r.earliest_incoming_arrival.isoformat() if r.earliest_incoming_arrival else None
            ),
            "has_delayed_shipment": r.has_delayed_shipment,
            "days_of_stock": r.days_of_stock,
            "risk_level": r.risk_level,
            "data_status": r.data_status,
            "explanation": r.explanation,
        }
        for r in flagged
    ]

    warnings: list[str] = []
    if any(i["data_status"] == "INSUFFICIENT_DATA" for i in items_data):
        warnings.append(
            "One or more items have insufficient consumption history for reliable stockout projection."
        )

    sources = [
        AssistantSourceReference(
            source_type="INVENTORY",
            label=f"{r['medicine_name']} @ {r['facility_code']}",
            facility_id=r["facility_id"],
            facility_code=r["facility_code"],
            medicine_id=r["medicine_id"],
            medicine_code=r["medicine_code"],
            summary=(
                f"Usable={r['current_usable_quantity']} {r['unit_of_measure']}, "
                f"Safety={r['safety_stock_level']}, Risk={r['risk_level']}"
            ),
        )
        for r in items_data[:6]
    ]
    if not sources:
        sources.append(
            AssistantSourceReference(
                source_type="INVENTORY",
                label=f"Low-Stock Check ({scope_label})",
                facility_id=scoped_fid,
                summary="No critical, high-risk, or below-safety-stock items found.",
            )
        )

    content_types: list[AssistantContentType] = ["VERIFIED_DATA"]
    if items_data:
        content_types.append("FORECAST")

    return {
        "data": {
            "scope": scope_label,
            "analysis_date": risk_resp.analysis_date.isoformat(),
            "critical_count": risk_resp.critical_count,
            "high_count": risk_resp.high_count,
            "items": items_data,
        },
        "sources": sources,
        "content_types": content_types,
        "warnings": warnings,
        "record_count": len(items_data),
    }


def get_stockout_forecasts(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    horizon_days: int = 30,
    risk_level: str | None = None,
    limit: int = 12,
) -> dict:
    """Retrieve deterministic demand forecasts, stockout risk predictions, and active incoming shipments."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    effective_horizon = horizon_days if horizon_days in (7, 14, 30) else 30
    capped_limit = max(1, min(limit, 20))

    fc_resp = list_forecasts(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        horizon_days=effective_horizon,
        limit=capped_limit,
        offset=0,
    )
    risk_resp = list_facility_stockout_risks(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        risk_level=risk_level,
        limit=capped_limit,
        offset=0,
    )
    ship_resp = list_incoming_shipments(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        limit=20,
        offset=0,
    )
    active_shipments = [
        {
            "id": s.id,
            "facility_id": s.facility_id,
            "facility_code": s.facility_code,
            "medicine_id": s.medicine_id,
            "medicine_code": s.medicine_code,
            "medicine_name": s.medicine_name,
            "expected_quantity": s.expected_quantity,
            "expected_arrival_date": s.expected_arrival_date.isoformat(),
            "shipment_status": s.shipment_status,
            "supplier_name": s.supplier_name,
        }
        for s in ship_resp.items
        if s.shipment_status in ACTIVE_INCOMING_SHIPMENT_STATUSES
    ][:10]

    risk_by_pair = {(r.facility_id, r.medicine_id): r for r in risk_resp.items}
    forecast_items = []
    for f in fc_resp.items:
        r = risk_by_pair.get((f.facility_id, f.medicine_id))
        forecast_items.append(
            {
                "facility_id": f.facility_id,
                "facility_code": f.facility_code,
                "facility_name": f.facility_name,
                "medicine_id": f.medicine_id,
                "medicine_code": f.medicine_code,
                "medicine_name": f.medicine_name,
                "unit_of_measure": f.unit_of_measure,
                "usable_stock": f.usable_stock,
                "reserved_stock": f.reserved_stock,
                "average_daily_consumption": f.average_daily_consumption,
                "forecast_daily_demand": f.forecast_daily_demand,
                "projected_demand": f.projected_demand,
                "forecast_7d": f.forecast_7d,
                "forecast_14d": f.forecast_14d,
                "forecast_30d": f.forecast_30d,
                "days_of_stock_remaining": f.days_of_stock_remaining,
                "estimated_stockout_date": (
                    f.estimated_stockout_date.isoformat() if f.estimated_stockout_date else None
                ),
                "confidence_level": f.confidence_level,
                "data_status": f.data_status,
                "trend_direction": f.trend_direction,
                "recorded_days": f.recorded_days,
                "missing_days": f.missing_days,
                "risk_level": r.risk_level if r else None,
                "incoming_quantity": r.incoming_quantity if r else 0,
                "earliest_incoming_arrival": (
                    r.earliest_incoming_arrival.isoformat()
                    if r and r.earliest_incoming_arrival
                    else None
                ),
                "incoming_arrives_before_stockout": r.incoming_arrives_before_stockout if r else None,
                "has_delayed_shipment": r.has_delayed_shipment if r else False,
                "explanation": r.explanation if r else f.explanation,
            }
        )

    warnings: list[str] = []
    if any(i["data_status"] == "INSUFFICIENT_DATA" for i in forecast_items):
        warnings.append(
            "Some facility-medicine combinations have insufficient consumption history (<5 recorded days)."
        )
    if any(i["has_delayed_shipment"] for i in forecast_items):
        warnings.append("One or more active incoming shipments are currently marked DELAYED.")

    sources = [
        AssistantSourceReference(
            source_type="STOCKOUT_FORECAST",
            label=f"Forecast & Risk: {i['medicine_name']} @ {i['facility_code']}",
            facility_id=i["facility_id"],
            facility_code=i["facility_code"],
            medicine_id=i["medicine_id"],
            medicine_code=i["medicine_code"],
            summary=(
                f"Forecast={i['forecast_daily_demand']}/day, "
                f"DaysLeft={i['days_of_stock_remaining']}, Risk={i['risk_level'] or 'N/A'}"
            ),
        )
        for i in forecast_items[:6]
    ]
    if not sources:
        sources.append(
            AssistantSourceReference(
                source_type="STOCKOUT_FORECAST",
                label=f"Stockout Forecast ({scope_label})",
                facility_id=scoped_fid,
                summary="No matching stockout forecast records.",
            )
        )

    return {
        "data": {
            "scope": scope_label,
            "horizon_days": effective_horizon,
            "history_window": f"{fc_resp.history_start_date.isoformat()} to {fc_resp.history_end_date.isoformat()}",
            "forecast_window": f"{fc_resp.forecast_start_date.isoformat()} to {fc_resp.forecast_end_date.isoformat()}",
            "prediction_notice": fc_resp.prediction_notice,
            "risk_summary": {
                "critical": risk_resp.critical_count,
                "high": risk_resp.high_count,
                "medium": risk_resp.medium_count,
                "low": risk_resp.low_count,
            },
            "forecasts": forecast_items,
            "active_incoming_shipments": active_shipments,
        },
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "FORECAST"],
        "warnings": warnings,
        "record_count": len(forecast_items),
    }


def get_expiring_batches(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    days: int = 60,
    limit: int = 12,
) -> dict:
    """Retrieve FEFO-ordered expiring or expired inventory batches within facility scope."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    capped_limit = max(1, min(limit, 20))
    window = days if days in (7, 30, 60) else 60

    exp_resp = list_expiry_alerts(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        max_days_to_expiry=window,
        limit=capped_limit,
        offset=0,
    )

    items = [
        {
            "batch_id": a.batch_id,
            "batch_number": a.batch_number,
            "facility_id": a.facility_id,
            "facility_code": a.facility_code,
            "facility_name": a.facility_name,
            "medicine_id": a.medicine_id,
            "medicine_code": a.medicine_code,
            "medicine_name": a.medicine_name,
            "unit_of_measure": a.unit_of_measure,
            "batch_status": a.batch_status,
            "available_quantity": a.available_quantity,
            "reserved_quantity": a.reserved_quantity,
            "expiry_date": a.expiry_date.isoformat(),
            "days_until_expiry": a.days_until_expiry,
            "expiry_window": a.expiry_window,
            "fefo_rank": a.fefo_rank,
            "potential_wastage_quantity": a.potential_wastage_quantity,
            "expiry_risk_level": a.expiry_risk_level,
            "is_transfer_eligible": a.is_transfer_eligible,
            "restriction_reason": a.restriction_reason,
        }
        for a in exp_resp.items
    ]

    sources = [
        AssistantSourceReference(
            source_type="EXPIRY_ANALYSIS",
            label=f"Batch {i['batch_number']} ({i['medicine_code']})",
            record_id=i["batch_id"],
            facility_id=i["facility_id"],
            facility_code=i["facility_code"],
            medicine_id=i["medicine_id"],
            medicine_code=i["medicine_code"],
            summary=(
                f"Exp {i['expiry_date']} ({i['days_until_expiry']}d), "
                f"Avail={i['available_quantity']}, Risk={i['expiry_risk_level']}"
            ),
        )
        for i in items[:6]
    ]
    if not sources:
        sources.append(
            AssistantSourceReference(
                source_type="EXPIRY_ANALYSIS",
                label=f"Expiry Analysis ({scope_label}, <={window}d)",
                facility_id=scoped_fid,
                summary="No expired or near-expiry batches within window.",
            )
        )

    return {
        "data": {
            "scope": scope_label,
            "analysis_date": exp_resp.analysis_date.isoformat(),
            "window_days": exp_resp.window_days,
            "expired_count": exp_resp.expired_count,
            "within_7_days_count": exp_resp.within_7_days_count,
            "within_30_days_count": exp_resp.within_30_days_count,
            "within_60_days_count": exp_resp.within_60_days_count,
            "total_quantity_at_risk": exp_resp.total_quantity_at_risk,
            "total_potential_wastage_units": exp_resp.total_potential_wastage_units,
            "items": items,
        },
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "FORECAST"],
        "warnings": [],
        "record_count": len(items),
    }


def get_redistribution_recommendations(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    status: str | None = None,
    limit: int = 10,
) -> dict:
    """Retrieve facility-scoped redistribution proposals without leaking unrelated facilities' stock."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    capped_limit = max(1, min(limit, 15))

    red_resp = list_redistribution_recommendations(
        db=db,
        facility_scope_id=scoped_fid,
        medicine_id=medicine_id,
        status_filter=status,
        limit=capped_limit,
        offset=0,
    )

    proposals = [
        {
            "id": p.id,
            "donor_facility_id": p.donor_facility_id,
            "donor_facility_code": p.donor_facility_code,
            "donor_facility_name": p.donor_facility_name,
            "receiver_facility_id": p.receiver_facility_id,
            "receiver_facility_code": p.receiver_facility_code,
            "receiver_facility_name": p.receiver_facility_name,
            "medicine_id": p.medicine_id,
            "medicine_code": p.medicine_code,
            "medicine_name": p.medicine_name,
            "unit_of_measure": p.unit_of_measure,
            "batch_number": p.batch_number,
            "batch_expiry_date": p.batch_expiry_date.isoformat() if p.batch_expiry_date else None,
            "recommended_quantity": p.recommended_quantity,
            "donor_stock_before": p.donor_stock_before,
            "donor_stock_after": p.donor_stock_after,
            "donor_safety_stock": p.donor_safety_stock,
            "receiver_stock_before": p.receiver_stock_before,
            "receiver_stock_after": p.receiver_stock_after,
            "transport_duration_days": p.transport_duration_days,
            "estimated_arrival_date": p.estimated_arrival_date.isoformat(),
            "expiry_suitability": p.expiry_suitability,
            "priority": p.priority,
            "approval_status": p.approval_status,
            "reason": p.reason,
        }
        for p in red_resp.items
    ]

    # For non-Admin users, strictly omit unrelated facilities' surplus pools
    if current_user.role == "Admin":
        donors = [d.model_dump(mode="json") for d in red_resp.surplus_donors[:8]]
    else:
        donors = [
            d.model_dump(mode="json")
            for d in red_resp.surplus_donors
            if d.facility_id == scoped_fid
        ][:8]

    shortages = [s.model_dump(mode="json") for s in red_resp.shortage_facilities[:8]]

    sources = [
        AssistantSourceReference(
            source_type="REDISTRIBUTION_RECOMMENDATION",
            label=f"Transfer Proposal #{p['id']} ({p['medicine_code']})",
            record_id=p["id"],
            facility_id=p["receiver_facility_id"],
            facility_code=p["receiver_facility_code"],
            medicine_id=p["medicine_id"],
            medicine_code=p["medicine_code"],
            summary=(
                f"{p['donor_facility_code']} -> {p['receiver_facility_code']}: "
                f"{p['recommended_quantity']} {p['unit_of_measure']} ({p['approval_status']})"
            ),
        )
        for p in proposals[:6]
    ]
    if not sources:
        sources.append(
            AssistantSourceReference(
                source_type="REDISTRIBUTION_RECOMMENDATION",
                label=f"Redistribution Proposals ({scope_label})",
                facility_id=scoped_fid,
                summary="No matching redistribution proposals found.",
            )
        )

    return {
        "data": {
            "scope": scope_label,
            "total_proposals": red_resp.total,
            "proposals": proposals,
            "shortage_facilities": shortages,
            "surplus_donors": donors,
        },
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "RECOMMENDATION"],
        "warnings": [],
        "record_count": len(proposals),
    }


def get_procurement_recommendations(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    urgency: str | None = None,
    status: str | None = None,
    limit: int = 10,
) -> dict:
    """Retrieve facility-scoped procurement recommendations and summary metrics."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)
    capped_limit = max(1, min(limit, 15))

    proc_resp = list_procurement_recommendations(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
        urgency=urgency,
        status_filter=status,
        limit=capped_limit,
        offset=0,
    )
    proc_sum = get_procurement_summary(
        db=db,
        facility_id=scoped_fid,
        medicine_id=medicine_id,
    )

    items = [
        {
            "id": p.id,
            "facility_id": p.facility_id,
            "facility_code": p.facility_code,
            "facility_name": p.facility_name,
            "medicine_id": p.medicine_id,
            "medicine_code": p.medicine_code,
            "medicine_name": p.medicine_name,
            "unit_of_measure": p.unit_of_measure,
            "current_usable_stock": p.current_usable_stock,
            "reserved_stock": p.reserved_stock,
            "incoming_shipments_stock": p.incoming_shipments_stock,
            "approved_incoming_transfers": p.approved_incoming_transfers,
            "effective_inventory_position": p.effective_inventory_position,
            "average_daily_consumption": p.average_daily_consumption,
            "forecasted_daily_demand": p.forecasted_daily_demand,
            "forecasted_lead_time_demand": p.forecasted_lead_time_demand,
            "review_period_days": p.review_period_days,
            "review_period_demand": p.review_period_demand,
            "minimum_stock_level": p.minimum_stock_level,
            "safety_stock_level": p.safety_stock_level,
            "reorder_point": p.reorder_point,
            "target_stock_level": p.target_stock_level,
            "suggested_quantity": p.suggested_quantity,
            "supplier_lead_time": p.supplier_lead_time,
            "stockout_risk": p.stockout_risk,
            "urgency": p.urgency,
            "status": p.status,
            "recommendation_reason": p.recommendation_reason,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in proc_resp.items
    ]

    sources = [
        AssistantSourceReference(
            source_type="PROCUREMENT_RECOMMENDATION",
            label=f"Procurement #{p['id']}: {p['medicine_name']} @ {p['facility_code']}",
            record_id=p["id"],
            facility_id=p["facility_id"],
            facility_code=p["facility_code"],
            medicine_id=p["medicine_id"],
            medicine_code=p["medicine_code"],
            summary=(
                f"Suggested={p['suggested_quantity']} {p['unit_of_measure']}, "
                f"Urgency={p['urgency']}, Status={p['status']}"
            ),
        )
        for p in items[:6]
    ]
    if not sources:
        sources.append(
            AssistantSourceReference(
                source_type="PROCUREMENT_RECOMMENDATION",
                label=f"Procurement Recommendations ({scope_label})",
                facility_id=scoped_fid,
                summary="No matching procurement recommendations found.",
            )
        )

    return {
        "data": {
            "scope": scope_label,
            "summary": proc_sum.model_dump(mode="json"),
            "recommendations": items,
        },
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "RECOMMENDATION"],
        "warnings": [],
        "record_count": len(items),
    }


def get_facility_summary(
    db: Session,
    current_user: User,
    facility_id: int | None = None,
) -> dict:
    """Retrieve a unified facility health overview combining inventory, predictive risks, procurement, and alerts."""
    scoped_fid = resolve_facility_scope(current_user, facility_id)
    scope_label = _scope_note(db, scoped_fid)

    inv_res = get_inventory_summary(db, current_user, facility_id=scoped_fid)
    analytics_sum = get_analytics_summary(db, facility_id=scoped_fid, attention_limit=8)
    proc_sum = get_procurement_summary(db, facility_id=scoped_fid)
    notif_resp = list_notifications(db, facility_id=scoped_fid, limit=6, offset=0)

    fac_details = None
    if scoped_fid is not None:
        fac = db.get(Facility, scoped_fid)
        if fac is not None:
            fac_details = {
                "facility_id": fac.id,
                "facility_code": fac.facility_code,
                "facility_name": fac.facility_name,
                "facility_type": fac.facility_type,
                "city": fac.city,
                "state": fac.state,
            }

    notifications = [
        {
            "id": n.id,
            "facility_id": n.facility_id,
            "facility_code": n.facility_code,
            "medicine_code": n.medicine_code,
            "notification_type": n.notification_type,
            "severity": n.severity,
            "title": n.title,
            "message": n.message,
            "is_read": n.is_read,
        }
        for n in notif_resp.items
    ]

    sources = [
        AssistantSourceReference(
            source_type="FACILITY_SUMMARY",
            label=f"Facility Health Summary ({scope_label})",
            facility_id=scoped_fid,
            facility_code=fac_details["facility_code"] if fac_details else None,
            summary=(
                f"{analytics_sum.critical_stockout_risks} critical risks, "
                f"{analytics_sum.total_expiring_batches} expiry alerts, "
                f"{proc_sum.pending_count} pending procurement recommendations."
            ),
        )
    ]

    return {
        "data": {
            "scope": scope_label,
            "facility": fac_details,
            "inventory_kpis": inv_res["data"],
            "predictive_summary": {
                "analysis_date": analytics_sum.analysis_date.isoformat(),
                "history_window_days": analytics_sum.history_window_days,
                "critical_stockout_risks": analytics_sum.critical_stockout_risks,
                "high_stockout_risks": analytics_sum.high_stockout_risks,
                "medium_stockout_risks": analytics_sum.medium_stockout_risks,
                "low_stockout_risks": analytics_sum.low_stockout_risks,
                "expiring_within_30_days": analytics_sum.expiring_within_30_days,
                "total_potential_wastage_units": analytics_sum.total_potential_wastage_units,
                "medicines_requiring_attention": [
                    m.model_dump(mode="json")
                    for m in analytics_sum.medicines_requiring_attention
                ],
            },
            "procurement_summary": proc_sum.model_dump(mode="json"),
            "recent_notifications": notifications,
        },
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "FORECAST"],
        "warnings": [],
        "record_count": len(analytics_sum.medicines_requiring_attention) + len(notifications),
    }


def get_recommendation_details(
    db: Session,
    current_user: User,
    recommendation_type: Literal["PROCUREMENT", "REDISTRIBUTION"],
    recommendation_id: int,
) -> dict:
    """Retrieve a single verified procurement or redistribution recommendation with strict RBAC."""
    if recommendation_type == "PROCUREMENT":
        rec = get_procurement_recommendation_or_404(db, recommendation_id, current_user)
        assert_facility_access(current_user, rec.facility_id)
        data = rec.model_dump(mode="json")
        sources = [
            AssistantSourceReference(
                source_type="PROCUREMENT_RECOMMENDATION",
                label=f"Procurement Recommendation #{rec.id}",
                record_id=rec.id,
                facility_id=rec.facility_id,
                facility_code=rec.facility_code,
                medicine_id=rec.medicine_id,
                medicine_code=rec.medicine_code,
                summary=(
                    f"{rec.medicine_name} @ {rec.facility_code}: "
                    f"Suggested={rec.suggested_quantity} {rec.unit_of_measure}, Status={rec.status}"
                ),
            )
        ]
        return {
            "data": {"recommendation_type": "PROCUREMENT", "record": data},
            "sources": sources,
            "content_types": ["VERIFIED_DATA", "RECOMMENDATION"],
            "warnings": [],
            "record_count": 1,
        }

    proposal = get_redistribution_recommendation_or_404(db, recommendation_id, current_user)
    data = proposal.model_dump(mode="json")
    sources = [
        AssistantSourceReference(
            source_type="REDISTRIBUTION_RECOMMENDATION",
            label=f"Redistribution Proposal #{proposal.id}",
            record_id=proposal.id,
            facility_id=proposal.receiver_facility_id,
            facility_code=proposal.receiver_facility_code,
            medicine_id=proposal.medicine_id,
            medicine_code=proposal.medicine_code,
            summary=(
                f"{proposal.donor_facility_code} -> {proposal.receiver_facility_code}: "
                f"{proposal.recommended_quantity} {proposal.unit_of_measure} ({proposal.approval_status})"
            ),
        )
    ]
    return {
        "data": {"recommendation_type": "REDISTRIBUTION", "record": data},
        "sources": sources,
        "content_types": ["VERIFIED_DATA", "RECOMMENDATION"],
        "warnings": [],
        "record_count": 1,
    }
