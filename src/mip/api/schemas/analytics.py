"""Pydantic schemas for Phase 3 analytics, opportunity scoring, and clustering APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from mip.analytics.timeseries import TimeSeriesMetrics


class AnalyticsJobRequest(BaseModel):
    """Request payload to enqueue an asynchronous analytics or clustering job."""

    job_type: Literal["run_analytics", "run_clustering"] = "run_analytics"
    topic_ids: list[uuid.UUID] = Field(default_factory=list)
    market_code: str | None = None
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "12m"
    priority: int = Field(default=0, ge=-10, le=100)
    idempotency_key: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _validate_job_fields(self) -> AnalyticsJobRequest:
        if self.job_type == "run_clustering" and (self.topic_ids or self.market_code is not None):
            raise ValueError("topic_ids and market_code are not supported for run_clustering.")
        return self


class AnalyticsJobStatusResponse(BaseModel):
    """Status of a queued or completed analytics background job."""

    job_id: uuid.UUID
    job_type: str
    status: str
    attempts: int
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class TopicResponse(BaseModel):
    """Market topic summary."""

    id: uuid.UUID
    slug: str
    title: str
    description: str | None = None
    status: str
    created_at: datetime


class TrendClassificationResponse(BaseModel):
    """Deterministic trend classification and statistical metrics."""

    id: uuid.UUID
    topic_id: uuid.UUID
    market_id: uuid.UUID
    window_code: str
    classification: str
    confidence: str
    analytics_version: str
    config_version: str
    metrics_json: dict[str, Any]
    computed_at: datetime


class OpportunityScoreResponse(BaseModel):
    """Deterministic, explainable 0-100 market opportunity score."""

    id: uuid.UUID
    topic_id: uuid.UUID
    market_id: uuid.UUID
    window_code: str
    total_score: float | None = None
    confidence: str
    formula_version: str
    config_version: str
    dimensions_json: dict[str, Any]
    missing_dimensions: list[str]
    computed_at: datetime


class TopicDetailResponse(BaseModel):
    """Topic with its persisted trend classifications and opportunity scores."""

    topic: TopicResponse
    trends: list[TrendClassificationResponse]
    opportunities: list[OpportunityScoreResponse]


class ClusterMemberResponse(BaseModel):
    """Member topic inside a semantic cluster."""

    subject_type: str
    subject_id: uuid.UUID
    distance_to_centroid: float
    membership_prob: float


class SemanticClusterResponse(BaseModel):
    """Semantic cluster with algorithm provenance and members."""

    id: uuid.UUID
    run_id: uuid.UUID
    label: str
    algorithm: str
    algorithm_version: str
    config_json: dict[str, Any]
    coherence_score: float | None = None
    member_count: int
    members: list[ClusterMemberResponse]
    created_at: datetime


class SeriesDescriptorResponse(BaseModel):
    """Metadata describing a single compatible observation series."""

    provider_code: str
    market_code: str
    metric_name: str
    metric_scale: str
    granularity: Literal["daily", "weekly", "monthly"]
    is_relative_index: bool
    is_synthetic: bool
    point_count: int
    history_start: datetime
    history_end: datetime


class MovingAverageConfigResponse(BaseModel):
    """Explicit moving-average window and EMA configuration."""

    sma_short_window: int
    sma_long_window: int
    ema_span: int
    ema_init: Literal["first_observation"] = "first_observation"


class TimeSeriesPointResponse(BaseModel):
    """Single historical observation point with optional moving-average overlays."""

    observation_id: int
    observed_at: datetime
    value: float
    sma_short: float | None = None
    sma_long: float | None = None
    ema: float | None = None
    is_outlier: bool = False


class TopicTimeSeriesResponse(BaseModel):
    """Topic historical time series with strict provider/metric/market isolation."""

    topic: TopicResponse
    requested_window: str
    available_series: list[SeriesDescriptorResponse]
    selected_series: SeriesDescriptorResponse | None = None
    moving_average_config: MovingAverageConfigResponse | None = None
    metrics: TimeSeriesMetrics | None = None
    points: list[TimeSeriesPointResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
