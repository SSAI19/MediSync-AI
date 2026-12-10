"""Incoming shipment endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.shipment import ShipmentListResponse
from app.services.inventory_service import list_incoming_shipments

router = APIRouter(prefix="/shipments", tags=["Shipments"])


@router.get("", response_model=ShipmentListResponse)
def get_shipments(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    shipment_status: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShipmentListResponse:
    """List paginated incoming shipments ordered by expected arrival date."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_incoming_shipments(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        shipment_status=shipment_status,
        limit=limit,
        offset=offset,
    )
