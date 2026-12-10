"""Cold-chain monitoring, excursion detection, and alert classification service."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppError, NotFoundError
from app.models import ColdChainReading, Facility, InventoryBatch, Notification
from app.schemas.cold_chain import (
    ColdChainReadingCreate,
    ColdChainReadingListResponse,
    ColdChainReadingRead,
)


def classify_temperature_alert(
    temperature: float,
    acceptable_min: float,
    acceptable_max: float,
) -> str:
    """Classify reading into NORMAL, WARNING, or CRITICAL excursion alert."""
    if acceptable_min <= temperature <= acceptable_max:
        return "NORMAL"
    deviation = (
        acceptable_min - temperature if temperature < acceptable_min else temperature - acceptable_max
    )
    return "CRITICAL" if deviation > 1.5 else "WARNING"


def _serialize_reading(reading: ColdChainReading) -> ColdChainReadingRead:
    batch = reading.inventory_batch
    med = batch.medicine
    return ColdChainReadingRead(
        id=reading.id,
        facility_id=reading.facility_id,
        facility_code=reading.facility.facility_code,
        facility_name=reading.facility.facility_name,
        inventory_batch_id=reading.inventory_batch_id,
        batch_number=batch.batch_number,
        medicine_id=med.id,
        medicine_code=med.medicine_code,
        medicine_name=med.medicine_name,
        temperature=reading.temperature,
        recorded_at=reading.recorded_at,
        acceptable_min_temperature=reading.acceptable_min_temperature,
        acceptable_max_temperature=reading.acceptable_max_temperature,
        sensor_status=reading.sensor_status,
        alert_status=reading.alert_status,
    )


def record_temperature_reading(
    db: Session, payload: ColdChainReadingCreate
) -> ColdChainReadingRead:
    """Persist a cold-chain reading and automatically generate an alert on excursion."""
    facility = db.get(Facility, payload.facility_id)
    if facility is None:
        raise NotFoundError("Facility", payload.facility_id)

    batch = db.scalar(
        select(InventoryBatch)
        .where(InventoryBatch.id == payload.inventory_batch_id)
        .options(joinedload(InventoryBatch.medicine))
    )
    if batch is None:
        raise NotFoundError("InventoryBatch", payload.inventory_batch_id)
    if payload.facility_id != batch.facility_id:
        raise AppError(
            message="Cold-chain reading facility must match the inventory batch facility.",
            status_code=400,
            code="FACILITY_BATCH_MISMATCH",
        )

    alert_status = classify_temperature_alert(
        payload.temperature,
        payload.acceptable_min_temperature,
        payload.acceptable_max_temperature,
    )
    recorded_at = payload.recorded_at or datetime.now(timezone.utc)

    reading = ColdChainReading(
        facility_id=payload.facility_id,
        inventory_batch_id=payload.inventory_batch_id,
        temperature=payload.temperature,
        recorded_at=recorded_at,
        acceptable_min_temperature=payload.acceptable_min_temperature,
        acceptable_max_temperature=payload.acceptable_max_temperature,
        sensor_status=payload.sensor_status,
        alert_status=alert_status,
    )
    db.add(reading)

    if alert_status in ("WARNING", "CRITICAL"):
        db.add(
            Notification(
                facility_id=payload.facility_id,
                medicine_id=batch.medicine_id,
                notification_type="COLD_CHAIN_EXCURSION",
                severity="HIGH" if alert_status == "CRITICAL" else "MEDIUM",
                title=f"Cold-Chain {alert_status}: {batch.medicine.medicine_name}",
                message=(
                    f"Batch {batch.batch_number} recorded {payload.temperature:.1f}°C "
                    f"(allowed {payload.acceptable_min_temperature:.1f}°C to "
                    f"{payload.acceptable_max_temperature:.1f}°C)."
                ),
            )
        )

    db.commit()
    loaded = db.scalar(
        select(ColdChainReading)
        .where(ColdChainReading.id == reading.id)
        .options(
            joinedload(ColdChainReading.facility),
            joinedload(ColdChainReading.inventory_batch).joinedload(InventoryBatch.medicine),
        )
    )
    return _serialize_reading(loaded)


def list_cold_chain_readings(
    db: Session,
    facility_id: int | None = None,
    inventory_batch_id: int | None = None,
    alert_status: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> ColdChainReadingListResponse:
    """Retrieve historical time-series cold-chain readings with filtering."""
    stmt = (
        select(ColdChainReading)
        .options(
            joinedload(ColdChainReading.facility),
            joinedload(ColdChainReading.inventory_batch).joinedload(InventoryBatch.medicine),
        )
        .order_by(ColdChainReading.recorded_at.desc(), ColdChainReading.id.desc())
    )
    if facility_id is not None:
        stmt = stmt.where(ColdChainReading.facility_id == facility_id)
    if inventory_batch_id is not None:
        stmt = stmt.where(ColdChainReading.inventory_batch_id == inventory_batch_id)
    if alert_status:
        stmt = stmt.where(ColdChainReading.alert_status == alert_status)
    if start_time is not None:
        stmt = stmt.where(ColdChainReading.recorded_at >= start_time)
    if end_time is not None:
        stmt = stmt.where(ColdChainReading.recorded_at <= end_time)

    readings = db.scalars(stmt).all()
    items = [_serialize_reading(r) for r in readings]
    excursion_count = sum(1 for r in items if r.alert_status in ("WARNING", "CRITICAL"))
    return ColdChainReadingListResponse(
        items=items[offset : offset + limit],
        total=len(items),
        excursion_count=excursion_count,
        limit=limit,
        offset=offset,
    )
