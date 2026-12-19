"""Phase 6.3.4.2: competitive_landscape_snapshots immutable snapshot table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_landscape_snapshots"
down_revision: str | None = "0009_competitor_csv_imports"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "competitive_landscape_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("snapshot_version", sa.String(length=16), nullable=False),
        sa.Column("platform_code", sa.String(length=64), nullable=True),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("data_origin", sa.String(length=16), nullable=False),
        sa.Column("contains_synthetic_data", sa.Boolean(), nullable=False),
        sa.Column("contains_real_data", sa.Boolean(), nullable=False),
        sa.Column("competitor_count", sa.Integer(), nullable=False),
        sa.Column("observation_count", sa.Integer(), nullable=False),
        sa.Column("result_checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "scope_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "source_competitor_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "source_observation_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "source_import_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="comp_landscape_confidence_valid",
        ),
        sa.CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="comp_landscape_data_origin_valid",
        ),
    )
    op.create_index("ix_comp_landscapes_created", "competitive_landscape_snapshots", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_comp_landscapes_created", table_name="competitive_landscape_snapshots")
    op.drop_table("competitive_landscape_snapshots")
