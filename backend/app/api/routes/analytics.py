"""Protected predictive intelligence & inventory risk API endpoints."""

from enum import IntEnum

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, resolve_facility_scope
from app.db.session import get_db
from app.models import User
from app.schemas.intelligence import (
    AnalyticsSummaryResponse,
    ExpiryAlertListResponse,
    ForecastListResponse,
    RiskLevel,
    StockoutRiskListResponse,
)
from app.services.analytics_summary_service import get_analytics_summary
from app.services.expiry_service import list_expiry_alerts
from app.services.forecasting_service import list_forecasts
from app.services.risk_service import list_facility_stockout_risks

router = APIRouter(prefix="/analytics", tags=["Predictive Analytics"])


class HorizonDays(IntEnum):
    SEVEN = 7
    FOURTEEN = 14
    THIRTY = 30


class ExpiryWindowDays(IntEnum):
    SEVEN = 7
    THIRTY = 30
    SIXTY = 60


@router.get("/forecast", response_model=ForecastListResponse)
def get_consumption_forecasts(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    horizon_days: HorizonDays = Query(default=HorizonDays.THIRTY),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ForecastListResponse:
    """Return deterministic demand forecasts across 7, 14, or 30-day horizons."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_forecasts(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        horizon_days=int(horizon_days),
        limit=limit,
        offset=offset,
    )


@router.get("/stockout-risks", response_model=StockoutRiskListResponse)
def get_stockout_risks(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    risk_level: RiskLevel | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StockoutRiskListResponse:
    """Return deterministic stockout predictions and risk classifications."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_facility_stockout_risks(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        risk_level=risk_level,
        limit=limit,
        offset=offset,
    )


@router.get("/expiry-risks", response_model=ExpiryAlertListResponse)
def get_expiry_risks(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    days: ExpiryWindowDays = Query(default=ExpiryWindowDays.THIRTY),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExpiryAlertListResponse:
    """Return FEFO-ordered expiry intelligence within 7, 30, or 60 days."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return list_expiry_alerts(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
        max_days_to_expiry=int(days),
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=AnalyticsSummaryResponse)
def get_predictive_summary(
    facility_id: int | None = Query(default=None, gt=0),
    medicine_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalyticsSummaryResponse:
    """Return aggregate predictive intelligence KPIs and medicines requiring attention."""
    scoped_facility_id = resolve_facility_scope(current_user, facility_id)
    return get_analytics_summary(
        db=db,
        facility_id=scoped_facility_id,
        medicine_id=medicine_id,
    )
