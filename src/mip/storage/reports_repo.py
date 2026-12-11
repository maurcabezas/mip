"""Repository for immutable Market Intelligence Report snapshots."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.base import utc_now
from mip.storage.models.reports import MarketReportRecord


async def create_market_report(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
    market_code: str | None,
    window_code: str,
    report_schema_version: str,
    analytics_version: str,
    scoring_formula_version: str,
    config_version: str,
    series_filters_json: dict[str, Any],
    is_synthetic: bool,
    report_json: dict[str, Any],
) -> MarketReportRecord:
    """Persist a new immutable MarketReportRecord snapshot."""
    record = MarketReportRecord(
        id=uuid.uuid4(),
        topic_id=topic_id,
        market_code=market_code,
        window_code=window_code,
        report_schema_version=report_schema_version,
        analytics_version=analytics_version,
        scoring_formula_version=scoring_formula_version,
        config_version=config_version,
        series_filters_json=series_filters_json,
        is_synthetic=is_synthetic,
        report_json=report_json,
        created_at=utc_now(),
    )
    session.add(record)
    await session.flush()
    return record


async def get_market_report_by_id(
    session: AsyncSession,
    report_id: uuid.UUID,
) -> MarketReportRecord | None:
    """Fetch a single persisted report snapshot by ID."""
    stmt = select(MarketReportRecord).where(MarketReportRecord.id == report_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_market_reports(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MarketReportRecord]:
    """List persisted report snapshots ordered newest first."""
    stmt = select(MarketReportRecord).order_by(
        MarketReportRecord.created_at.desc(), MarketReportRecord.id.desc()
    )
    if topic_id is not None:
        stmt = stmt.where(MarketReportRecord.topic_id == topic_id)
    stmt = stmt.limit(limit).offset(offset)
    res = await session.execute(stmt)
    return list(res.scalars().all())
