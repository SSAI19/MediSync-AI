"""Inventory batches, summaries, and transaction-safe stock update endpoints."""

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core.auth import (
    assert_facility_access,
    get_current_user,
    require_roles,
    resolve_facility_scope,
)
from app.db.session import get_db
from app.models import User
from app.schemas.inventory import (
    ExpiryStatus,
    InventoryAdjustmentRequest,
    InventoryBatchCreate,
    InventoryBatchRead,
    InventoryListResponse,
    InventorySummaryResponse,
    StockStatus,
)
from app.services.inventory_service import (
    adjust_inventory_batch,
    create_inventory_batch,
    get_batch_or_404,
    get_inventory_summary,
    list_inventory_batches,
)

router = APIRouter(prefix="/inventory", tags=["Inventory"])


@router.get("", response_model=InventoryListResponse)
def get_inventory(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    expiry_status: ExpiryStatus | None = Query(default=None),
    stock_status: StockStatus | None = Query(default=None),
    batch_status: str | None = Query(default=None, max_length=32),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryListResponse:
    """Retrieve paginated inventory batches with facility, medicine, and status filters."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_inventory_batches(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        expiry_status=expiry_status,
        stock_status=stock_status,
        batch_status=batch_status,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=InventorySummaryResponse)
def get_summary(
    facility_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventorySummaryResponse:
    """Return real-time aggregated KPIs and stock breakdowns from SQLite."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return get_inventory_summary(db=db, facility_id=scoped_facility_id)


@router.get("/{batch_id}", response_model=InventoryBatchRead)
def get_inventory_item(
    batch_id: int = Path(..., gt=0, description="Inventory batch ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryBatchRead:
    """Retrieve a single inventory batch by ID."""
    batch = get_batch_or_404(db, batch_id)
    assert_facility_access(current_user, batch.facility_id)
    return batch


@router.post(
    "",
    response_model=InventoryBatchRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
@router.post(
    "/batches",
    response_model=InventoryBatchRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def create_batch(
    payload: InventoryBatchCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> InventoryBatchRead:
    """Create a new validated inventory batch with audit log traceability."""
    assert_facility_access(current_user, payload.facility_id)
    return create_inventory_batch(db, payload)


@router.patch(
    "/{batch_id}/adjust",
    response_model=InventoryBatchRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def adjust_batch_stock(
    payload: InventoryAdjustmentRequest,
    batch_id: int = Path(..., gt=0, description="Inventory batch ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> InventoryBatchRead:
    """Transaction-safe stock adjustment preserving full audit history."""
    batch = get_batch_or_404(db, batch_id)
    assert_facility_access(current_user, batch.facility_id)
    return adjust_inventory_batch(db, batch_id, payload)
