"""Bronze RawObservation, Silver NormalizedObservation, and DataQualityRecord models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base, utc_now


class RawObservation(Base):
    """Immutable Bronze payload captured from a provider or upload."""

    __tablename__ = "raw_observations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("collection_jobs.id"), nullable=False
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("providers.id"), nullable=False
    )
    external_key: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_raw_observations_job", "job_id"),
        Index("ix_raw_observations_payload_hash", "provider_id", "payload_hash"),
        Index("ix_raw_observations_payload_gin", "raw_payload", postgresql_using="gin"),
    )


class NormalizedObservation(Base):
    """Canonical Silver UTC numerical time-series observation."""

    __tablename__ = "normalized_observations"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    raw_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("raw_observations.id"), nullable=False
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("providers.id"), nullable=False
    )
    keyword_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("keywords.id"), nullable=False
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("geographic_markets.id"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_scale: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision_seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    supersedes_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("normalized_observations.id"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "metric_scale IN ('relative_index', 'absolute_count', 'growth_pct', 'currency_amount')",
            name="metric_scale",
        ),
        CheckConstraint("granularity IN ('daily', 'weekly', 'monthly')", name="granularity"),
        CheckConstraint("revision_seq >= 1", name="revision_seq_positive"),
        Index(
            "uq_normalized_observations_current",
            "provider_id",
            "keyword_id",
            "market_id",
            "metric_name",
            "granularity",
            "observed_at",
            unique=True,
            postgresql_where=text("is_current = true"),
        ),
        Index(
            "uq_normalized_observations_revision",
            "provider_id",
            "keyword_id",
            "market_id",
            "metric_name",
            "granularity",
            "observed_at",
            "revision_seq",
            unique=True,
        ),
        Index(
            "ix_normalized_observations_keyword_time",
            "keyword_id",
            observed_at.desc(),
            postgresql_where=text("is_current = true"),
        ),
    )


class DataQualityRecord(Base):
    """Ingestion quality gate validation and quarantine record."""

    __tablename__ = "data_quality_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("collection_jobs.id"), nullable=False
    )
    raw_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("raw_observations.id"), nullable=True
    )
    check_name: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("severity IN ('info', 'warning', 'error')", name="severity"),
        Index("ix_data_quality_records_job_severity", "job_id", "severity"),
    )
