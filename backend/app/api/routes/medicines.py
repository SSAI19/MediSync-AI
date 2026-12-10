"""Medicine catalog endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.medicine import MedicineListResponse, MedicineWithStock
from app.services.medicine_service import get_medicine_or_404, list_medicines_with_stock

router = APIRouter(prefix="/medicines", tags=["Medicines"])


@router.get("", response_model=MedicineListResponse)
def get_medicines(
    category: str | None = Query(default=None, max_length=80),
    requires_cold_chain: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MedicineListResponse:
    """List medicines in the catalog with pagination, smart search, and network stock."""
    return list_medicines_with_stock(
        db=db,
        facility_id=resolve_facility_scope(current_user, None),
        category=category,
        requires_cold_chain=requires_cold_chain,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/{medicine_id}", response_model=MedicineWithStock)
def get_medicine(
    medicine_id: int = Path(..., gt=0, description="Medicine ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MedicineWithStock:
    """Retrieve a single medicine by ID."""
    return get_medicine_or_404(
        db,
        medicine_id,
        facility_id=resolve_facility_scope(current_user, None),
    )
