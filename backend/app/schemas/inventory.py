"""Pydantic schemas for inventory batches, stock updates, and network summaries."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ExpiryStatus = Literal["EXPIRED", "EXPIRING_SOON", "WARNING", "HEALTHY"]
StockStatus = Literal["OUT_OF_STOCK", "LOW_STOCK", "ADEQUATE"]


class InventoryBatchBase(BaseModel):
    facility_id: int = Field(..., gt=0)
    medicine_id: int = Field(..., gt=0)
    batch_number: str = Field(..., min_length=3, max_length=64)
    manufacturing_date: date
    expiry_date: date
    received_date: date
    initial_quantity: int = Field(..., ge=0)
    available_quantity: int = Field(..., ge=0)
    reserved_quantity: int = Field(default=0, ge=0)
    unit_cost: float = Field(..., ge=0)
    storage_location: str = Field(..., min_length=2, max_length=80)
    batch_status: str = Field(default="ACTIVE", min_length=2, max_length=32)

    @model_validator(mode="after")
    def validate_dates_and_quantities(self) -> "InventoryBatchBase":
        if self.expiry_date <= self.manufacturing_date:
            raise ValueError("expiry_date must be later than manufacturing_date.")
        if self.received_date < self.manufacturing_date:
            raise ValueError("received_date cannot be earlier than manufacturing_date.")
        if self.available_quantity + self.reserved_quantity > self.initial_quantity:
            raise ValueError(
                "available_quantity + reserved_quantity cannot exceed initial_quantity."
            )
        return self


class InventoryBatchCreate(InventoryBatchBase):
    pass


class InventoryAdjustmentRequest(BaseModel):
    available_delta: int = 0
    reserved_delta: int = 0
    reason: str = Field(..., min_length=3, max_length=255)
    user_id: int | None = Field(default=None, gt=0)


class InventoryBatchRead(InventoryBatchBase):
    id: int
    facility_code: str
    facility_name: str
    medicine_code: str
    medicine_name: str
    generic_name: str
    medicine_category: str
    unit_of_measure: str
    requires_cold_chain: bool
    minimum_stock_level: int
    safety_stock_level: int
    standard_supplier_lead_time: int
    days_until_expiry: int
    expiry_status: ExpiryStatus
    stock_status: StockStatus
    total_value: float
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InventoryListResponse(BaseModel):
    items: list[InventoryBatchRead]
    total: int
    limit: int
    offset: int


class FacilityStockBreakdown(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    total_units: int
    batch_count: int
    expiring_soon_count: int
    low_stock_count: int
    inventory_value: float


class CategoryStockBreakdown(BaseModel):
    category: str
    total_units: int
    batch_count: int


class InventorySummaryResponse(BaseModel):
    total_facilities: int
    total_medicines: int
    total_batches: int
    total_stock_units: int
    total_inventory_value: float
    expired_batches: int
    expiring_within_30_days: int
    expiring_within_90_days: int
    low_stock_batches: int
    active_incoming_shipments: int
    cold_chain_excursions: int
    unread_notifications: int
    pending_transfer_proposals: int
    pending_procurement_recommendations: int
    stock_by_facility: list[FacilityStockBreakdown]
    stock_by_category: list[CategoryStockBreakdown]
