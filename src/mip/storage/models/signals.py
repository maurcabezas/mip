"""ORM models for Phase 6.4.2 Early Signal Detection persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base, utc_now


class DetectedSignalRecord(Base):
    """Immutable signal evidence snapshot with mutable lifecycle_state."""

    __tablename__ = "detected_signals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    topic_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    signal_type: Mapped[str] = mapped_column(String(32), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="new", server_default=text("'new'")
    )
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False)
    market_code: Mapped[str] = mapped_column(String(8), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_scale: Mapped[str] = mapped_column(String(32), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    detection_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_real_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    coverage_ratio: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    short_growth_pct: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    long_growth_pct: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    robust_z_score: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    seasonal_strength: Mapped[float | None] = mapped_column(Float(precision=53), nullable=True)
    evidence_observation_ids_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    reasons_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    __table_args__ = (
        CheckConstraint(
            "signal_type IN ('emerging', 'accelerating', 'decelerating', "
            "'declining', 'anomalous', 'seasonal_context')",
            name="detected_signal_type_valid",
        ),
        CheckConstraint(
            "lifecycle_state IN ('new', 'active', 'strengthening', "
            "'weakening', 'resolved', 'expired')",
            name="detected_signal_lifecycle_valid",
        ),
        CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')",
            name="detected_signal_confidence_valid",
        ),
        CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed')",
            name="detected_signal_data_origin_valid",
        ),
        Index("ix_detected_signals_detected", "first_detected_at"),
        Index("ix_detected_signals_type_lifecycle", "signal_type", "lifecycle_state"),
    )


class SignalLifecycleEventRecord(Base):
    """Append-only audit event for detected signal lifecycle transitions."""

    __tablename__ = "signal_lifecycle_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("detected_signals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    new_state: Mapped[str] = mapped_column(String(16), nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "new_state IN ('new', 'active', 'strengthening', 'weakening', 'resolved', 'expired')",
            name="signal_lifecycle_event_state_valid",
        ),
        Index("ix_signal_lifecycle_events_signal_created", "signal_id", "created_at"),
    )
