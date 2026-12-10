"""Pydantic schemas for cold-chain temperature readings and excursion alerts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ColdChainReadingCreate(BaseModel):
    facility_id: int = Field(..., gt=0)
    inventory_batch_id: int = Field(..., gt=0)
    temperature: float
    recorded_at: datetime | None = None
    acceptable_min_temperature: float = 2.0
    acceptable_max_temperature: float = 8.0
    sensor_status: str = Field(default="ONLINE", min_length=2, max_length=24)

    @model_validator(mode="after")
    def validate_range(self) -> "ColdChainReadingCreate":
        if self.acceptable_max_temperature <= self.acceptable_min_temperature:
            raise ValueError("acceptable_max_temperature must exceed acceptable_min_temperature.")
        return self


class ColdChainReadingRead(BaseModel):
    id: int
    facility_id: int
    facility_code: str
    facility_name: str
    inventory_batch_id: int
    batch_number: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    temperature: float
    recorded_at: datetime
    acceptable_min_temperature: float
    acceptable_max_temperature: float
    sensor_status: str
    alert_status: str

    model_config = ConfigDict(from_attributes=True)


class ColdChainReadingListResponse(BaseModel):
    items: list[ColdChainReadingRead]
    total: int
    excursion_count: int
    limit: int
    offset: int
