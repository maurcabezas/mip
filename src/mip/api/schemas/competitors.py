"""Pydantic schemas for Phase 6.3.2 Competitive Intelligence API."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from mip.competitors.landscape import CompetitiveLandscapeSnapshot
from mip.competitors.models import IdentityMatchKind, PriceType


class CreateCompetitorRequest(BaseModel):
    """Request payload to register a competitor identity."""

    canonical_name: str = Field(..., min_length=1, max_length=255)
    platform_code: str = Field(..., min_length=1, max_length=64)
    external_id: str | None = Field(default=None, max_length=255)
    normalized_domain: str | None = Field(default=None, max_length=255)
    website_url: str | None = Field(default=None, max_length=2048)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CompetitorResponse(BaseModel):
    """Persisted competitor identity response."""

    id: uuid.UUID
    identity_key: str
    match_kind: IdentityMatchKind
    confirmed_identity: bool
    canonical_name: str
    slug: str
    platform_code: str
    external_id: str | None = None
    normalized_domain: str | None = None
    website_url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    observation_count: int | None = None
    created_at: datetime
    updated_at: datetime


class CreateCompetitorResponse(BaseModel):
    """201 response when registering a competitor, flagging any name-only potential duplicates."""

    competitor: CompetitorResponse
    potential_duplicates: list[CompetitorResponse] = Field(default_factory=list)


class CreateObservationRequest(BaseModel):
    """Request payload to append an immutable listing observation."""

    observation_key: str = Field(..., min_length=1, max_length=255)
    external_listing_id: str | None = Field(default=None, max_length=255)
    title: str = Field(..., min_length=1, max_length=512)
    listing_url: str | None = Field(default=None, max_length=2048)
    category: str | None = Field(default=None, max_length=255)
    attributes: dict[str, Any] = Field(default_factory=dict)
    asking_price: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    price_type: PriceType = "asking"
    availability_status: str | None = Field(default=None, max_length=64)
    observed_at: datetime
    collected_at: datetime
    source_type: str = Field(..., min_length=1, max_length=64)
    source_ref: str = Field(..., min_length=1, max_length=255)
    is_synthetic: bool = False


class ObservationResponse(BaseModel):
    """Persisted immutable listing observation response."""

    id: uuid.UUID
    observation_key: str
    competitor_id: uuid.UUID
    platform_code: str
    external_listing_id: str | None = None
    title: str
    listing_url: str | None = None
    category: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    asking_price: Decimal | None = None
    currency: str | None = None
    price_type: Literal["asking", "unknown"]
    availability_status: str | None = None
    observed_at: datetime
    collected_at: datetime
    source_type: str
    source_ref: str
    is_synthetic: bool
    created_at: datetime


class CsvImportPreviewRequest(BaseModel):
    """Request payload to preview a UTF-8 CSV import."""

    filename: str = Field(default="import.csv", max_length=255)
    csv_content: str = Field(..., min_length=1)


class CsvImportResponse(BaseModel):
    """Persisted CSV import preview/confirmation summary."""

    id: uuid.UUID
    filename_sanitised: str
    file_checksum_sha256: str
    status: Literal["previewed", "confirmed"]
    total_rows: int
    accepted_count: int
    rejected_count: int
    duplicate_count: int
    contains_synthetic_data: bool
    created_by: str | None = None
    row_errors: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    confirmed_at: datetime | None = None


class CreateLandscapeSnapshotRequest(BaseModel):
    """Request payload to build and persist an immutable competitive landscape snapshot."""

    platform_code: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=255)
    competitor_ids: list[uuid.UUID] | None = None
    observed_after: datetime | None = None
    observed_before: datetime | None = None


class LandscapeSnapshotResponse(BaseModel):
    """Persisted immutable competitive landscape snapshot."""

    id: uuid.UUID
    snapshot_version: str
    platform_code: str | None = None
    category: str | None = None
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    data_origin: Literal["synthetic_only", "real_only", "mixed"]
    contains_synthetic_data: bool
    contains_real_data: bool
    competitor_count: int
    observation_count: int
    result_checksum_sha256: str
    scope: dict[str, Any] = Field(default_factory=dict)
    source_competitor_ids: list[str] = Field(default_factory=list)
    source_observation_ids: list[str] = Field(default_factory=list)
    source_import_ids: list[str] = Field(default_factory=list)
    result: CompetitiveLandscapeSnapshot
    created_by: str | None = None
    created_at: datetime
