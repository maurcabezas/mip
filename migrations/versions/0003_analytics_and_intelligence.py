"""Phase 3 analytics, topics, embeddings, semantic clusters, trends, and scores."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_analytics_and_intelligence"
down_revision = "0002_data_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create Phase 3 analytics and semantic intelligence tables."""
    op.create_table(
        "topics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False, unique=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default=sa.text("'active'")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "topic_keywords",
        sa.Column(
            "topic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "keyword_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("keywords.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("weight", sa.Float(precision=53), nullable=False, server_default=sa.text("1.0")),
        sa.Column("source", sa.String(length=32), nullable=False, server_default=sa.text("'auto'")),
    )
    op.create_index("ix_topic_keywords_keyword_id", "topic_keywords", ["keyword_id"])

    op.create_table(
        "embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("subject_type", sa.String(length=32), nullable=False),
        sa.Column("subject_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "subject_type",
            "subject_id",
            "model_name",
            "model_version",
            name="uq_embeddings_subject_model",
        ),
        sa.CheckConstraint("dimensions > 0", name="ck_embeddings_dimensions_positive"),
    )
    op.execute("ALTER TABLE embeddings ADD COLUMN vector vector NOT NULL")
    op.execute(
        "ALTER TABLE embeddings ADD CONSTRAINT ck_embeddings_vector_dims "
        "CHECK (vector_dims(vector) = dimensions)"
    )
    op.create_index("ix_embeddings_subject", "embeddings", ["subject_type", "subject_id"])
    op.execute(
        "CREATE INDEX ix_embeddings_vector_384_hnsw ON embeddings "
        "USING hnsw ((vector::vector(384)) vector_cosine_ops) WHERE dimensions = 384"
    )

    op.create_table(
        "semantic_clusters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("algorithm", sa.String(length=64), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("coherence_score", sa.Float(precision=53), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_semantic_clusters_current_created", "semantic_clusters", ["is_current", "created_at"]
    )

    op.create_table(
        "cluster_memberships",
        sa.Column(
            "cluster_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("semantic_clusters.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("subject_type", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("subject_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("distance_to_centroid", sa.Float(precision=53), nullable=False),
        sa.Column("membership_prob", sa.Float(precision=53), nullable=False),
        sa.CheckConstraint(
            "membership_prob >= 0 AND membership_prob <= 1",
            name="ck_cluster_memberships_prob_range",
        ),
    )
    op.create_index(
        "ix_cluster_memberships_subject", "cluster_memberships", ["subject_type", "subject_id"]
    )

    op.create_table(
        "trend_classifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "topic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("geographic_markets.id"),
            nullable=False,
        ),
        sa.Column("window_code", sa.String(length=16), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("analytics_version", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column(
            "metrics_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "topic_id",
            "market_id",
            "window_code",
            "analytics_version",
            "config_version",
            name="uq_trend_classifications_scope_version",
        ),
    )
    op.create_index(
        "ix_trend_classifications_topic_computed",
        "trend_classifications",
        ["topic_id", "computed_at"],
    )

    op.create_table(
        "opportunity_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "topic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("geographic_markets.id"),
            nullable=False,
        ),
        sa.Column(
            "window_code",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'12m'"),
        ),
        sa.Column("total_score", sa.Float(precision=53), nullable=True),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("formula_version", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column(
            "dimensions_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "missing_dimensions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "topic_id",
            "market_id",
            "window_code",
            "formula_version",
            "config_version",
            name="uq_opportunity_scores_scope_version",
        ),
        sa.CheckConstraint(
            "total_score IS NULL OR (total_score >= 0 AND total_score <= 100)",
            name="ck_opportunity_scores_range",
        ),
    )
    op.create_index("ix_opportunity_scores_total_score", "opportunity_scores", ["total_score"])
    op.create_index(
        "ix_opportunity_scores_topic_computed", "opportunity_scores", ["topic_id", "computed_at"]
    )


def downgrade() -> None:
    """Drop Phase 3 analytics tables without removing pgvector extension."""
    op.drop_table("opportunity_scores")
    op.drop_table("trend_classifications")
    op.drop_table("cluster_memberships")
    op.drop_table("semantic_clusters")
    op.drop_table("embeddings")
    op.drop_table("topic_keywords")
    op.drop_table("topics")
