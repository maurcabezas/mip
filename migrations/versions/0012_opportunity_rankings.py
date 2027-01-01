"""Phase 6.5.2 immutable opportunity ranking snapshots.

Revision ID: 0012_opportunity_rankings
Revises: 0011_early_signals
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_opportunity_rankings"
down_revision = "0011_early_signals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "opportunity_ranking_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("ranking_version", sa.String(length=16), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("contains_synthetic_data", sa.Boolean(), nullable=False),
        sa.Column("contains_real_data", sa.Boolean(), nullable=False),
        sa.Column("data_origin", sa.String(length=16), nullable=False),
        sa.Column(
            "opportunity_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("result_checksum", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed', 'unknown')",
            name="opportunity_ranking_data_origin_valid",
        ),
        sa.CheckConstraint(
            "opportunity_count >= 0",
            name="opportunity_ranking_count_non_negative",
        ),
    )
    op.create_index(
        "ix_opportunity_rankings_created",
        "opportunity_ranking_snapshots",
        ["created_at"],
    )
    op.create_index(
        "ix_opportunity_rankings_config_hash",
        "opportunity_ranking_snapshots",
        ["config_hash"],
    )


def downgrade() -> None:
    op.drop_index("ix_opportunity_rankings_config_hash", table_name="opportunity_ranking_snapshots")
    op.drop_index("ix_opportunity_rankings_created", table_name="opportunity_ranking_snapshots")
    op.drop_table("opportunity_ranking_snapshots")
