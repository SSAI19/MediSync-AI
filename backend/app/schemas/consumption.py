"""Pydantic schemas for historical consumption records."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class ConsumptionRecordRead(BaseModel):
    id: int
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    consumption_date: date
    quantity_consumed: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DailyConsumptionPoint(BaseModel):
    consumption_date: date
    total_consumed: int


class ConsumptionAnalyticsResponse(BaseModel):
    daily_totals: list[DailyConsumptionPoint]
    records: list[ConsumptionRecordRead]
    total_records: int
    total_consumed_units: int
    average_daily_consumption: float
    limit: int
    offset: int
