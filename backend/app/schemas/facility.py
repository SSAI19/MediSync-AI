"""Pydantic schemas for healthcare facilities."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FacilityBase(BaseModel):
    facility_code: str = Field(..., min_length=2, max_length=32)
    facility_name: str = Field(..., min_length=2, max_length=160)
    facility_type: str = Field(..., min_length=2, max_length=80)
    address: str = Field(..., min_length=3, max_length=255)
    city: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_person: str = Field(..., min_length=2, max_length=120)
    contact_number: str = Field(..., min_length=5, max_length=40)
    is_active: bool = True


class FacilityRead(FacilityBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FacilitySummary(FacilityRead):
    total_batches: int
    total_stock_units: int
    expiring_soon_batches: int
    low_stock_batches: int
    total_inventory_value: float


class FacilityListResponse(BaseModel):
    items: list[FacilitySummary]
    total: int
    limit: int
    offset: int
