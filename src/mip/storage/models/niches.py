"""ORM models for Phase 6.1.2 Niche Discovery persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mip.storage.base import Base, utc_now


class NicheDiscoveryRunRecord(Base):
    """Immutable metadata and status for a single Niche Discovery execution."""

    __tablename__ = "niche_discovery_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    background_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("background_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    market_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    window_code: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    candidate_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    discovery_version: Mapped[str] = mapped_column(String(16), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="niche_run_status_valid",
        ),
        Index("ix_niche_runs_created", "created_at"),
    )


class NicheCandidateRecord(Base):
    """Immutable candidate niche snapshot belonging to one discovery run."""

    __tablename__ = "niche_candidates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("niche_discovery_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_cluster_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("semantic_clusters.id", ondelete="SET NULL"),
        nullable=True,
    )
    market_code: Mapped[str] = mapped_column(String(8), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_scale: Mapped[str] = mapped_column(String(32), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    dominant_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    niche_score: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    breadth_count: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage_ratio: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_real_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    missing_dimensions_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    overlapping_niche_slugs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    evidence_observation_ids_json: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    insufficient_data_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    members: Mapped[list[NicheCandidateTopicRecord]] = relationship(
        "NicheCandidateTopicRecord", cascade="all, delete-orphan", lazy="selectin"
    )

    __table_args__ = (
        CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="niche_candidate_data_origin_valid",
        ),
        CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="niche_candidate_confidence_valid",
        ),
        Index("ix_niche_candidates_run_score", "run_id", "niche_score"),
    )


class NicheCandidateTopicRecord(Base):
    """Constituent topic membership inside a persisted NicheCandidateRecord."""

    __tablename__ = "niche_candidate_topics"

    niche_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("niche_candidates.id", ondelete="CASCADE"),
        primary_key=True,
    )
    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
    )
    topic_slug: Mapped[str] = mapped_column(String(255), nullable=False)
    topic_title: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    weight: Mapped[float] = mapped_column(Float(precision=53), nullable=False, default=1.0)


class NicheComparisonRecord(Base):
    """Immutable snapshot of a deterministic comparison between discovered niches."""

    __tablename__ = "niche_comparisons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    comparison_version: Mapped[str] = mapped_column(String(16), nullable=False)
    compatibility_status: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_real_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    winner_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    candidate_niche_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    compared_slugs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    source_run_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    scoring_versions_json: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "compatibility_status IN ('comparable', 'partially_comparable', 'not_comparable')",
            name="niche_comparison_compatibility_valid",
        ),
        CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="niche_comparison_confidence_valid",
        ),
        CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="niche_comparison_data_origin_valid",
        ),
        Index("ix_niche_comparisons_created", "created_at"),
    )
