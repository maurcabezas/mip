"""Phase 6.2.2: niche_comparisons immutable snapshot table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_niche_comparisons"
down_revision: str | None = "0006_niche_discovery"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "niche_comparisons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("comparison_version", sa.String(length=16), nullable=False),
        sa.Column("compatibility_status", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("contains_synthetic_data", sa.Boolean(), nullable=False),
        sa.Column("contains_real_data", sa.Boolean(), nullable=False),
        sa.Column("data_origin", sa.String(length=16), nullable=False),
        sa.Column("winner_slug", sa.String(length=255), nullable=True),
        sa.Column(
            "candidate_niche_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "compared_slugs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "source_run_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "scoring_versions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "compatibility_status IN ('comparable', 'partially_comparable', 'not_comparable')",
            name="niche_comparison_compatibility_valid",
        ),
        sa.CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="niche_comparison_confidence_valid",
        ),
        sa.CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="niche_comparison_data_origin_valid",
        ),
    )
    op.create_index("ix_niche_comparisons_created", "niche_comparisons", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_niche_comparisons_created", table_name="niche_comparisons")
    op.drop_table("niche_comparisons")
