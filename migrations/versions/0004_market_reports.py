"""Phase 4.3.2: immutable market_reports snapshot table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_market_reports"
down_revision: str | None = "0003_analytics_and_intelligence"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "market_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "topic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("market_code", sa.String(length=8), nullable=True),
        sa.Column("window_code", sa.String(length=16), nullable=False),
        sa.Column("report_schema_version", sa.String(length=16), nullable=False),
        sa.Column("analytics_version", sa.String(length=16), nullable=False),
        sa.Column("scoring_formula_version", sa.String(length=16), nullable=False),
        sa.Column("config_version", sa.String(length=16), nullable=False),
        sa.Column(
            "series_filters_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "is_synthetic",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("report_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_market_reports_topic_created", "market_reports", ["topic_id", "created_at"])
    op.create_index("ix_market_reports_created_at", "market_reports", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_market_reports_created_at", table_name="market_reports")
    op.drop_index("ix_market_reports_topic_created", table_name="market_reports")
    op.drop_table("market_reports")
