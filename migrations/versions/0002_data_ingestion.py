"""Phase 2 data ingestion tables: providers, Bronze raw, Silver numerical & content evidence.

Revision ID: 0002_data_ingestion
Revises: 0001_initial_foundation
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_data_ingestion"
down_revision: str | Sequence[str] | None = "0001_initial_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "providers",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("tier", sa.String(length=32), nullable=False),
        sa.Column(
            "capabilities_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tier IN ('core_public', 'optional_api', 'optional_mcp', 'manual_import')",
            name="ck_providers_tier",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_providers"),
        sa.UniqueConstraint("code", name="uq_providers_code"),
    )

    op.create_table(
        "provider_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("rate_limit_rpm", sa.Integer(), server_default=sa.text("60"), nullable=False),
        sa.Column("schedule_cron", sa.String(length=64), nullable=True),
        sa.Column(
            "health_status",
            sa.String(length=32),
            server_default=sa.text("'healthy'"),
            nullable=False,
        ),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_health_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "rate_limit_rpm > 0",
            name="ck_provider_configs_rate_limit_rpm_positive",
        ),
        sa.CheckConstraint(
            "health_status IN ('healthy', 'degraded', 'unhealthy', 'unconfigured')",
            name="ck_provider_configs_health_status",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"], ["providers.id"], name="fk_provider_configs_provider_id_providers"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_provider_configs"),
        sa.UniqueConstraint("provider_id", name="uq_provider_configs_provider_id"),
    )

    op.create_table(
        "collection_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("background_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempt_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'running'"), nullable=False
        ),
        sa.Column(
            "request_metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("items_raw", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("items_norm", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("items_quarantined", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_collection_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_number >= 1", name="ck_collection_jobs_attempt_number_positive"
        ),
        sa.ForeignKeyConstraint(
            ["background_job_id"],
            ["background_jobs.id"],
            name="fk_collection_jobs_background_job_id_background_jobs",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"], ["providers.id"], name="fk_collection_jobs_provider_id_providers"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collection_jobs"),
    )
    op.create_index(
        "ix_collection_jobs_provider_started",
        "collection_jobs",
        ["provider_id", sa.literal_column("started_at DESC")],
    )
    op.create_index("ix_collection_jobs_bg_job", "collection_jobs", ["background_job_id"])
    op.create_index(
        "uq_collection_jobs_bg_attempt",
        "collection_jobs",
        ["background_job_id", "attempt_number"],
        unique=True,
        postgresql_where=sa.text("background_job_id IS NOT NULL"),
    )

    op.create_table(
        "geographic_markets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("country_code", sa.String(length=8), nullable=False),
        sa.Column("region_code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("currency_code", sa.String(length=8), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_geographic_markets"),
        sa.UniqueConstraint("country_code", "region_code", name="uq_geographic_markets_code"),
    )

    op.create_table(
        "keywords",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("canonical_text", sa.String(length=255), nullable=False),
        sa.Column("surface_form", sa.String(length=255), nullable=False),
        sa.Column("language_code", sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_keywords"),
        sa.UniqueConstraint("canonical_text", "language_code", name="uq_keywords_canonical_lang"),
    )

    op.create_table(
        "raw_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_key", sa.String(length=255), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "source_metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["collection_jobs.id"], name="fk_raw_observations_job_id_collection_jobs"
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"], ["providers.id"], name="fk_raw_observations_provider_id_providers"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_raw_observations"),
    )
    op.create_index("ix_raw_observations_job", "raw_observations", ["job_id"])
    op.create_index(
        "ix_raw_observations_payload_hash", "raw_observations", ["provider_id", "payload_hash"]
    )
    op.create_index(
        "ix_raw_observations_payload_gin",
        "raw_observations",
        ["raw_payload"],
        postgresql_using="gin",
    )

    op.create_table(
        "normalized_observations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("raw_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("keyword_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("market_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("metric_scale", sa.String(length=32), nullable=False),
        sa.Column("value", sa.Float(precision=53), nullable=False),
        sa.Column("granularity", sa.String(length=16), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision_seq", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("supersedes_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "metric_scale IN ('relative_index', 'absolute_count', 'growth_pct', 'currency_amount')",
            name="ck_normalized_observations_metric_scale",
        ),
        sa.CheckConstraint(
            "granularity IN ('daily', 'weekly', 'monthly')",
            name="ck_normalized_observations_granularity",
        ),
        sa.CheckConstraint(
            "revision_seq >= 1", name="ck_normalized_observations_revision_seq_positive"
        ),
        sa.ForeignKeyConstraint(
            ["keyword_id"], ["keywords.id"], name="fk_normalized_observations_keyword_id_keywords"
        ),
        sa.ForeignKeyConstraint(
            ["market_id"],
            ["geographic_markets.id"],
            name="fk_normalized_observations_market_id_geographic_markets",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name="fk_normalized_observations_provider_id_providers",
        ),
        sa.ForeignKeyConstraint(
            ["raw_id"],
            ["raw_observations.id"],
            name="fk_normalized_observations_raw_id_raw_observations",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_id"],
            ["normalized_observations.id"],
            name="fk_normalized_observations_supersedes_id_normalized_obs",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_normalized_observations"),
    )
    op.create_index(
        "uq_normalized_observations_current",
        "normalized_observations",
        ["provider_id", "keyword_id", "market_id", "metric_name", "granularity", "observed_at"],
        unique=True,
        postgresql_where=sa.text("is_current = true"),
    )
    op.create_index(
        "uq_normalized_observations_revision",
        "normalized_observations",
        [
            "provider_id",
            "keyword_id",
            "market_id",
            "metric_name",
            "granularity",
            "observed_at",
            "revision_seq",
        ],
        unique=True,
    )
    op.create_index(
        "ix_normalized_observations_keyword_time",
        "normalized_observations",
        ["keyword_id", sa.literal_column("observed_at DESC")],
        postgresql_where=sa.text("is_current = true"),
    )

    op.create_table(
        "content_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("raw_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("feed_url", sa.Text(), nullable=False),
        sa.Column("external_entry_id", sa.String(length=512), nullable=False),
        sa.Column("entry_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=True),
        sa.Column("language_code", sa.String(length=16), nullable=True),
        sa.Column(
            "categories_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["collection_jobs.id"], name="fk_content_evidence_job_id_collection_jobs"
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"], ["providers.id"], name="fk_content_evidence_provider_id_providers"
        ),
        sa.ForeignKeyConstraint(
            ["raw_id"], ["raw_observations.id"], name="fk_content_evidence_raw_id_raw_observations"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_content_evidence"),
        sa.UniqueConstraint("provider_id", "entry_hash", name="uq_content_evidence_dedupe"),
    )
    op.create_index(
        "ix_content_evidence_published",
        "content_evidence",
        [sa.literal_column("published_at DESC")],
    )
    op.create_index(
        "ix_content_evidence_feed",
        "content_evidence",
        ["feed_url", sa.literal_column("collected_at DESC")],
    )

    op.create_table(
        "data_quality_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("raw_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("check_name", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column(
            "details_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'error')", name="ck_data_quality_records_severity"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["collection_jobs.id"],
            name="fk_data_quality_records_job_id_collection_jobs",
        ),
        sa.ForeignKeyConstraint(
            ["raw_id"],
            ["raw_observations.id"],
            name="fk_data_quality_records_raw_id_raw_observations",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_data_quality_records"),
    )
    op.create_index(
        "ix_data_quality_records_job_severity", "data_quality_records", ["job_id", "severity"]
    )


def downgrade() -> None:
    op.drop_table("data_quality_records")
    op.drop_table("content_evidence")
    op.drop_table("normalized_observations")
    op.drop_table("raw_observations")
    op.drop_table("keywords")
    op.drop_table("geographic_markets")
    op.drop_table("collection_jobs")
    op.drop_table("provider_configs")
    op.drop_table("providers")
