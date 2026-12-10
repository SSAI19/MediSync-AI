"""Historical consumption endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.consumption import ConsumptionAnalyticsResponse
from app.services.inventory_service import get_consumption_analytics

router = APIRouter(prefix="/consumption", tags=["Consumption"])


@router.get("", response_model=ConsumptionAnalyticsResponse)
def get_consumption(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    days: int = Query(default=90, ge=1, le=365),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConsumptionAnalyticsResponse:
    """Retrieve paginated historical consumption records and daily aggregates."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return get_consumption_analytics(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        days=days,
        limit=limit,
        offset=offset,
    )
