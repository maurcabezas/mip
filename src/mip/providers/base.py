"""Common BaseProvider contract and typed data-exchange records (ADR-007, ADR-014)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderTier = Literal["core_public", "optional_api", "optional_mcp", "manual_import"]
OutputKind = Literal["numerical", "content_evidence"]
MetricScale = Literal["relative_index", "absolute_count", "growth_pct", "currency_amount"]
HealthState = Literal["healthy", "degraded", "unhealthy", "unconfigured"]


class ProviderCapabilities(BaseModel):
    """Declares what a provider supports without coupling core logic to vendor specifics."""

    supports_historical: bool = False
    supports_geo: bool = False
    output_kind: OutputKind
    metric_scale: MetricScale | None = None
    requires_auth: bool = False
    tier: ProviderTier = "core_public"
    max_lookback_days: int | None = None


class ProviderHealth(BaseModel):
    """Point-in-time health snapshot for a provider."""

    status: HealthState = "healthy"
    last_success_at: datetime | None = None
    consecutive_failures: int = 0
    rate_limit_remaining: int | None = None
    diagnostic_message: str | None = None


class ValidationResult(BaseModel):
    """Result of validating provider configuration."""

    valid: bool
    errors: list[str] = Field(default_factory=list)


class CollectionRequest(BaseModel):
    """Generic collection request passed to BaseProvider.collect()."""

    keywords: list[str] = Field(default_factory=list)
    market_code: str = "GLOBAL"
    granularity: Literal["daily", "weekly", "monthly"] = "daily"
    start_date: datetime | None = None
    end_date: datetime | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class RawProviderRecord(BaseModel):
    """Generic Bronze payload emitted by BaseProvider.collect()."""

    external_key: str
    raw_payload: dict[str, Any]
    payload_hash: str
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    collected_at: datetime


class NormalisedObservationRecord(BaseModel):
    """Canonical Silver numerical time-series record (ADR-014)."""

    keyword: str
    language_code: str = "en"
    country_code: str = "GLOBAL"
    region_code: str = ""
    metric_name: str
    metric_scale: MetricScale
    value: float
    granularity: Literal["daily", "weekly", "monthly"]
    observed_at: datetime
    collected_at: datetime


class NormalisedContentEvidenceRecord(BaseModel):
    """Canonical Silver RSS/Atom content evidence record (ADR-014)."""

    feed_url: str
    external_entry_id: str
    entry_hash: str
    title: str
    canonical_url: str
    summary_text: str | None = None
    language_code: str | None = None
    categories: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    collected_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


NormalisedRecord = NormalisedObservationRecord | NormalisedContentEvidenceRecord


class BaseProvider(ABC):
    """Abstract base class implemented by all MIP data providers."""

    code: str
    name: str
    capabilities: ProviderCapabilities

    @abstractmethod
    def validate_config(self, config: dict[str, Any]) -> ValidationResult:
        """Validate non-secret provider configuration."""

    @abstractmethod
    async def health_check(self) -> ProviderHealth:
        """Return current provider health status."""

    @abstractmethod
    def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        """Yield generic RawProviderRecord items for Bronze persistence."""

    @abstractmethod
    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        """Transform a RawProviderRecord into numerical or content Silver records."""
