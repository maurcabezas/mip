"""Phase 6.1.2: niche_discovery_runs, niche_candidates, and niche_candidate_topics."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_niche_discovery"
down_revision: str | None = "0005_ai_intelligence_reports"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "niche_discovery_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "background_job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("background_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("market_code", sa.String(length=8), nullable=True),
        sa.Column("window_code", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("discovery_version", sa.String(length=16), nullable=False),
        sa.Column("scoring_version", sa.String(length=16), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="niche_run_status_valid",
        ),
    )
    op.create_index("ix_niche_runs_created", "niche_discovery_runs", ["created_at"])

    op.create_table(
        "niche_candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("niche_discovery_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column(
            "source_cluster_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("semantic_clusters.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("market_code", sa.String(length=8), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("metric_scale", sa.String(length=32), nullable=False),
        sa.Column("granularity", sa.String(length=16), nullable=False),
        sa.Column("dominant_classification", sa.String(length=32), nullable=False),
        sa.Column("niche_score", sa.Float(precision=53), nullable=True),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("breadth_count", sa.Integer(), nullable=False),
        sa.Column("coverage_ratio", sa.Float(precision=53), nullable=False),
        sa.Column("contains_synthetic_data", sa.Boolean(), nullable=False),
        sa.Column("contains_real_data", sa.Boolean(), nullable=False),
        sa.Column("data_origin", sa.String(length=16), nullable=False),
        sa.Column(
            "missing_dimensions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "overlapping_niche_slugs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "evidence_observation_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("insufficient_data_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="niche_candidate_data_origin_valid",
        ),
        sa.CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="niche_candidate_confidence_valid",
        ),
    )
    op.create_index("ix_niche_candidates_run_score", "niche_candidates", ["run_id", "niche_score"])

    op.create_table(
        "niche_candidate_topics",
        sa.Column(
            "niche_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("niche_candidates.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "topic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("topic_slug", sa.String(length=255), nullable=False),
        sa.Column("topic_title", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("weight", sa.Float(precision=53), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("niche_candidate_topics")
    op.drop_index("ix_niche_candidates_run_score", table_name="niche_candidates")
    op.drop_table("niche_candidates")
    op.drop_index("ix_niche_runs_created", table_name="niche_discovery_runs")
    op.drop_table("niche_discovery_runs")
