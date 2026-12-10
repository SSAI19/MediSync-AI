"""Protected medicine redistribution recommendation endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, require_roles, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.intelligence import (
    ProposalStatus,
    RedistributionGenerateRequest,
    RedistributionGenerateResponse,
    RedistributionListResponse,
    RedistributionProposalRead,
    RiskLevel,
)
from app.services.redistribution_service import (
    generate_redistribution_recommendations,
    get_recommendation_or_404,
    list_redistribution_recommendations,
)

router = APIRouter(prefix="/redistribution", tags=["Redistribution"])


@router.get("/recommendations", response_model=RedistributionListResponse)
def get_recommendations(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    status: ProposalStatus | None = Query(default=None),
    priority: RiskLevel | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RedistributionListResponse:
    """List redistribution recommendations, shortage facilities, and surplus donor facilities."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_redistribution_recommendations(
        db=db,
        facility_scope_id=scoped_facility_id,
        medicine_id=medicine_id,
        status_filter=status,
        priority_filter=priority,
        limit=limit,
        offset=offset,
    )


@router.get("/recommendations/{recommendation_id}", response_model=RedistributionProposalRead)
def get_recommendation(
    recommendation_id: int = Path(..., gt=0, description="Redistribution recommendation ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RedistributionProposalRead:
    """Retrieve a single redistribution recommendation enforcing facility-level permissions."""
    return get_recommendation_or_404(db=db, proposal_id=recommendation_id, current_user=current_user)


@router.post(
    "/recommendations/generate",
    response_model=RedistributionGenerateResponse,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def generate_recommendations(
    payload: RedistributionGenerateRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionGenerateResponse:
    """Evaluate shortages, donors, and safety rules to generate PENDING_APPROVAL proposals."""
    requested_facility_id = payload.facility_id if payload else None
    requested_medicine_id = payload.medicine_id if payload else None
    scoped_facility_id = resolve_facility_scope(current_user, requested_facility_id)
    return generate_redistribution_recommendations(
        db=db,
        current_user=current_user,
        facility_scope_id=scoped_facility_id,
        medicine_id=requested_medicine_id,
    )
