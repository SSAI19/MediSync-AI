"""Centralized thresholds and configuration constants for predictive analytics services."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ForecastingThresholds:
    """Parameters governing deterministic demand forecasting."""

    default_lookback_days: int = 30
    supported_horizons: tuple[int, ...] = (7, 14, 30)
    min_reliable_recorded_days: int = 5
    wma_recent_7d_weight: float = 0.50
    wma_prior_7d_weight: float = 0.30
    wma_older_weight: float = 0.20
    spike_std_multiplier: float = 2.0
    trend_delta_ratio: float = 0.10


@dataclass(frozen=True)
class StockoutRiskThresholds:
    """Centralized thresholds for stockout risk classification."""

    razor_thin_buffer_days: float = 2.0
    critical_min_days: float = 3.0
    critical_lead_time_fraction: float = 0.5
    medium_buffer_extra_days: int = 7
    medium_safety_stock_multiplier: float = 1.25
    shortage_evaluation_horizon_days: int = 30


@dataclass(frozen=True)
class ExpiryRiskThresholds:
    """Centralized day-window thresholds for FEFO expiry intelligence."""

    critical_days: int = 7
    high_days: int = 30
    medium_days: int = 60
    min_transfer_remaining_days: int = 3


@dataclass(frozen=True)
class RedistributionThresholds:
    """Centralized safety and transport thresholds for redistribution."""

    min_post_arrival_shelf_life_days: int = 3
    tier1_distance_km: float = 250.0
    tier2_distance_km: float = 450.0
    km_per_extra_day: float = 250.0
    max_transport_days: int = 10


@dataclass(frozen=True)
class ProcurementThresholds:
    """Centralized deterministic planning parameters for procurement recommendations."""

    default_lookback_days: int = 30
    default_review_period_days: int = 14
    critical_min_days: float = 3.0
    critical_lead_time_fraction: float = 0.5
    medium_extra_buffer_days: int = 7
    medium_reorder_ratio: float = 0.85


FORECAST_CONFIG = ForecastingThresholds()
STOCKOUT_RISK_CONFIG = StockoutRiskThresholds()
EXPIRY_RISK_CONFIG = ExpiryRiskThresholds()
REDISTRIBUTION_CONFIG = RedistributionThresholds()
PROCUREMENT_CONFIG = ProcurementThresholds()
