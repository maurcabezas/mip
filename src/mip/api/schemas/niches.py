"""Pydantic schemas for Phase 6.1.2 Niche Discovery API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from mip.niches.comparison import NicheComparisonResult


class DiscoverNichesRequest(BaseModel):
    """Request payload to enqueue a Niche Discovery run."""

    market_code: str | None = Field(default=None, min_length=2, max_length=8)
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "24m"
    idempotency_key: str | None = Field(default=None, max_length=255)


class DiscoverNichesResponse(BaseModel):
    """202 Accepted response when a discovery run is enqueued."""

    run_id: uuid.UUID
    background_job_id: uuid.UUID | None = None
    status: str


class NicheDiscoveryRunResponse(BaseModel):
    """Persisted Niche Discovery run metadata."""

    id: uuid.UUID
    background_job_id: uuid.UUID | None = None
    market_code: str | None = None
    window_code: str
    status: Literal["pending", "running", "succeeded", "failed"]
    candidate_count: int
    discovery_version: str
    scoring_version: str
    config_json: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class NicheMemberResponse(BaseModel):
    """Constituent topic inside a discovered niche."""

    topic_id: uuid.UUID
    topic_slug: str
    topic_title: str
    role: str
    weight: float


class NicheCandidateResponse(BaseModel):
    """Persisted candidate niche snapshot."""

    id: uuid.UUID
    run_id: uuid.UUID
    slug: str
    title: str
    source_cluster_id: uuid.UUID | None = None
    market_code: str
    provider_code: str
    metric_name: str
    metric_scale: str
    granularity: str
    dominant_classification: str
    niche_score: float | None = None
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    breadth_count: int
    coverage_ratio: float
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: Literal["synthetic_only", "real_only", "mixed"]
    missing_dimensions: list[str] = Field(default_factory=list)
    overlapping_niche_slugs: list[str] = Field(default_factory=list)
    evidence_observation_ids: list[int] = Field(default_factory=list)
    insufficient_data_reason: str | None = None
    members: list[NicheMemberResponse] = Field(default_factory=list)
    created_at: datetime


class CreateNicheComparisonRequest(BaseModel):
    """Request payload to create and persist an immutable niche comparison snapshot."""

    niche_ids: list[uuid.UUID] = Field(..., min_length=2)


class NicheComparisonResponse(BaseModel):
    """Persisted immutable niche comparison snapshot."""

    id: uuid.UUID
    comparison_version: str
    compatibility_status: Literal["comparable", "partially_comparable", "not_comparable"]
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: Literal["synthetic_only", "real_only", "mixed"]
    winner_slug: str | None = None
    candidate_niche_ids: list[uuid.UUID] = Field(default_factory=list)
    compared_slugs: list[str] = Field(default_factory=list)
    source_run_ids: list[uuid.UUID] = Field(default_factory=list)
    scoring_versions: dict[str, str] = Field(default_factory=dict)
    result: NicheComparisonResult
    created_at: datetime
