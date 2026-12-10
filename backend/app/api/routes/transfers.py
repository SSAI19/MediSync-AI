"""Protected inter-facility transfer lifecycle endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, require_roles, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.intelligence import (
    RedistributionListResponse,
    RedistributionProposalRead,
    TransferActionRequest,
)
from app.services.redistribution_service import (
    approve_transfer,
    cancel_transfer,
    dispatch_transfer,
    list_transfers,
    receive_transfer,
    reject_transfer,
)

router = APIRouter(prefix="/transfers", tags=["Transfers"])


@router.get("", response_model=RedistributionListResponse)
def get_transfers(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RedistributionListResponse:
    """List inter-facility transfer proposals and execution status scoped to user's permissions."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_transfers(
        db=db,
        facility_scope_id=scoped_facility_id,
        medicine_id=medicine_id,
        status_filter=status,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{transfer_id}/approve",
    response_model=RedistributionProposalRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_approve_transfer(
    transfer_id: int = Path(..., gt=0, description="Transfer proposal ID"),
    payload: TransferActionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionProposalRead:
    """Approve a pending transfer proposal and reserve donor batch stock atomically."""
    return approve_transfer(
        db=db,
        transfer_id=transfer_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )


@router.post(
    "/{transfer_id}/reject",
    response_model=RedistributionProposalRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_reject_transfer(
    transfer_id: int = Path(..., gt=0, description="Transfer proposal ID"),
    payload: TransferActionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionProposalRead:
    """Reject a pending transfer proposal without modifying inventory."""
    return reject_transfer(
        db=db,
        transfer_id=transfer_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )


@router.post(
    "/{transfer_id}/dispatch",
    response_model=RedistributionProposalRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_dispatch_transfer(
    transfer_id: int = Path(..., gt=0, description="Transfer proposal ID"),
    payload: TransferActionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionProposalRead:
    """Mark an approved transfer as IN_TRANSIT and deduct donor reserved stock."""
    return dispatch_transfer(
        db=db,
        transfer_id=transfer_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )


@router.post(
    "/{transfer_id}/receive",
    response_model=RedistributionProposalRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_receive_transfer(
    transfer_id: int = Path(..., gt=0, description="Transfer proposal ID"),
    payload: TransferActionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionProposalRead:
    """Receive an IN_TRANSIT transfer and credit destination facility inventory atomically."""
    return receive_transfer(
        db=db,
        transfer_id=transfer_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )


@router.post(
    "/{transfer_id}/cancel",
    response_model=RedistributionProposalRead,
    dependencies=[Depends(require_roles("Admin", "Inventory Manager"))],
)
def post_cancel_transfer(
    transfer_id: int = Path(..., gt=0, description="Transfer proposal ID"),
    payload: TransferActionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin", "Inventory Manager")),
) -> RedistributionProposalRead:
    """Cancel a PENDING_APPROVAL or APPROVED transfer and release any reserved stock."""
    return cancel_transfer(
        db=db,
        transfer_id=transfer_id,
        current_user=current_user,
        notes=payload.notes if payload else None,
    )
