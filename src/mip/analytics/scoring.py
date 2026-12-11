"""Explainable 0-100 market opportunity scoring (MIP-ANL-002)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from mip.analytics.classification import ConfidenceLevel, TrendClassificationResult
from mip.analytics.config import SCORING_FORMULA_VERSION, ScoringWeights
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.timeseries import TimeSeriesMetrics


class OpportunityInputs(BaseModel):
    """Optional external/contextual inputs for opportunity scoring."""

    provider_count: int = 1
    market_count: int = 1
    competition_score: float | None = Field(default=None, ge=0.0, le=100.0)
    commercial_score: float | None = Field(default=None, ge=0.0, le=100.0)
    suitability_score: float | None = Field(default=None, ge=0.0, le=100.0)


class OpportunityScoreResult(BaseModel):
    """Deterministic, auditable opportunity score with full component breakdown."""

    total_score: float | None = None
    confidence: ConfidenceLevel
    score_band: Literal["strong", "promising", "moderate", "weak", "insufficient"] = "insufficient"
    formula_version: str = SCORING_FORMULA_VERSION
    config_version: str = "v1.0"
    raw_inputs: dict[str, float | int | str | bool | None] = Field(default_factory=dict)
    normalized_subscores: dict[str, float | None] = Field(default_factory=dict)
    effective_weights: dict[str, float] = Field(default_factory=dict)
    contributions: dict[str, float] = Field(default_factory=dict)
    missing_dimensions: list[str] = Field(default_factory=list)
    evidence_ids: list[int] = Field(default_factory=list)
    insufficient_data_reason: str | None = None


def _clip(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def compute_opportunity_score(
    ts: TimeSeriesMetrics,
    seasonality: SeasonalityResult,
    classification: TrendClassificationResult,
    *,
    inputs: OpportunityInputs | None = None,
    weights: ScoringWeights | None = None,
    config_version: str = "v1.0",
) -> OpportunityScoreResult:
    """Compute deterministic 0-100 opportunity score without inventing missing competition."""
    w = weights or ScoringWeights()
    ctx = inputs or OpportunityInputs()

    if classification.confidence == "INSUFFICIENT" or ts.point_count == 0:
        return OpportunityScoreResult(
            total_score=None,
            confidence="INSUFFICIENT",
            score_band="insufficient",
            config_version=config_version,
            missing_dimensions=["demand", "momentum", "competition", "evidence"],
            evidence_ids=ts.evidence_observation_ids,
            insufficient_data_reason=classification.insufficient_data_reason
            or "Insufficient historical observations.",
        )

    # Demand subscore (0-100): relative indices stay bounded 0-100; absolute counts log-scaled.
    if ts.is_relative_index:
        demand_score = _clip(ts.median)
    else:
        import math

        demand_score = _clip((math.log10(max(1.0, ts.median) + 1.0) / 5.0) * 100.0)

    growth = ts.growth_rate_pct or 0.0
    momentum_score = _clip(50.0 + growth)
    seasonality_fit = (
        _clip(60.0 + seasonality.seasonal_strength * 40.0)
        if seasonality.is_seasonal
        else (50.0 if classification.classification == "Evergreen" else 35.0)
    )
    cv = ts.volatility_cv if ts.volatility_cv is not None else 1.0
    evergreen_score = _clip((1.0 - min(1.0, cv)) * 100.0)
    geo_score = _clip(min(100.0, 40.0 + ctx.market_count * 20.0))
    evidence_score = _clip(
        min(100.0, ts.coverage_ratio * 60.0 + min(40.0, ctx.provider_count * 15.0))
    )

    subscores: dict[str, float | None] = {
        "demand": round(demand_score, 2),
        "momentum": round(momentum_score, 2),
        "seasonality_fit": round(seasonality_fit, 2),
        "evergreen": round(evergreen_score, 2),
        "competition": round(ctx.competition_score, 2)
        if ctx.competition_score is not None
        else None,
        "commercial": round(ctx.commercial_score, 2) if ctx.commercial_score is not None else None,
        "suitability": round(ctx.suitability_score, 2)
        if ctx.suitability_score is not None
        else None,
        "geo_demand": round(geo_score, 2),
        "evidence": round(evidence_score, 2),
    }
    base_weights: dict[str, float] = {
        "demand": w.demand,
        "momentum": w.momentum,
        "seasonality_fit": w.seasonality_fit,
        "evergreen": w.evergreen,
        "competition": w.competition,
        "commercial": w.commercial,
        "suitability": w.suitability,
        "geo_demand": w.geo_demand,
        "evidence": w.evidence,
    }

    missing = [k for k, v in subscores.items() if v is None]
    available_weight = sum(base_weights[k] for k, v in subscores.items() if v is not None)
    if (
        subscores["demand"] is None
        or subscores["evidence"] is None
        or available_weight < w.min_available_weight
    ):
        return OpportunityScoreResult(
            total_score=None,
            confidence="INSUFFICIENT",
            score_band="insufficient",
            config_version=config_version,
            normalized_subscores=subscores,
            missing_dimensions=missing,
            evidence_ids=ts.evidence_observation_ids,
            insufficient_data_reason="Available dimension weight below minimum threshold (0.50).",
        )

    effective_weights = {
        k: round(base_weights[k] / available_weight, 6)
        for k, v in subscores.items()
        if v is not None
    }
    contributions = {
        k: round(effective_weights[k] * float(subscores[k]), 4)  # type: ignore[arg-type]
        for k in effective_weights
    }
    total = round(_clip(sum(contributions.values())), 2)

    conf = classification.confidence
    if subscores["competition"] is None and conf == "HIGH":
        conf = "MEDIUM"

    if total >= 80.0:
        band: Literal["strong", "promising", "moderate", "weak", "insufficient"] = "strong"
    elif total >= 60.0:
        band = "promising"
    elif total >= 40.0:
        band = "moderate"
    else:
        band = "weak"

    return OpportunityScoreResult(
        total_score=total,
        confidence=conf,
        score_band=band,
        config_version=config_version,
        raw_inputs={
            "median": ts.median,
            "growth_rate_pct": ts.growth_rate_pct,
            "volatility_cv": ts.volatility_cv,
            "seasonal_strength": seasonality.seasonal_strength,
            "is_relative_index": ts.is_relative_index,
            "coverage_ratio": ts.coverage_ratio,
            "provider_count": ctx.provider_count,
            "market_count": ctx.market_count,
        },
        normalized_subscores=subscores,
        effective_weights=effective_weights,
        contributions=contributions,
        missing_dimensions=missing,
        evidence_ids=ts.evidence_observation_ids,
    )
