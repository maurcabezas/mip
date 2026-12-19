"""ORM models for Phase 6.3.2 Competitive Intelligence persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base, utc_now


class CompetitorRecord(Base):
    """Persisted competitor identity with explicit confirmation state."""

    __tablename__ = "competitors"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    identity_key: Mapped[str] = mapped_column(String(512), nullable=False)
    match_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmed_identity: Mapped[bool] = mapped_column(Boolean, nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    platform_code: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    normalized_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    __table_args__ = (
        UniqueConstraint("id", "platform_code", name="uq_competitors_id_platform"),
        CheckConstraint(
            "match_kind IN ('platform_external_id', 'platform_domain', 'name_candidate')",
            name="competitor_match_kind_valid",
        ),
        Index("ix_competitors_platform_created", "platform_code", "created_at"),
        Index(
            "uq_competitors_confirmed_identity_key",
            "identity_key",
            unique=True,
            postgresql_where=text("confirmed_identity = true"),
        ),
    )


class CompetitorListingObservationRecord(Base):
    """Immutable append-only point-in-time observation of a competitor listing."""

    __tablename__ = "competitor_listing_observations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    observation_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    competitor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    platform_code: Mapped[str] = mapped_column(String(64), nullable=False)
    external_listing_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    listing_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    asking_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    price_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="asking", server_default=text("'asking'")
    )
    availability_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["competitor_id", "platform_code"],
            ["competitors.id", "competitors.platform_code"],
            name="fk_comp_obs_competitor_platform",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "price_type IN ('asking', 'unknown')",
            name="comp_obs_price_type_valid",
        ),
        CheckConstraint(
            "asking_price IS NULL OR asking_price >= 0",
            name="comp_obs_price_non_negative",
        ),
        CheckConstraint(
            "asking_price IS NULL OR currency IS NOT NULL",
            name="comp_obs_price_requires_currency",
        ),
        CheckConstraint(
            "price_type != 'unknown' OR asking_price IS NULL",
            name="comp_obs_unknown_price_must_be_null",
        ),
        Index("ix_comp_obs_competitor_observed", "competitor_id", "observed_at"),
    )


class CompetitorCsvImportRecord(Base):
    """Auditable record for a Phase 6.3.3 CSV import preview and confirmation."""

    __tablename__ = "competitor_csv_imports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filename_sanitised: Mapped[str] = mapped_column(String(255), nullable=False)
    file_checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="previewed", server_default=text("'previewed'")
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preview_payload_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    row_errors_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('previewed', 'confirmed')",
            name="comp_csv_import_status_valid",
        ),
        Index("ix_comp_csv_imports_created", "created_at"),
    )


class CompetitiveLandscapeSnapshotRecord(Base):
    """Immutable snapshot of a deterministic Competitive Landscape assessment."""

    __tablename__ = "competitive_landscape_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    snapshot_version: Mapped[str] = mapped_column(String(16), nullable=False)
    platform_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_real_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    competitor_count: Mapped[int] = mapped_column(Integer, nullable=False)
    observation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    result_checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    scope_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    source_competitor_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    source_observation_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    source_import_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="comp_landscape_confidence_valid",
        ),
        CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="comp_landscape_data_origin_valid",
        ),
        Index("ix_comp_landscapes_created", "created_at"),
    )
