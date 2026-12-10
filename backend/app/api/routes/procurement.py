"""Protected intelligent procurement recommendation endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, require_roles, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.intelligence import (
    ProcurementDecisionRequest,
    ProcurementGenerateRequest,
    ProcurementGenerateResponse,
    ProcurementListResponse,
    ProcurementRecommendationRead,
    ProcurementStatus,
    ProcurementSummaryResponse,
    RiskLevel,
)
from app.services.procurement_service import (
    approve_procurement_recommendation,
    generate_procurement_recommendations,
    get_procurement_recommendation_or_404,
    get_procurement_summary,
    list_procurement_recommendations,
    reject_procurement_recommendation,
)

router = APIRouter(prefix="/procurement", tags=["Procurement"])


@router.get("/recommendations", response_model=ProcurementListResponse)
def get_procurement_recommendations(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    urgency: RiskLevel | None = Query(default=None),
    status: ProcurementStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProcurementListResponse:
    """List procurement recommendations filtered by facility scope, medicine, urgency, and status."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_procurement_recommendations(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        urgency=urgency,
        status_filter=status,
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=ProcurementSummaryResponse)
def get_procurement_stats(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProcurementSummaryResponse:
    """Return aggregated procurement recommendation statistics scoped to user access."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return get_procurement_summary(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
    )


@router.post(
    "/recommendations/generate",
    response_model=ProcurementGenerateResponse,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_generate_procurement_recommendations(
    payload: ProcurementGenerateRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> ProcurementGenerateResponse:
    """Compute and persist procurement recommendations for eligible facility-medicine pairs."""
    requested_facility_id = payload.facility_id if payload else None
    requested_medicine_id = payload.medicine_id if payload else None
    lookback_days = payload.lookback_days if payload else 30
    review_period_days = payload.review_period_days if payload else 14
    scoped_facility_id = resolve_facility_scope(current_user, requested_facility_id)
    return generate_procurement_recommendations(
        db=db,
        current_user=current_user,
        facility_id=scoped_facility_id,
        medicine_id=requested_medicine_id,
        lookback_days=lookback_days,
        review_period_days=review_period_days,
    )


@router.get("/recommendations/{recommendation_id}", response_model=ProcurementRecommendationRead)
def get_procurement_recommendation(
    recommendation_id: int = Path(..., gt=0, description="Procurement recommendation ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProcurementRecommendationRead:
    """Retrieve a single procurement recommendation enforcing facility-level permissions."""
    return get_procurement_recommendation_or_404(
        db=db,
        recommendation_id=recommendation_id,
        current_user=current_user,
    )


@router.post(
    "/recommendations/{recommendation_id}/approve",
    response_model=ProcurementRecommendationRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_approve_procurement(
    recommendation_id: int = Path(..., gt=0, description="Procurement recommendation ID"),
    payload: ProcurementDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> ProcurementRecommendationRead:
    """Human-controlled approval of a pending procurement recommendation (no auto-PO or stock mutation)."""
    return approve_procurement_recommendation(
        db=db,
        recommendation_id=recommendation_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )


@router.post(
    "/recommendations/{recommendation_id}/reject",
    response_model=ProcurementRecommendationRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_reject_procurement(
    recommendation_id: int = Path(..., gt=0, description="Procurement recommendation ID"),
    payload: ProcurementDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> ProcurementRecommendationRead:
    """Reject a pending procurement recommendation without modifying physical inventory."""
    return reject_procurement_recommendation(
        db=db,
        recommendation_id=recommendation_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )
