"""ORM model for Phase 6.5.2 immutable Opportunity Ranking snapshots."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base, utc_now


class OpportunityRankingSnapshotRecord(Base):
    """Immutable persisted snapshot of a deterministic opportunity ranking run."""

    __tablename__ = "opportunity_ranking_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ranking_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    contains_synthetic_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_real_data: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    opportunity_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    result_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "data_origin IN ('synthetic_only', 'real_only', 'mixed', 'unknown')",
            name="opportunity_ranking_data_origin_valid",
        ),
        CheckConstraint(
            "opportunity_count >= 0",
            name="opportunity_ranking_count_non_negative",
        ),
        Index("ix_opportunity_rankings_created", "created_at"),
        Index("ix_opportunity_rankings_config_hash", "config_hash"),
    )
