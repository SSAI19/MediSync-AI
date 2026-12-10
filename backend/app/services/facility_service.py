"""Service functions for healthcare facilities."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError
from app.models import Facility
from app.schemas.facility import FacilityListResponse, FacilitySummary


def _build_facility_summary(fac: Facility, today: date) -> FacilitySummary:
    expiry_cutoff = today + timedelta(days=30)
    batches = fac.batches
    total_units = sum(b.available_quantity for b in batches)
    expiring_soon = sum(1 for b in batches if b.expiry_date <= expiry_cutoff)
    low_stock = sum(1 for b in batches if b.available_quantity <= 50)
    total_value = round(sum(b.available_quantity * b.unit_cost for b in batches), 2)

    return FacilitySummary(
        id=fac.id,
        facility_code=fac.facility_code,
        facility_name=fac.facility_name,
        facility_type=fac.facility_type,
        address=fac.address,
        city=fac.city,
        state=fac.state,
        latitude=fac.latitude,
        longitude=fac.longitude,
        contact_person=fac.contact_person,
        contact_number=fac.contact_number,
        is_active=fac.is_active,
        created_at=fac.created_at,
        total_batches=len(batches),
        total_stock_units=total_units,
        expiring_soon_batches=expiring_soon,
        low_stock_batches=low_stock,
        total_inventory_value=total_value,
    )


def list_facilities_with_summary(
    db: Session,
    search: str | None = None,
    facility_type: str | None = None,
    is_active: bool | None = None,
    facility_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> FacilityListResponse:
    """Return paginated facilities along with live batch and stock metrics."""
    stmt = select(Facility).options(selectinload(Facility.batches)).order_by(Facility.id.asc())

    if facility_id is not None:
        stmt = stmt.where(Facility.id == facility_id)

    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            Facility.facility_name.ilike(pattern)
            | Facility.facility_code.ilike(pattern)
            | Facility.city.ilike(pattern)
        )
    if facility_type:
        stmt = stmt.where(Facility.facility_type == facility_type)
    if is_active is not None:
        stmt = stmt.where(Facility.is_active == is_active)

    facilities = db.scalars(stmt).all()
    today = date.today()
    summaries = [_build_facility_summary(fac, today) for fac in facilities]
    total = len(summaries)
    return FacilityListResponse(
        items=summaries[offset : offset + limit],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_facility_or_404(db: Session, facility_id: int) -> FacilitySummary:
    """Fetch a single facility summary or raise NotFoundError."""
    fac = db.scalar(
        select(Facility).where(Facility.id == facility_id).options(selectinload(Facility.batches))
    )
    if fac is None:
        raise NotFoundError("Facility", facility_id)
    return _build_facility_summary(fac, date.today())
