"""Versioned analytics configuration, thresholds, and scoring weights (MIP-ANL-001/002)."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

ANALYTICS_VERSION = "v1.0"
SCORING_FORMULA_VERSION = "v1.0"
CLUSTERING_VERSION = "v1.0"


class AnalyticsThresholds(BaseModel):
    """Configurable deterministic thresholds for time-series, seasonality, and classification."""

    min_points: int = Field(default=10, ge=3)
    min_coverage_ratio: float = Field(default=0.80, gt=0.0, le=1.0)
    min_seasonality_months: int = Field(default=24, ge=24)
    min_seasonality_cycles: int = Field(default=2, ge=2)
    seasonal_strength_threshold: float = Field(default=0.60, ge=0.0, le=1.0)
    evergreen_max_seasonal_strength: float = Field(default=0.40, ge=0.0, le=1.0)
    evergreen_max_cv: float = Field(default=0.35, gt=0.0)
    volatile_min_cv: float = Field(default=0.60, gt=0.0)
    emerging_min_growth_pct: float = Field(default=15.0, gt=0.0)
    rising_min_growth_pct: float = Field(default=5.0, gt=0.0)
    declining_max_growth_pct: float = Field(default=-15.0, lt=0.0)
    anomaly_mad_zscore: float = Field(default=3.5, gt=0.0)
    baseline_epsilon: float = Field(default=1e-3, gt=0.0)


class ScoringWeights(BaseModel):
    """Default 9-dimension weights from MIP-ANL-002 (must sum to 1.0)."""

    demand: float = 0.20
    momentum: float = 0.15
    seasonality_fit: float = 0.10
    evergreen: float = 0.15
    competition: float = 0.15
    commercial: float = 0.10
    suitability: float = 0.05
    geo_demand: float = 0.05
    evidence: float = 0.05
    min_available_weight: float = 0.50

    @model_validator(mode="after")
    def _validate_sum(self) -> ScoringWeights:
        total = (
            self.demand
            + self.momentum
            + self.seasonality_fit
            + self.evergreen
            + self.competition
            + self.commercial
            + self.suitability
            + self.geo_demand
            + self.evidence
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"ScoringWeights must sum to 1.0, got {total:.6f}")
        return self


class ClusteringConfig(BaseModel):
    """Deterministic clustering configuration."""

    embedding_similarity_threshold: float = Field(default=0.78, ge=0.0, le=1.0)
    lexical_similarity_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    algorithm_version: str = CLUSTERING_VERSION
