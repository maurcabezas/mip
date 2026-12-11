"""Immutable persisted Market Intelligence Report ORM model."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base, utc_now


class MarketReportRecord(Base):
    """Immutable snapshot of a generated Market Intelligence Report."""

    __tablename__ = "market_reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    market_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    window_code: Mapped[str] = mapped_column(String(16), nullable=False)
    report_schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    analytics_version: Mapped[str] = mapped_column(String(16), nullable=False)
    scoring_formula_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config_version: Mapped[str] = mapped_column(String(16), nullable=False)
    series_filters_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    report_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_market_reports_topic_created", "topic_id", "created_at"),
        Index("ix_market_reports_created_at", "created_at"),
    )
