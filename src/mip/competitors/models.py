"""Pure Pydantic models for Phase 6.3.1 Competitive Intelligence domain."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mip.competitors.validation import (
    normalize_domain,
    normalize_platform_code,
    validate_finite_non_negative_price,
    validate_iso_currency,
    validate_timestamps,
    validate_url,
)

COMPETITIVE_DOMAIN_VERSION = "v1.0"

DataOrigin = Literal["synthetic_only", "real_only", "mixed"]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
PriceType = Literal["asking", "unknown"]
IdentityMatchKind = Literal["platform_external_id", "platform_domain", "name_candidate"]


class CompetitorIdentity(BaseModel):
    """Immutable competitor identity metadata."""

    model_config = ConfigDict(frozen=True)

    canonical_name: str = Field(..., min_length=1)
    platform_code: str = Field(..., min_length=1)
    external_id: str | None = None
    normalized_domain: str | None = None
    website_url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate(self) -> CompetitorIdentity:
        object.__setattr__(self, "platform_code", normalize_platform_code(self.platform_code))
        object.__setattr__(self, "normalized_domain", normalize_domain(self.normalized_domain))
        object.__setattr__(self, "website_url", validate_url(self.website_url))
        if not self.canonical_name.strip():
            raise ValueError("canonical_name must not be blank.")
        return self


class CompetitorIdentityKey(BaseModel):
    """Deterministic identity key distinguishing confirmed keys from name-only candidates."""

    model_config = ConfigDict(frozen=True)

    key: str
    match_kind: IdentityMatchKind
    confirmed_identity: bool


class ListingObservation(BaseModel):
    """Immutable point-in-time observation of a competitor listing."""

    model_config = ConfigDict(frozen=True)

    observation_id: str = Field(..., min_length=1)
    competitor_key: str = Field(..., min_length=1)
    external_listing_id: str | None = None
    title: str = Field(..., min_length=1)
    listing_url: str | None = None
    category: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    asking_price: float | None = None
    currency: str | None = None
    price_type: PriceType = "asking"
    availability_status: str | None = None
    observed_at: datetime
    collected_at: datetime
    source_type: str = Field(..., min_length=1)
    source_ref: str = Field(..., min_length=1)
    is_synthetic: bool = False

    @model_validator(mode="after")
    def _validate(self) -> ListingObservation:
        object.__setattr__(self, "listing_url", validate_url(self.listing_url))
        object.__setattr__(
            self, "asking_price", validate_finite_non_negative_price(self.asking_price)
        )
        object.__setattr__(self, "currency", validate_iso_currency(self.currency))
        validate_timestamps(self.observed_at, self.collected_at)
        if self.asking_price is not None and self.currency is None:
            raise ValueError("currency is required when asking_price is provided.")
        if not self.source_type.strip() or not self.source_ref.strip():
            raise ValueError("source_type and source_ref must not be blank.")
        return self


class ProvenanceSummary(BaseModel):
    """Aggregated provenance flags for a set of observations."""

    model_config = ConfigDict(frozen=True)

    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: DataOrigin
    source_types: list[str] = Field(default_factory=list)


class CompetitiveMetricsConfig(BaseModel):
    """Configurable thresholds for evidence confidence scoring."""

    model_config = ConfigDict(frozen=True)

    min_observations_low: int = Field(default=3, ge=1)
    min_observations_medium: int = Field(default=10, ge=1)
    min_observations_high: int = Field(default=25, ge=1)
    min_price_completeness_high: float = Field(default=0.8, ge=0.0, le=1.0)
    min_price_completeness_medium: float = Field(default=0.5, ge=0.0, le=1.0)


class PriceDistribution(BaseModel):
    """Asking-price distribution strictly scoped to one (currency, price_type)."""

    model_config = ConfigDict(frozen=True)

    currency: str
    price_type: PriceType
    count: int
    minimum: float | None = None
    p25: float | None = None
    median: float | None = None
    p75: float | None = None
    maximum: float | None = None


class CatalogueCharacteristics(BaseModel):
    """Observed sample catalogue characteristics (not total store catalogue)."""

    model_config = ConfigDict(frozen=True)

    observed_listing_count: int
    observed_category_count: int
    categories: list[str] = Field(default_factory=list)
    attribute_key_coverage: dict[str, float] = Field(default_factory=dict)
    is_observed_sample_only: bool = True


class PriceChangeEntry(BaseModel):
    """Asking-price change between two observed snapshots for the same listing."""

    model_config = ConfigDict(frozen=True)

    listing_key: str
    currency: str
    previous_price: float
    current_price: float
    delta: float


class AvailabilityChangeEntry(BaseModel):
    """Availability status change between two observed snapshots."""

    model_config = ConfigDict(frozen=True)

    listing_key: str
    previous_status: str | None
    current_status: str | None


class ListingChangesSummary(BaseModel):
    """Deterministic diff between an earlier and later observation snapshot."""

    model_config = ConfigDict(frozen=True)

    newly_observed: list[str] = Field(default_factory=list)
    no_longer_observed: list[str] = Field(default_factory=list)
    price_changes: list[PriceChangeEntry] = Field(default_factory=list)
    availability_changes: list[AvailabilityChangeEntry] = Field(default_factory=list)
    absence_implies_removal: bool = False


class CompetitiveConfidence(BaseModel):
    """Evidence sufficiency assessment (independent of commercial opportunity)."""

    model_config = ConfigDict(frozen=True)

    level: ConfidenceLevel
    observation_count: int
    price_completeness: float
    reasons: list[str] = Field(default_factory=list)
