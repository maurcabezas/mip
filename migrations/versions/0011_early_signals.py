"""Phase 6.4.2: detected_signals and signal_lifecycle_events tables."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_early_signals"
down_revision: str | None = "0010_landscape_snapshots"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "detected_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("signal_fingerprint", sa.String(length=64), nullable=False, unique=True),
        sa.Column("topic_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("signal_type", sa.String(length=32), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=16), nullable=False, server_default="new"),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("market_code", sa.String(length=8), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("metric_scale", sa.String(length=32), nullable=False),
        sa.Column("granularity", sa.String(length=16), nullable=False),
        sa.Column("detection_version", sa.String(length=16), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("contains_synthetic_data", sa.Boolean(), nullable=False),
        sa.Column("contains_real_data", sa.Boolean(), nullable=False),
        sa.Column("data_origin", sa.String(length=16), nullable=False),
        sa.Column("coverage_ratio", sa.Float(precision=53), nullable=False),
        sa.Column("short_growth_pct", sa.Float(precision=53), nullable=True),
        sa.Column("long_growth_pct", sa.Float(precision=53), nullable=True),
        sa.Column("robust_z_score", sa.Float(precision=53), nullable=True),
        sa.Column("seasonal_strength", sa.Float(precision=53), nullable=True),
        sa.Column(
            "evidence_observation_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "reasons_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "first_detected_at",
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
            "signal_type IN ('emerging', 'accelerating', 'decelerating', "
            "'declining', 'anomalous', 'seasonal_context')",
            name="detected_signal_type_valid",
        ),
        sa.CheckConstraint(
            "lifecycle_state IN ('new', 'active', 'strengthening', "
            "'weakening', 'resolved', 'expired')",
            name="detected_signal_lifecycle_valid",
        ),
        sa.CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="detected_signal_confidence_valid",
        ),
        sa.CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="detected_signal_data_origin_valid",
        ),
    )
    op.create_index("ix_detected_signals_detected", "detected_signals", ["first_detected_at"])
    op.create_index(
        "ix_detected_signals_type_lifecycle",
        "detected_signals",
        ["signal_type", "lifecycle_state"],
    )

    op.create_table(
        "signal_lifecycle_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "signal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("detected_signals.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("previous_state", sa.String(length=16), nullable=True),
        sa.Column("new_state", sa.String(length=16), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "new_state IN ('new', 'active', 'strengthening', 'weakening', 'resolved', 'expired')",
            name="signal_lifecycle_event_state_valid",
        ),
    )
    op.create_index(
        "ix_signal_lifecycle_events_signal_created",
        "signal_lifecycle_events",
        ["signal_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_signal_lifecycle_events_signal_created", table_name="signal_lifecycle_events")
    op.drop_table("signal_lifecycle_events")
    op.drop_index("ix_detected_signals_type_lifecycle", table_name="detected_signals")
    op.drop_index("ix_detected_signals_detected", table_name="detected_signals")
    op.drop_table("detected_signals")
