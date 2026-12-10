"""Pydantic schemas for medicines."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MedicineBase(BaseModel):
    medicine_code: str = Field(..., min_length=2, max_length=40)
    medicine_name: str = Field(..., min_length=2, max_length=160)
    generic_name: str = Field(..., min_length=2, max_length=160)
    category: str = Field(..., min_length=2, max_length=80)
    dosage_form: str = Field(..., min_length=2, max_length=60)
    strength: str = Field(..., min_length=1, max_length=60)
    unit_of_measure: str = Field(..., min_length=1, max_length=40)
    requires_cold_chain: bool = False
    minimum_stock_level: int = Field(..., ge=0)
    safety_stock_level: int = Field(..., ge=0)
    standard_supplier_lead_time: int = Field(..., ge=1, le=365)


class MedicineRead(MedicineBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MedicineWithStock(MedicineRead):
    total_available_units: int
    total_reserved_units: int
    batch_count: int
    facilities_stocking: int
    nearest_expiry_date: str | None = None


class MedicineListResponse(BaseModel):
    items: list[MedicineWithStock]
    total: int
    limit: int
    offset: int
