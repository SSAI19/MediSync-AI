"""Service functions for medicines catalog."""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError
from app.models import InventoryBatch, Medicine
from app.schemas.medicine import MedicineListResponse, MedicineWithStock


def _build_medicine_stock(med: Medicine) -> MedicineWithStock:
    batches = med.batches
    nearest = min((b.expiry_date for b in batches), default=None)
    return MedicineWithStock(
        id=med.id,
        medicine_code=med.medicine_code,
        medicine_name=med.medicine_name,
        generic_name=med.generic_name,
        category=med.category,
        dosage_form=med.dosage_form,
        strength=med.strength,
        unit_of_measure=med.unit_of_measure,
        requires_cold_chain=med.requires_cold_chain,
        minimum_stock_level=med.minimum_stock_level,
        safety_stock_level=med.safety_stock_level,
        standard_supplier_lead_time=med.standard_supplier_lead_time,
        created_at=med.created_at,
        total_available_units=sum(b.available_quantity for b in batches),
        total_reserved_units=sum(b.reserved_quantity for b in batches),
        batch_count=len(batches),
        facilities_stocking=len({b.facility_id for b in batches}),
        nearest_expiry_date=nearest.isoformat() if nearest else None,
    )


def list_medicines_with_stock(
    db: Session,
    facility_id: int | None = None,
    category: str | None = None,
    requires_cold_chain: bool | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> MedicineListResponse:
    """Return paginated medicines filtered by category, cold-chain flag, or search term."""
    batches_option = (
        selectinload(Medicine.batches)
        if facility_id is None
        else selectinload(
            Medicine.batches.and_(InventoryBatch.facility_id == facility_id)
        )
    )
    stmt = select(Medicine).options(batches_option).order_by(Medicine.medicine_name)
    if category:
        stmt = stmt.where(Medicine.category == category)
    if requires_cold_chain is not None:
        stmt = stmt.where(Medicine.requires_cold_chain == requires_cold_chain)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            Medicine.medicine_name.ilike(pattern)
            | Medicine.generic_name.ilike(pattern)
            | Medicine.medicine_code.ilike(pattern)
        )

    medicines = db.scalars(stmt).all()
    items = [_build_medicine_stock(m) for m in medicines]
    return MedicineListResponse(
        items=items[offset : offset + limit],
        total=len(items),
        limit=limit,
        offset=offset,
    )


def get_medicine_or_404(
    db: Session, medicine_id: int, facility_id: int | None = None
) -> MedicineWithStock:
    """Fetch a single medicine with aggregated network stock or raise NotFoundError."""
    batches_option = (
        selectinload(Medicine.batches)
        if facility_id is None
        else selectinload(
            Medicine.batches.and_(InventoryBatch.facility_id == facility_id)
        )
    )
    med = db.scalar(
        select(Medicine).where(Medicine.id == medicine_id).options(batches_option)
    )
    if med is None:
        raise NotFoundError("Medicine", medicine_id)
    return _build_medicine_stock(med)
