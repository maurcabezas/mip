"""Phase 5.4: ai_intelligence_reports table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_ai_intelligence_reports"
down_revision: str | None = "0004_market_reports"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_intelligence_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("market_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "background_job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("background_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("grounding_status", sa.String(length=16), nullable=False),
        sa.Column(
            "grounding_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "grounding_issues_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "verification_history_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("intelligence_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("token_usage_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("latency_ms", sa.Float(precision=53), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "approval_status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("approved_by", sa.String(length=128), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'needs_review', "
            "'provider_disabled', 'provider_unavailable', 'failed')",
            name="ai_intelligence_status_valid",
        ),
        sa.CheckConstraint(
            "grounding_status IN ('passed', 'failed', 'not_run')",
            name="ai_intelligence_grounding_status_valid",
        ),
        sa.CheckConstraint(
            "approval_status IN ('pending', 'approved', 'rejected')",
            name="ai_intelligence_approval_status_valid",
        ),
    )
    op.create_index(
        "ix_ai_intelligence_source_created",
        "ai_intelligence_reports",
        ["source_report_id", "created_at"],
    )
    op.create_index(
        "ix_ai_intelligence_status_approval",
        "ai_intelligence_reports",
        ["status", "approval_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_intelligence_status_approval", table_name="ai_intelligence_reports")
    op.drop_index("ix_ai_intelligence_source_created", table_name="ai_intelligence_reports")
    op.drop_table("ai_intelligence_reports")
