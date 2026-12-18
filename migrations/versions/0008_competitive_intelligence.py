"""Phase 6.3.2: competitors and competitor_listing_observations tables."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_competitive_intelligence"
down_revision: str | None = "0007_niche_comparisons"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "competitors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("identity_key", sa.String(length=512), nullable=False),
        sa.Column("match_kind", sa.String(length=32), nullable=False),
        sa.Column("confirmed_identity", sa.Boolean(), nullable=False),
        sa.Column("canonical_name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("platform_code", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("normalized_domain", sa.String(length=255), nullable=True),
        sa.Column("website_url", sa.Text(), nullable=True),
        sa.Column(
            "metadata_json",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("id", "platform_code", name="uq_competitors_id_platform"),
        sa.CheckConstraint(
            "match_kind IN ('platform_external_id', 'platform_domain', 'name_candidate')",
            name="competitor_match_kind_valid",
        ),
    )
    op.create_index(
        "ix_competitors_platform_created", "competitors", ["platform_code", "created_at"]
    )
    op.create_index(
        "uq_competitors_confirmed_identity_key",
        "competitors",
        ["identity_key"],
        unique=True,
        postgresql_where=sa.text("confirmed_identity = true"),
    )

    op.create_table(
        "competitor_listing_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("observation_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("competitor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("platform_code", sa.String(length=64), nullable=False),
        sa.Column("external_listing_id", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("listing_url", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column(
            "attributes_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("asking_price", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("price_type", sa.String(length=16), nullable=False, server_default="asking"),
        sa.Column("availability_status", sa.String(length=64), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("source_ref", sa.String(length=255), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["competitor_id", "platform_code"],
            ["competitors.id", "competitors.platform_code"],
            name="fk_comp_obs_competitor_platform",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "price_type IN ('asking', 'unknown')",
            name="comp_obs_price_type_valid",
        ),
        CheckConstraint_non_neg := sa.CheckConstraint(
            "asking_price IS NULL OR asking_price >= 0",
            name="comp_obs_price_non_negative",
        ),
        sa.CheckConstraint(
            "asking_price IS NULL OR currency IS NOT NULL",
            name="comp_obs_price_requires_currency",
        ),
        sa.CheckConstraint(
            "price_type != 'unknown' OR asking_price IS NULL",
            name="comp_obs_unknown_price_must_be_null",
        ),
    )
    _ = CheckConstraint_non_neg
    op.create_index(
        "ix_comp_obs_competitor_observed",
        "competitor_listing_observations",
        ["competitor_id", "observed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_comp_obs_competitor_observed", table_name="competitor_listing_observations")
    op.drop_table("competitor_listing_observations")
    op.drop_index("uq_competitors_confirmed_identity_key", table_name="competitors")
    op.drop_index("ix_competitors_platform_created", table_name="competitors")
    op.drop_table("competitors")
