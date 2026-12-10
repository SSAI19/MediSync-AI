"""Pydantic schemas for Phase 3 predictive intelligence, redistribution, procurement, and simulation."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RiskLevel = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]
DataStatus = Literal["SUFFICIENT", "INSUFFICIENT_DATA"]
TrendDirection = Literal["INCREASING", "DECREASING", "STABLE"]
ExpiryWindow = Literal["EXPIRED", "WITHIN_7_DAYS", "WITHIN_30_DAYS", "WITHIN_60_DAYS", "BEYOND_60_DAYS"]
ProposalStatus = Literal[
    "PENDING_APPROVAL",
    "APPROVED",
    "IN_TRANSIT",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
]
ProcurementStatus = Literal[
    "PENDING_APPROVAL",
    "APPROVED",
    "REJECTED",
    "SUPERSEDED",
]


class ForecastItem(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str
    usable_stock: int
    reserved_stock: int
    lookback_days: int
    recorded_days: int
    missing_days: int = 0
    zero_consumption_days: int = 0
    historical_total_consumed: int
    average_daily_consumption: float
    weighted_moving_average_daily: float
    forecast_daily_demand: float
    horizon_days: int = 30
    projected_demand: float | None = None
    forecast_7d: float
    forecast_14d: float
    forecast_30d: float
    days_of_stock_remaining: float | None = None
    estimated_stockout_date: date | None = None
    spike_days_detected: int
    confidence_level: ConfidenceLevel
    reliability_score: float
    data_status: DataStatus = "SUFFICIENT"
    trend_direction: TrendDirection = "STABLE"
    is_prediction: Literal[True] = True
    history_start_date: date
    history_end_date: date
    forecast_start_date: date
    forecast_end_date: date
    forecast_method: str
    explanation: str


class ForecastListResponse(BaseModel):
    horizon_days: int = 30
    history_start_date: date
    history_end_date: date
    forecast_start_date: date
    forecast_end_date: date
    prediction_notice: str = (
        "Predicted demand derived from historical consumption records (not actual dispensing)."
    )
    items: list[ForecastItem]
    total: int
    limit: int
    offset: int


class StockoutRiskItem(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str
    current_usable_quantity: int
    reserved_quantity: int
    only_expired_stock: bool = False
    safety_stock_level: int
    standard_supplier_lead_time: int
    average_daily_consumption: float
    forecast_daily_demand: float
    days_of_stock: float | None = None
    expected_stockout_date: date | None = None
    projected_shortage_quantity: int = 0
    incoming_quantity: int
    earliest_incoming_arrival: date | None = None
    incoming_arrives_before_stockout: bool | None = None
    has_delayed_shipment: bool = False
    data_status: DataStatus = "SUFFICIENT"
    risk_level: RiskLevel
    explanation: str


class StockoutRiskListResponse(BaseModel):
    analysis_date: date
    items: list[StockoutRiskItem]
    total: int
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    limit: int
    offset: int


class MedicineRiskSummary(BaseModel):
    medicine_id: int
    medicine_code: str
    medicine_name: str
    category: str
    highest_risk_level: RiskLevel
    facilities_at_critical_or_high_risk: int
    total_usable_network_stock: int
    total_incoming_stock: int
    facility_risks: list[StockoutRiskItem]


class MedicineRiskListResponse(BaseModel):
    items: list[MedicineRiskSummary]
    total: int
    limit: int
    offset: int


class BatchExpiryAlert(BaseModel):
    batch_id: int
    batch_number: str
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str = "units"
    batch_status: str
    available_quantity: int
    reserved_quantity: int
    expiry_date: date
    days_until_expiry: int
    expiry_window: ExpiryWindow = "BEYOND_60_DAYS"
    fefo_rank: int
    facility_daily_demand: float
    expected_consumption_before_expiry: int
    estimated_excess_quantity: int
    potential_wastage_quantity: int
    expiry_risk_level: Literal["EXPIRED", "CRITICAL", "HIGH", "MEDIUM", "LOW"]
    is_transfer_eligible: bool
    restriction_reason: str | None = None


class ExpiryAlertListResponse(BaseModel):
    analysis_date: date
    window_days: int
    expired_count: int = 0
    within_7_days_count: int = 0
    within_30_days_count: int = 0
    within_60_days_count: int = 0
    total_quantity_at_risk: int = 0
    total_potential_wastage_units: int
    items: list[BatchExpiryAlert]
    total: int
    limit: int
    offset: int


class AttentionMedicineItem(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    attention_reasons: list[str]
    stockout_risk_level: RiskLevel
    days_of_stock: float | None = None
    expected_stockout_date: date | None = None
    projected_shortage_quantity: int = 0
    expiring_quantity_at_risk: int = 0
    earliest_expiry_date: date | None = None


class AnalyticsSummaryResponse(BaseModel):
    analysis_date: date
    history_window_days: int
    total_combinations_analyzed: int
    critical_stockout_risks: int
    high_stockout_risks: int
    medium_stockout_risks: int
    low_stockout_risks: int
    medicines_approaching_stockout: int
    expired_batches: int
    expiring_within_7_days: int
    expiring_within_30_days: int
    expiring_within_60_days: int
    total_expiring_batches: int
    total_quantity_at_expiry_risk: int
    total_potential_wastage_units: int
    medicines_requiring_attention: list[AttentionMedicineItem]


class RejectedDonorAlternative(BaseModel):
    donor_facility_id: int
    donor_facility_code: str
    donor_facility_name: str
    receiver_facility_id: int | None = None
    receiver_facility_code: str | None = None
    medicine_id: int | None = None
    medicine_code: str | None = None
    batch_number: str | None = None
    rejection_reason: str


class ShortageFacilitySummary(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str
    usable_stock: int
    reserved_stock: int
    safety_stock_level: int
    forecast_daily_demand: float
    days_of_stock: float | None = None
    expected_stockout_date: date | None = None
    incoming_quantity: int
    projected_shortage_quantity: int
    risk_level: RiskLevel


class SurplusDonorSummary(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str
    usable_stock: int
    reserved_stock: int
    safety_stock_level: int
    transferable_quantity: int
    eligible_batch_count: int


class RedistributionProposalRead(BaseModel):
    id: int | None = None
    donor_facility_id: int
    donor_facility_code: str
    donor_facility_name: str
    receiver_facility_id: int
    receiver_facility_code: str
    receiver_facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str = "units"
    batch_id: int | None = None
    batch_number: str | None = None
    batch_expiry_date: date | None = None
    recommended_quantity: int
    donor_stock_before: int
    donor_stock_after: int
    donor_safety_stock: int = 0
    receiver_stock_before: int
    receiver_stock_after: int
    receiver_forecast_daily_demand: float = 0.0
    expected_shortage_date: date | None = None
    transport_duration_days: int
    estimated_arrival_date: date
    expiry_suitability: str
    priority: str
    risk_level: str = "MEDIUM"
    eligibility_status: str = "ELIGIBLE"
    approval_status: str
    reason: str
    rejected_alternatives: list[RejectedDonorAlternative] = []
    created_at: datetime | None = None
    approved_at: datetime | None = None
    dispatch_date: date | None = None
    received_date: date | None = None
    dispatched_quantity: int | None = None
    received_quantity: int | None = None

    model_config = ConfigDict(from_attributes=True)


class RedistributionListResponse(BaseModel):
    items: list[RedistributionProposalRead]
    total: int
    limit: int
    offset: int
    shortage_facilities: list[ShortageFacilitySummary] = []
    surplus_donors: list[SurplusDonorSummary] = []
    rejected_recommendations: list[RejectedDonorAlternative] = []


class RedistributionGenerateRequest(BaseModel):
    facility_id: int | None = Field(default=None, gt=0)
    medicine_id: int | None = Field(default=None, gt=0)


class RedistributionGenerateResponse(BaseModel):
    generated_count: int
    skipped_duplicate_count: int
    rejected_count: int
    items: list[RedistributionProposalRead]
    shortage_facilities: list[ShortageFacilitySummary] = []
    surplus_donors: list[SurplusDonorSummary] = []
    rejected_recommendations: list[RejectedDonorAlternative] = []


class TransferActionRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=255)


class ProcurementRecommendationRead(BaseModel):
    id: int | None = None
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    unit_of_measure: str = "units"
    current_usable_stock: int
    reserved_stock: int
    incoming_shipments_stock: int
    approved_incoming_transfers: int
    effective_inventory_position: int
    average_daily_consumption: float = 0.0
    forecasted_daily_demand: float
    forecasted_lead_time_demand: float
    review_period_days: int = 14
    review_period_demand: float = 0.0
    minimum_stock_level: int = 0
    safety_stock_level: int
    reorder_point: int
    target_stock_level: int
    suggested_quantity: int
    supplier_lead_time: int
    stockout_risk: RiskLevel = "LOW"
    urgency: RiskLevel = "MEDIUM"
    recommendation_reason: str
    status: str
    decision_notes: str | None = None
    reviewed_by_user_id: int | None = None
    reviewed_at: datetime | None = None
    created_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class ProcurementListResponse(BaseModel):
    items: list[ProcurementRecommendationRead]
    total: int
    limit: int
    offset: int


class ProcurementGenerateRequest(BaseModel):
    facility_id: int | None = Field(default=None, gt=0)
    medicine_id: int | None = Field(default=None, gt=0)
    lookback_days: int = Field(default=30, ge=7, le=90)
    review_period_days: int = Field(default=14, ge=1, le=60)


class ProcurementEvaluationNotice(BaseModel):
    facility_id: int
    facility_code: str
    medicine_id: int
    medicine_code: str
    outcome: Literal["INSUFFICIENT_DATA", "ZERO_DEMAND", "ADEQUATE_STOCK", "DUPLICATE_SKIPPED"]
    reason: str


class ProcurementGenerateResponse(BaseModel):
    generated_count: int
    superseded_count: int
    skipped_duplicate_count: int
    insufficient_data_count: int
    items: list[ProcurementRecommendationRead]
    notices: list[ProcurementEvaluationNotice] = []


class ProcurementDecisionRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=500)


class ProcurementSummaryResponse(BaseModel):
    total_recommendations: int
    pending_count: int
    approved_count: int
    rejected_count: int
    superseded_count: int
    critical_pending_count: int
    high_pending_count: int
    medium_pending_count: int
    low_pending_count: int
    total_suggested_quantity: int
    total_approved_quantity: int
    facilities_impacted: int


class WhatIfSimulationRequest(BaseModel):
    facility_id: int | None = Field(default=None, gt=0)
    medicine_id: int | None = Field(default=None, gt=0)
    demand_multiplier: float = Field(default=1.0, gt=0.0, le=10.0)
    shipment_delay_days: int = Field(default=0, ge=0, le=180)
    lead_time_override_days: int | None = Field(default=None, ge=1, le=365)
    lead_time_delta_days: int = Field(default=0, ge=-30, le=180)

    @model_validator(mode="after")
    def check_lead_time_options(self) -> "WhatIfSimulationRequest":
        if self.lead_time_override_days is not None and self.lead_time_delta_days != 0:
            raise ValueError(
                "Provide either lead_time_override_days or lead_time_delta_days, not both."
            )
        return self


class SimulatedFacilityMedicineOutcome(BaseModel):
    facility_id: int
    facility_code: str
    facility_name: str
    medicine_id: int
    medicine_code: str
    medicine_name: str
    current_usable_stock: int
    baseline_daily_demand: float
    simulated_daily_demand: float
    baseline_days_of_stock: float | None = None
    simulated_days_of_stock: float | None = None
    baseline_stockout_date: date | None = None
    simulated_stockout_date: date | None = None
    baseline_risk_level: RiskLevel
    simulated_risk_level: RiskLevel
    baseline_incoming_arrival: date | None = None
    simulated_incoming_arrival: date | None = None
    incoming_arrives_before_simulated_stockout: bool | None = None
    risk_worsened: bool
    explanation: str


class WhatIfSimulationResponse(BaseModel):
    is_simulated: Literal[True] = True
    simulation_disclaimer: str = (
        "Hypothetical simulation results only. No database inventory, shipment, or recommendation records were modified."
    )
    parameters: WhatIfSimulationRequest
    total_evaluated: int
    risk_worsened_count: int
    items: list[SimulatedFacilityMedicineOutcome]
