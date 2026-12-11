"""Phase 3 ORM models: topics, embeddings, semantic clusters, trends, and scores."""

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
    UniqueConstraint,
    text,
)
from sqlalchemy import cast as sa_cast
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from mip.storage.base import Base, utc_now


class PgVectorType(UserDefinedType[list[float]]):
    """Lightweight SQLAlchemy type adapter for pgvector's VECTOR column."""

    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_kw: Any) -> str:
        return f"vector({self.dimensions})" if self.dimensions is not None else "vector"

    def bind_expression(self, bindvalue: Any) -> Any:
        return sa_cast(bindvalue, self)

    def bind_processor(self, _dialect: Any) -> Any:
        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            return "[" + ",".join(f"{float(x):.8g}" for x in value) + "]"

        return process

    def result_processor(self, _dialect: Any, _coltype: Any) -> Any:
        def process(value: str | list[float] | None) -> list[float] | None:
            if value is None:
                return None
            if isinstance(value, list):
                return [float(x) for x in value]
            stripped = value.strip().lstrip("[").rstrip("]")
            if not stripped:
                return []
            return [float(x) for x in stripped.split(",")]

        return process


class Topic(Base):
    """Domain-agnostic market topic grouping one or more canonical keywords."""

    __tablename__ = "topics"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


class TopicKeyword(Base):
    """Many-to-many mapping between topics and canonical keywords."""

    __tablename__ = "topic_keywords"

    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    keyword_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("keywords.id", ondelete="CASCADE"), primary_key=True
    )
    weight: Mapped[float] = mapped_column(
        Float(precision=53), nullable=False, default=1.0, server_default=text("1.0")
    )
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="auto", server_default=text("'auto'")
    )

    __table_args__ = (Index("ix_topic_keywords_keyword_id", "keyword_id"),)


class Embedding(Base):
    """Cached pgvector embedding keyed by subject and model version."""

    __tablename__ = "embeddings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list[float]] = mapped_column(PgVectorType(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "model_name",
            "model_version",
            name="uq_embeddings_subject_model",
        ),
        CheckConstraint("dimensions > 0", name="ck_embeddings_dimensions_positive"),
        Index("ix_embeddings_subject", "subject_type", "subject_id"),
    )


class SemanticCluster(Base):
    """Versioned semantic cluster produced by embedding or lexical clustering."""

    __tablename__ = "semantic_clusters"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    coherence_score: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (Index("ix_semantic_clusters_current_created", "is_current", "created_at"),)


class ClusterMembership(Base):
    """Topic/keyword membership inside a SemanticCluster."""

    __tablename__ = "cluster_memberships"

    cluster_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("semantic_clusters.id", ondelete="CASCADE"),
        primary_key=True,
    )
    subject_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    distance_to_centroid: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    membership_prob: Mapped[float] = mapped_column(Float(precision=53), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "membership_prob >= 0 AND membership_prob <= 1",
            name="ck_cluster_memberships_prob_range",
        ),
        Index("ix_cluster_memberships_subject", "subject_type", "subject_id"),
    )


class TrendClassification(Base):
    """Deterministic trend classification and statistical metrics for a topic+market+window."""

    __tablename__ = "trend_classifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("geographic_markets.id"), nullable=False
    )
    window_code: Mapped[str] = mapped_column(String(16), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    analytics_version: Mapped[str] = mapped_column(String(32), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint(
            "topic_id",
            "market_id",
            "window_code",
            "analytics_version",
            "config_version",
            name="uq_trend_classifications_scope_version",
        ),
        Index("ix_trend_classifications_topic_computed", "topic_id", "computed_at"),
    )


class OpportunityScore(Base):
    """Deterministic, explainable 0-100 market opportunity score."""

    __tablename__ = "opportunity_scores"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("geographic_markets.id"), nullable=False
    )
    window_code: Mapped[str] = mapped_column(
        String(16), nullable=False, default="12m", server_default=text("'12m'")
    )
    total_score: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    formula_version: Mapped[str] = mapped_column(String(32), nullable=False)
    config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dimensions_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    missing_dimensions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint(
            "topic_id",
            "market_id",
            "window_code",
            "formula_version",
            "config_version",
            name="uq_opportunity_scores_scope_version",
        ),
        CheckConstraint(
            "total_score IS NULL OR (total_score >= 0 AND total_score <= 100)",
            name="ck_opportunity_scores_range",
        ),
        Index("ix_opportunity_scores_total_score", "total_score"),
        Index("ix_opportunity_scores_topic_computed", "topic_id", "computed_at"),
    )
