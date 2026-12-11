"""Typed Pydantic domain models for deterministic Market Intelligence Reports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

REPORT_SCHEMA_VERSION = "v1.0"


class RelatedTopicSummary(BaseModel):
    """Domain summary of a related topic within a lexical or semantic cluster."""

    topic_id: uuid.UUID
    title: str
    cluster_label: str
    algorithm: str
    membership_prob: float
    distance_to_centroid: float


class ReportInsight(BaseModel):
    """Single deterministic insight distinguishing indicators from interpretation."""

    category: Literal["trend", "seasonality", "outlier", "opportunity", "cluster", "limitation"]
    title: str
    summary: str
    evidence_kind: Literal["observed", "calculated", "interpreted", "insufficient"]


class ReportSection(BaseModel):
    """Structured report section separating measured/calculated data from narrative."""

    key: str
    title: str
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    insights: list[ReportInsight] = Field(default_factory=list)


class ReportProvenance(BaseModel):
    """Source, series, and observation-level provenance for a report."""

    provider_code: str | None = None
    market_code: str | None = None
    metric_name: str | None = None
    metric_scale: str | None = None
    granularity: str | None = None
    is_synthetic: bool = False
    is_relative_index: bool = False
    history_start: datetime | None = None
    history_end: datetime | None = None
    available_series_count: int = 0
    selected_series_filters: dict[str, str] = Field(default_factory=dict)
    evidence_observation_ids: list[int] = Field(default_factory=list)


class ReportLimitations(BaseModel):
    """Explicit data coverage, missing-dimension, and uncertainty disclosures."""

    requested_window: str
    point_count: int = 0
    expected_points: int = 0
    missing_points: int = 0
    coverage_ratio: float = 0.0
    missing_opportunity_dimensions: list[str] = Field(default_factory=list)
    insufficient_data_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MarketReport(BaseModel):
    """Complete deterministic Market Intelligence Report."""

    report_schema_version: str = REPORT_SCHEMA_VERSION
    topic_id: uuid.UUID
    topic_slug: str
    topic_title: str
    requested_window: str
    generated_at: datetime
    analytics_version: str
    scoring_formula_version: str
    config_version: str
    classification: str | None = None
    classification_confidence: str | None = None
    opportunity_score: float | None = None
    opportunity_confidence: str | None = None
    opportunity_band: str | None = None
    provenance: ReportProvenance
    limitations: ReportLimitations
    sections: list[ReportSection] = Field(default_factory=list)
