"""Pure frozen Pydantic models for Phase 6.5.1 Opportunity Ranking domain."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mip.signals.models import (
    ConfidenceLevel,
    SeriesIdentity,
    SignalLifecycle,
    SignalType,
)

OPPORTUNITY_RANKING_VERSION = "v1.0"
OpportunityDataOrigin = Literal["synthetic_only", "real_only", "mixed", "unknown"]


class RankingWeightsConfig(BaseModel):
    """Experimental configurable dimension weights (must sum to 1.0)."""

    model_config = ConfigDict(frozen=True)

    niche_quality: float = Field(default=0.35, gt=0.0, le=1.0)
    signal_strength: float = Field(default=0.30, gt=0.0, le=1.0)
    data_coverage: float = Field(default=0.20, gt=0.0, le=1.0)
    competitive_context: float = Field(default=0.15, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_sum(self) -> RankingWeightsConfig:
        total = (
            self.niche_quality
            + self.signal_strength
            + self.data_coverage
            + self.competitive_context
        )
        if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError(f"Weights must sum to 1.0 (got {total:.6f}).")
        return self


class OpportunitySignalInput(BaseModel):
    """Signal input extracted from a persisted DetectedSignalRecord."""

    model_config = ConfigDict(frozen=True)

    signal_id: str = Field(..., min_length=1)
    series_identity: SeriesIdentity
    signal_type: SignalType
    lifecycle_state: SignalLifecycle
    confidence: ConfidenceLevel
    first_detected_at: datetime

    @model_validator(mode="after")
    def _check_tz(self) -> OpportunitySignalInput:
        if self.first_detected_at.tzinfo is None or self.first_detected_at.utcoffset() is None:
            raise ValueError("first_detected_at must be timezone-aware.")
        return self


class OpportunityInput(BaseModel):
    """All evidence inputs for ranking one discovered niche opportunity."""

    model_config = ConfigDict(frozen=True)

    niche_id: str = Field(..., min_length=1)
    niche_slug: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    market_code: str = Field(..., min_length=1)
    niche_score: float | None = Field(default=None, ge=0.0, le=100.0)
    coverage_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    dominant_classification: str | None = None
    signals: list[OpportunitySignalInput] = Field(default_factory=list)
    landscape_market_code: str | None = None
    landscape_confidence: ConfidenceLevel | None = None
    landscape_competitor_count: int | None = Field(default=None, ge=0)
    contains_synthetic_data: bool = False
    contains_real_data: bool = False


class DimensionScore(BaseModel):
    """Score breakdown for one deterministic ranking dimension."""

    model_config = ConfigDict(frozen=True)

    dimension: str
    raw_score: float | None = None
    weight: float
    effective_weight: float | None = None
    weighted_contribution: float | None = None
    available: bool
    note: str = ""


class RankedOpportunity(BaseModel):
    """Deterministic ranked opportunity with full explanation and provenance."""

    model_config = ConfigDict(frozen=True)

    rank: int
    niche_id: str
    niche_slug: str
    title: str
    market_code: str
    composite_score: float | None = None
    available_weight: float
    confidence: ConfidenceLevel
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: OpportunityDataOrigin
    dimensions: list[DimensionScore] = Field(default_factory=list)
    missing_dimensions: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class OpportunityRankingResult(BaseModel):
    """Complete deterministic output of rank_opportunities()."""

    model_config = ConfigDict(frozen=True)

    ranking_version: str = OPPORTUNITY_RANKING_VERSION
    config_hash: str
    generated_at: datetime
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: OpportunityDataOrigin
    opportunities: list[RankedOpportunity] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
