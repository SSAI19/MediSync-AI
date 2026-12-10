"""Service functions for inventory batches, transaction-safe updates, consumption, and shipments."""

from collections import defaultdict
from datetime import date, timedelta
import json

import numpy as np

try:
    import pandas as pd
except ImportError:
    pd = None

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models import (
    AuditLog,
    ColdChainReading,
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    Notification,
    ProcurementRecommendation,
    TransferProposal,
)
from app.schemas.consumption import (
    ConsumptionAnalyticsResponse,
    ConsumptionRecordRead,
    DailyConsumptionPoint,
)
from app.schemas.inventory import (
    CategoryStockBreakdown,
    ExpiryStatus,
    FacilityStockBreakdown,
    InventoryAdjustmentRequest,
    InventoryBatchCreate,
    InventoryBatchRead,
    InventoryListResponse,
    InventorySummaryResponse,
    StockStatus,
)
from app.schemas.shipment import IncomingShipmentRead, ShipmentListResponse


def classify_expiry_status(expiry_date: date, today: date) -> tuple[int, ExpiryStatus]:
    """Classify batch expiry urgency based on days remaining."""
    days_left = (expiry_date - today).days
    if days_left < 0:
        return days_left, "EXPIRED"
    if days_left <= 30:
        return days_left, "EXPIRING_SOON"
    if days_left <= 90:
        return days_left, "WARNING"
    return days_left, "HEALTHY"


def classify_stock_status(available_quantity: int, minimum_stock_level: int) -> StockStatus:
    """Classify stock level relative to medicine minimum stock threshold."""
    if available_quantity == 0:
        return "OUT_OF_STOCK"
    if available_quantity <= minimum_stock_level:
        return "LOW_STOCK"
    return "ADEQUATE"


def _serialize_batch(batch: InventoryBatch, today: date) -> InventoryBatchRead:
    days_left, expiry_status = classify_expiry_status(batch.expiry_date, today)
    stock_status = classify_stock_status(
        batch.available_quantity, batch.medicine.minimum_stock_level
    )
    return InventoryBatchRead(
        id=batch.id,
        facility_id=batch.facility_id,
        medicine_id=batch.medicine_id,
        batch_number=batch.batch_number,
        manufacturing_date=batch.manufacturing_date,
        expiry_date=batch.expiry_date,
        received_date=batch.received_date,
        initial_quantity=batch.initial_quantity,
        available_quantity=batch.available_quantity,
        reserved_quantity=batch.reserved_quantity,
        unit_cost=batch.unit_cost,
        storage_location=batch.storage_location,
        batch_status=batch.batch_status,
        facility_code=batch.facility.facility_code,
        facility_name=batch.facility.facility_name,
        medicine_code=batch.medicine.medicine_code,
        medicine_name=batch.medicine.medicine_name,
        generic_name=batch.medicine.generic_name,
        medicine_category=batch.medicine.category,
        unit_of_measure=batch.medicine.unit_of_measure,
        requires_cold_chain=batch.medicine.requires_cold_chain,
        minimum_stock_level=batch.medicine.minimum_stock_level,
        safety_stock_level=batch.medicine.safety_stock_level,
        standard_supplier_lead_time=batch.medicine.standard_supplier_lead_time,
        days_until_expiry=days_left,
        expiry_status=expiry_status,
        stock_status=stock_status,
        total_value=round(batch.available_quantity * batch.unit_cost, 2),
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


def list_inventory_batches(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    expiry_status: ExpiryStatus | None = None,
    stock_status: StockStatus | None = None,
    batch_status: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> InventoryListResponse:
    """Query inventory batches with smart search, status filtering, and pagination."""
    stmt = (
        select(InventoryBatch)
        .join(InventoryBatch.facility)
        .join(InventoryBatch.medicine)
        .options(joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine))
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.id.asc())
    )

    if facility_id is not None:
        stmt = stmt.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(InventoryBatch.medicine_id == medicine_id)
    if batch_status:
        stmt = stmt.where(InventoryBatch.batch_status == batch_status)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            InventoryBatch.batch_number.ilike(pattern)
            | Medicine.medicine_name.ilike(pattern)
            | Medicine.generic_name.ilike(pattern)
            | Medicine.medicine_code.ilike(pattern)
            | Facility.facility_name.ilike(pattern)
            | Facility.facility_code.ilike(pattern)
        )

    today = date.today()
    all_batches = db.scalars(stmt).all()
    serialized = [_serialize_batch(b, today) for b in all_batches]

    if expiry_status is not None:
        serialized = [item for item in serialized if item.expiry_status == expiry_status]
    if stock_status is not None:
        serialized = [item for item in serialized if item.stock_status == stock_status]

    total = len(serialized)
    return InventoryListResponse(
        items=serialized[offset : offset + limit],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_batch_or_404(db: Session, batch_id: int) -> InventoryBatchRead:
    """Retrieve a single inventory batch by ID or raise NotFoundError."""
    batch = db.scalar(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .options(joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine))
    )
    if batch is None:
        raise NotFoundError("InventoryBatch", batch_id)
    return _serialize_batch(batch, date.today())


def create_inventory_batch(db: Session, payload: InventoryBatchCreate) -> InventoryBatchRead:
    """Transaction-safe creation of an inventory batch with immutable audit logging."""
    facility = db.get(Facility, payload.facility_id)
    if facility is None:
        raise NotFoundError("Facility", payload.facility_id)

    medicine = db.get(Medicine, payload.medicine_id)
    if medicine is None:
        raise NotFoundError("Medicine", payload.medicine_id)

    duplicate = db.scalar(
        select(InventoryBatch.id).where(InventoryBatch.batch_number == payload.batch_number)
    )
    if duplicate is not None:
        raise ConflictError(f"Batch number '{payload.batch_number}' already exists.")

    batch = InventoryBatch(**payload.model_dump())
    db.add(batch)
    db.flush()

    db.add(
        AuditLog(
            user_id=None,
            facility_id=batch.facility_id,
            action="CREATE_BATCH",
            entity_type="InventoryBatch",
            entity_id=batch.id,
            previous_value=None,
            new_value=json.dumps(
                {
                    "batch_number": batch.batch_number,
                    "available_quantity": batch.available_quantity,
                    "reserved_quantity": batch.reserved_quantity,
                    "expiry_date": batch.expiry_date.isoformat(),
                }
            ),
        )
    )
    db.commit()

    loaded = db.scalar(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch.id)
        .options(joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine))
    )
    return _serialize_batch(loaded, date.today())


def adjust_inventory_batch(
    db: Session, batch_id: int, payload: InventoryAdjustmentRequest
) -> InventoryBatchRead:
    """Atomically update available/reserved quantities while preserving audit history."""
    batch = db.scalar(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .options(joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine))
    )
    if batch is None:
        raise NotFoundError("InventoryBatch", batch_id)

    new_available = batch.available_quantity + payload.available_delta
    new_reserved = batch.reserved_quantity + payload.reserved_delta
    if new_available < 0 or new_reserved < 0:
        raise AppError(
            message="Inventory adjustment rejected: available_quantity and reserved_quantity cannot become negative.",
            status_code=400,
            code="NEGATIVE_STOCK_NOT_ALLOWED",
        )

    previous_snapshot = {
        "available_quantity": batch.available_quantity,
        "reserved_quantity": batch.reserved_quantity,
        "batch_status": batch.batch_status,
    }

    batch.available_quantity = new_available
    batch.reserved_quantity = new_reserved
    if new_available == 0 and new_reserved == 0:
        batch.batch_status = "DEPLETED"

    new_snapshot = {
        "available_quantity": batch.available_quantity,
        "reserved_quantity": batch.reserved_quantity,
        "batch_status": batch.batch_status,
        "reason": payload.reason,
    }

    db.add(
        AuditLog(
            user_id=payload.user_id,
            facility_id=batch.facility_id,
            action="ADJUST_STOCK",
            entity_type="InventoryBatch",
            entity_id=batch.id,
            previous_value=json.dumps(previous_snapshot),
            new_value=json.dumps(new_snapshot),
        )
    )
    db.commit()
    db.refresh(batch)
    return _serialize_batch(batch, date.today())


def get_inventory_summary(db: Session, facility_id: int | None = None) -> InventorySummaryResponse:
    """Compute live network or per-facility inventory KPIs directly from SQLite."""
    today = date.today()
    batches_stmt = select(InventoryBatch).options(
        joinedload(InventoryBatch.facility), joinedload(InventoryBatch.medicine)
    )
    if facility_id is not None:
        if db.get(Facility, facility_id) is None:
            raise NotFoundError("Facility", facility_id)
        batches_stmt = batches_stmt.where(InventoryBatch.facility_id == facility_id)

    batches = db.scalars(batches_stmt).all()

    total_facilities = (
        1 if facility_id is not None else (db.scalar(select(func.count(Facility.id))) or 0)
    )
    total_medicines = db.scalar(select(func.count(Medicine.id))) or 0

    shipments_stmt = select(func.count(IncomingShipment.id)).where(
        IncomingShipment.shipment_status.in_(["IN_TRANSIT", "SCHEDULED", "DELAYED"])
    )
    if facility_id is not None:
        shipments_stmt = shipments_stmt.where(IncomingShipment.facility_id == facility_id)
    active_shipments = db.scalar(shipments_stmt) or 0

    excursions_stmt = select(func.count(ColdChainReading.id)).where(
        ColdChainReading.alert_status.in_(["WARNING", "CRITICAL"])
    )
    if facility_id is not None:
        excursions_stmt = excursions_stmt.where(ColdChainReading.facility_id == facility_id)
    cold_chain_excursions = db.scalar(excursions_stmt) or 0

    notif_stmt = select(func.count(Notification.id)).where(Notification.is_read.is_(False))
    if facility_id is not None:
        notif_stmt = notif_stmt.where(Notification.facility_id == facility_id)
    unread_notifications = db.scalar(notif_stmt) or 0

    pending_transfers = (
        db.scalar(
            select(func.count(TransferProposal.id)).where(
                TransferProposal.approval_status == "PENDING_APPROVAL"
            )
        )
        or 0
    )
    pending_procure = (
        db.scalar(
            select(func.count(ProcurementRecommendation.id)).where(
                ProcurementRecommendation.status.in_(["PENDING", "PENDING_APPROVAL"])
            )
        )
        or 0
    )

    fac_agg: dict[int, dict] = {}
    cat_agg: dict[str, dict] = defaultdict(lambda: {"total_units": 0, "batch_count": 0})

    expired_count = 0
    exp_30_count = 0
    exp_90_count = 0
    low_stock_count = 0
    total_units = 0
    total_value = 0.0

    for b in batches:
        _, exp_status = classify_expiry_status(b.expiry_date, today)
        stk_status = classify_stock_status(b.available_quantity, b.medicine.minimum_stock_level)
        val = b.available_quantity * b.unit_cost

        total_units += b.available_quantity
        total_value += val

        if exp_status == "EXPIRED":
            expired_count += 1
        elif exp_status == "EXPIRING_SOON":
            exp_30_count += 1
        elif exp_status == "WARNING":
            exp_90_count += 1

        if stk_status in ("LOW_STOCK", "OUT_OF_STOCK"):
            low_stock_count += 1

        if b.facility_id not in fac_agg:
            fac_agg[b.facility_id] = {
                "facility_id": b.facility_id,
                "facility_code": b.facility.facility_code,
                "facility_name": b.facility.facility_name,
                "total_units": 0,
                "batch_count": 0,
                "expiring_soon_count": 0,
                "low_stock_count": 0,
                "inventory_value": 0.0,
            }
        entry = fac_agg[b.facility_id]
        entry["total_units"] += b.available_quantity
        entry["batch_count"] += 1
        entry["inventory_value"] += val
        if exp_status in ("EXPIRED", "EXPIRING_SOON"):
            entry["expiring_soon_count"] += 1
        if stk_status in ("LOW_STOCK", "OUT_OF_STOCK"):
            entry["low_stock_count"] += 1

        cat_entry = cat_agg[b.medicine.category]
        cat_entry["total_units"] += b.available_quantity
        cat_entry["batch_count"] += 1

    stock_by_facility = [
        FacilityStockBreakdown(
            facility_id=v["facility_id"],
            facility_code=v["facility_code"],
            facility_name=v["facility_name"],
            total_units=v["total_units"],
            batch_count=v["batch_count"],
            expiring_soon_count=v["expiring_soon_count"],
            low_stock_count=v["low_stock_count"],
            inventory_value=round(v["inventory_value"], 2),
        )
        for v in sorted(fac_agg.values(), key=lambda x: x["total_units"], reverse=True)
    ]

    stock_by_category = [
        CategoryStockBreakdown(
            category=cat,
            total_units=data["total_units"],
            batch_count=data["batch_count"],
        )
        for cat, data in sorted(cat_agg.items(), key=lambda item: item[1]["total_units"], reverse=True)
    ]

    return InventorySummaryResponse(
        total_facilities=total_facilities,
        total_medicines=total_medicines,
        total_batches=len(batches),
        total_stock_units=total_units,
        total_inventory_value=round(total_value, 2),
        expired_batches=expired_count,
        expiring_within_30_days=exp_30_count,
        expiring_within_90_days=exp_90_count,
        low_stock_batches=low_stock_count,
        active_incoming_shipments=active_shipments,
        cold_chain_excursions=cold_chain_excursions,
        unread_notifications=unread_notifications,
        pending_transfer_proposals=pending_transfers,
        pending_procurement_recommendations=pending_procure,
        stock_by_facility=stock_by_facility,
        stock_by_category=stock_by_category,
    )


def get_consumption_analytics(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    days: int = 90,
    limit: int = 100,
    offset: int = 0,
) -> ConsumptionAnalyticsResponse:
    """Aggregate historical consumption records and return paginated records."""
    cutoff = date.today() - timedelta(days=days)
    stmt = (
        select(ConsumptionRecord)
        .where(ConsumptionRecord.consumption_date >= cutoff)
        .options(joinedload(ConsumptionRecord.facility), joinedload(ConsumptionRecord.medicine))
        .order_by(ConsumptionRecord.consumption_date.asc(), ConsumptionRecord.id.asc())
    )
    if facility_id is not None:
        stmt = stmt.where(ConsumptionRecord.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(ConsumptionRecord.medicine_id == medicine_id)

    rows = db.scalars(stmt).all()
    if not rows:
        return ConsumptionAnalyticsResponse(
            daily_totals=[],
            records=[],
            total_records=0,
            total_consumed_units=0,
            average_daily_consumption=0.0,
            limit=limit,
            offset=offset,
        )

    if pd is not None:
        df = pd.DataFrame(
            [
                {
                    "consumption_date": r.consumption_date,
                    "quantity_consumed": r.quantity_consumed,
                }
                for r in rows
            ]
        )
        grouped = (
            df.groupby("consumption_date", as_index=False)["quantity_consumed"]
            .sum()
            .sort_values("consumption_date")
        )
        daily_totals = [
            DailyConsumptionPoint(
                consumption_date=row.consumption_date,
                total_consumed=int(row.quantity_consumed),
            )
            for row in grouped.itertuples(index=False)
        ]
        total_consumed = int(grouped["quantity_consumed"].sum())
        avg_daily = round(float(grouped["quantity_consumed"].mean()), 2)
    else:
        by_date: dict[date, int] = defaultdict(int)
        for r in rows:
            by_date[r.consumption_date] += r.quantity_consumed
        sorted_dates = sorted(by_date.keys())
        daily_totals = [
            DailyConsumptionPoint(consumption_date=d, total_consumed=by_date[d])
            for d in sorted_dates
        ]
        arr = np.array([p.total_consumed for p in daily_totals], dtype=np.int64)
        total_consumed = int(arr.sum())
        avg_daily = round(float(arr.mean()), 2)

    desc_rows = list(reversed(rows))
    paged = desc_rows[offset : offset + limit]
    records = [
        ConsumptionRecordRead(
            id=r.id,
            facility_id=r.facility_id,
            facility_code=r.facility.facility_code,
            facility_name=r.facility.facility_name,
            medicine_id=r.medicine_id,
            medicine_code=r.medicine.medicine_code,
            medicine_name=r.medicine.medicine_name,
            consumption_date=r.consumption_date,
            quantity_consumed=r.quantity_consumed,
            created_at=r.created_at,
        )
        for r in paged
    ]

    return ConsumptionAnalyticsResponse(
        daily_totals=daily_totals,
        records=records,
        total_records=len(rows),
        total_consumed_units=total_consumed,
        average_daily_consumption=avg_daily,
        limit=limit,
        offset=offset,
    )


def list_incoming_shipments(
    db: Session,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    shipment_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ShipmentListResponse:
    """Return paginated incoming shipments ordered by expected arrival date."""
    stmt = (
        select(IncomingShipment)
        .options(joinedload(IncomingShipment.facility), joinedload(IncomingShipment.medicine))
        .order_by(IncomingShipment.expected_arrival_date.asc(), IncomingShipment.id.asc())
    )
    if facility_id is not None:
        stmt = stmt.where(IncomingShipment.facility_id == facility_id)
    if medicine_id is not None:
        stmt = stmt.where(IncomingShipment.medicine_id == medicine_id)
    if shipment_status:
        stmt = stmt.where(IncomingShipment.shipment_status == shipment_status)

    shipments = db.scalars(stmt).all()
    items = [
        IncomingShipmentRead(
            id=s.id,
            facility_id=s.facility_id,
            facility_code=s.facility.facility_code,
            facility_name=s.facility.facility_name,
            medicine_id=s.medicine_id,
            medicine_code=s.medicine.medicine_code,
            medicine_name=s.medicine.medicine_name,
            standard_supplier_lead_time=s.medicine.standard_supplier_lead_time,
            batch_number=s.batch_number,
            expected_quantity=s.expected_quantity,
            expected_arrival_date=s.expected_arrival_date,
            actual_arrival_date=s.actual_arrival_date,
            supplier_name=s.supplier_name,
            shipment_status=s.shipment_status,
            created_at=s.created_at,
        )
        for s in shipments
    ]
    return ShipmentListResponse(
        items=items[offset : offset + limit],
        total=len(items),
        limit=limit,
        offset=offset,
    )
