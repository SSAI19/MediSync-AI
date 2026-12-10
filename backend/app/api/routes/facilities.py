"""Healthcare facility endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.auth import assert_facility_access, get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.facility import FacilityListResponse, FacilitySummary
from app.services.facility_service import get_facility_or_404, list_facilities_with_summary

router = APIRouter(prefix="/facilities", tags=["Facilities"])


@router.get("", response_model=FacilityListResponse)
def get_facilities(
    search: str | None = Query(default=None, max_length=100),
    facility_type: str | None = Query(default=None, max_length=80),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FacilityListResponse:
    """List healthcare facilities with pagination, search, and aggregated inventory metrics."""
    scoped_facility_id = resolve_facility_scope(current_user, None)
    return list_facilities_with_summary(
        db=db,
        search=search,
        facility_type=facility_type,
        is_active=is_active,
        facility_id=scoped_facility_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{facility_id}", response_model=FacilitySummary)
def get_facility(
    facility_id: int = Path(..., gt=0, description="Facility ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FacilitySummary:
    """Retrieve a single healthcare facility by ID."""
    assert_facility_access(current_user, facility_id)
    return get_facility_or_404(db, facility_id)
