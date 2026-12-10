"""Pydantic schemas for Phase 2 provider, ingestion, observation, and evidence APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from mip.providers.base import ProviderCapabilities, ProviderHealth


class ProviderSummaryResponse(BaseModel):
    """Public provider metadata (zero secrets)."""

    code: str
    name: str
    tier: str
    is_enabled: bool
    capabilities: ProviderCapabilities
    health: ProviderHealth


class EnqueueCollectionRequest(BaseModel):
    """Request to enqueue a background provider collection job."""

    provider_code: str
    keywords: list[str] = Field(default_factory=list)
    market_code: str = "GLOBAL"
    granularity: Literal["daily", "weekly", "monthly"] = "daily"
    feed_urls: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None
    priority: int = 0


class EnqueueJobResponse(BaseModel):
    """Response after enqueueing a background job."""

    enqueued: bool
    background_job_id: uuid.UUID | None = None


class IngestionRunResponse(BaseModel):
    """Summary of a synchronous CSV import or sample seed run."""

    collection_job_id: uuid.UUID
    items_raw: int
    items_norm: int
    items_skipped: int
    items_quarantined: int


class ObservationResponse(BaseModel):
    """Canonical UTC numerical observation."""

    id: int
    metric_name: str
    metric_scale: str
    value: float
    granularity: str
    observed_at: datetime
    collected_at: datetime
    revision_seq: int


class ContentEvidenceResponse(BaseModel):
    """Normalised RSS/Atom content evidence."""

    id: uuid.UUID
    feed_url: str
    external_entry_id: str
    title: str
    canonical_url: str
    summary_text: str | None
    categories: list[Any]
    published_at: datetime | None
    collected_at: datetime
