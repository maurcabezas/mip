"""Authenticated Phase 4.3.2 Market Intelligence Reports endpoints."""

from __future__ import annotations

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.reports import (
    GenerateReportRequest,
    MarketReportResponse,
    MarketReportSummaryResponse,
)
from mip.api.security import require_auth
from mip.config.settings import Settings, get_settings
from mip.reports.export import export_report_json, export_report_markdown
from mip.reports.models import MarketReport
from mip.reports.service import (
    SeriesSelectionError,
    TopicNotFoundError,
    generate_and_persist_report,
)
from mip.storage.reports_repo import get_market_report_by_id, list_market_reports

router = APIRouter(
    prefix="/api/v1/reports",
    tags=["reports"],
    dependencies=[Depends(require_auth)],
)


def _safe_filename(slug: str, report_id: uuid.UUID, ext: str) -> str:
    clean_slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")[:60] or "report"
    return f"mip-report-{clean_slug}-{str(report_id)[:8]}.{ext}"


@router.post("", response_model=MarketReportResponse, status_code=status.HTTP_201_CREATED)
async def create_report_endpoint(
    body: GenerateReportRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MarketReportResponse:
    """Synchronously generate and persist an immutable Market Intelligence Report snapshot."""
    try:
        record, report = await generate_and_persist_report(
            session,
            settings=settings,
            topic_id=body.topic_id,
            window_code=body.window_code,
            market_code=body.market_code,
            provider_code=body.provider_code,
            metric_name=body.metric_name,
            metric_scale=body.metric_scale,
            granularity=body.granularity,
        )
    except TopicNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SeriesSelectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    await session.commit()
    return MarketReportResponse(
        report_id=record.id,
        topic_id=record.topic_id,
        market_code=record.market_code,
        window_code=record.window_code,
        report_schema_version=record.report_schema_version,
        analytics_version=record.analytics_version,
        scoring_formula_version=record.scoring_formula_version,
        config_version=record.config_version,
        is_synthetic=record.is_synthetic,
        created_at=record.created_at,
        report=report,
    )


@router.get("", response_model=list[MarketReportSummaryResponse])
async def list_reports_endpoint(
    topic_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[MarketReportSummaryResponse]:
    """List persisted report snapshots ordered newest first."""
    rows = await list_market_reports(session, topic_id=topic_id, limit=limit, offset=offset)
    return [
        MarketReportSummaryResponse(
            report_id=r.id,
            topic_id=r.topic_id,
            market_code=r.market_code,
            window_code=r.window_code,
            report_schema_version=r.report_schema_version,
            analytics_version=r.analytics_version,
            scoring_formula_version=r.scoring_formula_version,
            config_version=r.config_version,
            is_synthetic=r.is_synthetic,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/{report_id}", response_model=MarketReportResponse)
async def get_report_endpoint(
    report_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> MarketReportResponse:
    """Retrieve a complete persisted Market Intelligence Report snapshot."""
    record = await get_market_report_by_id(session, report_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    report = MarketReport.model_validate(record.report_json)
    return MarketReportResponse(
        report_id=record.id,
        topic_id=record.topic_id,
        market_code=record.market_code,
        window_code=record.window_code,
        report_schema_version=record.report_schema_version,
        analytics_version=record.analytics_version,
        scoring_formula_version=record.scoring_formula_version,
        config_version=record.config_version,
        is_synthetic=record.is_synthetic,
        created_at=record.created_at,
        report=report,
    )


@router.get("/{report_id}/export")
async def export_report_endpoint(
    report_id: uuid.UUID,
    export_format: Literal["markdown", "json"] = Query(default="markdown", alias="format"),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Export a persisted report snapshot as Markdown or JSON."""
    record = await get_market_report_by_id(session, report_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    report = MarketReport.model_validate(record.report_json)
    if export_format == "json":
        content = export_report_json(report)
        media_type = "application/json"
        filename = _safe_filename(report.topic_slug, record.id, "json")
    else:
        content = export_report_markdown(report)
        media_type = "text/markdown; charset=utf-8"
        filename = _safe_filename(report.topic_slug, record.id, "md")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
