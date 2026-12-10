"""Pydantic schemas for incoming shipments."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class IncomingShipmentRead(BaseModel):
    id: int
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    standard_supplier_lead_time: int
    batch_number: str
    expected_quantity: int
    expected_arrival_date: date
    actual_arrival_date: date | None = None
    supplier_name: str
    shipment_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ShipmentListResponse(BaseModel):
    items: list[IncomingShipmentRead]
    total: int
    limit: int
    offset: int
