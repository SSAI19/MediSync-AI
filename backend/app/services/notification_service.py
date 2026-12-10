"""Service functions for operational notifications."""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Notification
from app.schemas.notification import NotificationListResponse, NotificationRead


def list_notifications(
    db: Session,
    facility_id: int | None = None,
    notification_type: str | None = None,
    severity: str | None = None,
    is_read: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> NotificationListResponse:
    """Return paginated operational alerts ordered by newest first."""
    stmt = (
        select(Notification)
        .options(joinedload(Notification.facility), joinedload(Notification.medicine))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
    )
    if facility_id is not None:
        stmt = stmt.where(Notification.facility_id == facility_id)
    if notification_type:
        stmt = stmt.where(Notification.notification_type == notification_type)
    if severity:
        stmt = stmt.where(Notification.severity == severity)
    if is_read is not None:
        stmt = stmt.where(Notification.is_read == is_read)

    rows = db.scalars(stmt).all()
    items = [
        NotificationRead(
            id=n.id,
            facility_id=n.facility_id,
            facility_code=n.facility.facility_code,
            facility_name=n.facility.facility_name,
            medicine_id=n.medicine_id,
            medicine_code=n.medicine.medicine_code if n.medicine else None,
            medicine_name=n.medicine.medicine_name if n.medicine else None,
            notification_type=n.notification_type,
            severity=n.severity,
            title=n.title,
            message=n.message,
            is_read=n.is_read,
            created_at=n.created_at,
        )
        for n in rows
    ]
    unread_count = sum(1 for item in items if not item.is_read)
    return NotificationListResponse(
        items=items[offset : offset + limit],
        total=len(items),
        unread_count=unread_count,
        limit=limit,
        offset=offset,
    )
