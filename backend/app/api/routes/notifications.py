"""Operational notification endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.notification import NotificationListResponse
from app.services.notification_service import list_notifications

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=NotificationListResponse)
def get_notifications(
    facility_id: int | None = Query(default=None, gt=0),
    notification_type: str | None = Query(default=None, max_length=48),
    severity: str | None = Query(default=None, max_length=24),
    is_read: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> NotificationListResponse:
    """Retrieve paginated operational alerts and notifications."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_notifications(
        db=db,
        facility_id=scoped_facility_id,
        notification_type=notification_type,
        severity=severity,
        is_read=is_read,
        limit=limit,
        offset=offset,
    )
