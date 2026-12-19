"""Pure frozen Pydantic models for Phase 6.4.1 Early Signal Detection."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SIGNAL_DETECTION_VERSION = "v1.0"

SignalType = Literal[
    "emerging",
    "accelerating",
    "decelerating",
    "declining",
    "anomalous",
    "seasonal_context",
]
SignalLifecycle = Literal["new", "active", "strengthening", "weakening", "resolved", "expired"]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
DataOrigin = Literal["synthetic_only", "real_only", "mixed"]


class SeriesIdentity(BaseModel):
    """Exact time-series identity; incompatible series must never be mixed."""

    model_config = ConfigDict(frozen=True)

    provider_code: str = Field(..., min_length=1)
    market_code: str = Field(..., min_length=1)
    metric_name: str = Field(..., min_length=1)
    metric_scale: str = Field(..., min_length=1)
    granularity: str = Field(..., min_length=1)


class SignalObservationPoint(BaseModel):
    """Single observed point supplied to deterministic signal detection."""

    model_config = ConfigDict(frozen=True)

    observation_id: str = Field(..., min_length=1)
    observed_at: datetime
    value: float
    is_synthetic: bool = False

    @model_validator(mode="after")
    def _validate(self) -> SignalObservationPoint:
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware.")
        if not math.isfinite(self.value):
            raise ValueError("value must be finite.")
        return self


class SignalDetectionConfig(BaseModel):
    """Configurable initial experimental thresholds for signal detection."""

    model_config = ConfigDict(frozen=True)

    min_observations: int = Field(default=12, ge=3)
    min_coverage_ratio: float = Field(default=0.70, ge=0.0, le=1.0)
    short_window: int = Field(default=3, ge=1)
    long_window: int = Field(default=6, ge=2)
    emerging_short_growth_pct: float = Field(default=15.0, gt=0.0)
    emerging_long_growth_pct: float = Field(default=5.0, gt=0.0)
    momentum_delta_pp: float = Field(default=10.0, gt=0.0)
    declining_short_growth_pct: float = Field(default=-15.0, lt=0.0)
    declining_long_growth_pct: float = Field(default=-5.0, lt=0.0)
    anomaly_robust_z: float = Field(default=3.5, gt=0.0)
    seasonal_strength_threshold: float = Field(default=0.4, gt=0.0, le=1.0)
    min_baseline_abs: float = Field(default=1e-6, gt=0.0)

    @model_validator(mode="after")
    def _validate_windows(self) -> SignalDetectionConfig:
        if self.short_window >= self.long_window:
            raise ValueError("short_window must be strictly less than long_window.")
        if self.min_observations < self.long_window * 2:
            raise ValueError("min_observations must be at least 2 * long_window.")
        return self


class DetectedSignal(BaseModel):
    """Evidence-backed deterministic signal detected on one exact series."""

    model_config = ConfigDict(frozen=True)

    signal_type: SignalType
    lifecycle: SignalLifecycle = "new"
    series_identity: SeriesIdentity
    confidence: ConfidenceLevel
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: DataOrigin
    coverage_ratio: float
    short_growth_pct: float | None = None
    long_growth_pct: float | None = None
    robust_z_score: float | None = None
    seasonal_strength: float | None = None
    evidence_observation_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    detection_version: str = SIGNAL_DETECTION_VERSION


class SignalDetectionResult(BaseModel):
    """Complete deterministic output of detect_signals()."""

    model_config = ConfigDict(frozen=True)

    detection_version: str = SIGNAL_DETECTION_VERSION
    series_identity: SeriesIdentity
    observation_count: int
    coverage_ratio: float
    confidence: ConfidenceLevel
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: DataOrigin
    signals: list[DetectedSignal] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
