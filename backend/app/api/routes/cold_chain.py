"""Cold-chain temperature monitoring endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.auth import (
    assert_facility_access,
    get_current_user,
    require_roles,
    resolve_facility_scope,
)
from app.db.session import get_db
from app.models import InventoryBatch, User
from app.schemas.cold_chain import (
    ColdChainReadingCreate,
    ColdChainReadingListResponse,
    ColdChainReadingRead,
)
from app.services.cold_chain_service import list_cold_chain_readings, record_temperature_reading

router = APIRouter(prefix="/cold-chain", tags=["Cold Chain"])


@router.get("/readings", response_model=ColdChainReadingListResponse)
def get_cold_chain_readings(
    facility_id: int | None = Query(default=None, gt=0),
    inventory_batch_id: int | None = Query(default=None, gt=0),
    alert_status: str | None = Query(default=None, max_length=24),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ColdChainReadingListResponse:
    """Retrieve historical cold-chain temperature readings and excursion status."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_cold_chain_readings(
        db=db,
        facility_id=scoped_facility_id,
        inventory_batch_id=inventory_batch_id,
        alert_status=alert_status,
        start_time=start_time,
        end_time=end_time,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/readings",
    response_model=ColdChainReadingRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def create_cold_chain_reading(
    payload: ColdChainReadingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> ColdChainReadingRead:
    """Record a simulated temperature reading with automatic excursion classification."""
    batch = db.get(InventoryBatch, payload.inventory_batch_id)
    if batch is not None:
        assert_facility_access(current_user, batch.facility_id)
    return record_temperature_reading(db=db, payload=payload)
