"""Authenticated Phase 6.5.2 Opportunity Ranking API routes."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.opportunities import (
    CreateOpportunityRankingRequest,
    OpportunityRankingDetailResponse,
    OpportunityRankingSummaryResponse,
)
from mip.api.security import AuthContext, require_auth
from mip.opportunities.export import export_ranking_json, export_ranking_markdown
from mip.opportunities.models import OpportunityDataOrigin, OpportunityRankingResult
from mip.opportunities.service import OpportunityNotFoundError, generate_and_persist_ranking
from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord
from mip.storage.opportunities_repo import get_ranking_snapshot, list_ranking_snapshots

router = APIRouter(
    prefix="/api/v1/opportunities",
    tags=["opportunities"],
    dependencies=[Depends(require_auth)],
)


def _to_summary(rec: OpportunityRankingSnapshotRecord) -> OpportunityRankingSummaryResponse:
    return OpportunityRankingSummaryResponse(
        id=rec.id,
        ranking_version=rec.ranking_version,
        config_hash=rec.config_hash,
        generated_at=rec.generated_at,
        contains_synthetic_data=rec.contains_synthetic_data,
        contains_real_data=rec.contains_real_data,
        data_origin=cast(OpportunityDataOrigin, rec.data_origin),
        opportunity_count=rec.opportunity_count,
        result_checksum=rec.result_checksum,
        created_by=rec.created_by,
        created_at=rec.created_at,
    )


def _to_detail(rec: OpportunityRankingSnapshotRecord) -> OpportunityRankingDetailResponse:
    return OpportunityRankingDetailResponse(
        **_to_summary(rec).model_dump(),
        config_json=dict(rec.config_json),
        result=OpportunityRankingResult.model_validate(rec.result_json),
    )


@router.post(
    "/rankings",
    response_model=OpportunityRankingDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_ranking(
    payload: CreateOpportunityRankingRequest,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthContext = Depends(require_auth),
) -> OpportunityRankingDetailResponse:
    """Generate and persist a new immutable opportunity ranking snapshot."""
    try:
        record, _result = await generate_and_persist_ranking(
            session,
            config=payload.config,
            niche_ids=payload.niche_ids,
            market_code=payload.market_code,
            actor=auth.actor,
        )
    except OpportunityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return _to_detail(record)


@router.get("/rankings", response_model=list[OpportunityRankingSummaryResponse])
async def list_rankings(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    data_origin: OpportunityDataOrigin | None = Query(default=None),
    config_hash: str | None = Query(default=None, min_length=1, max_length=64),
    session: AsyncSession = Depends(get_db_session),
) -> list[OpportunityRankingSummaryResponse]:
    """List persisted ranking snapshots in deterministic newest-first order."""
    rows = await list_ranking_snapshots(
        session,
        limit=limit,
        offset=offset,
        data_origin=data_origin,
        config_hash=config_hash,
    )
    return [_to_summary(r) for r in rows]


@router.get("/rankings/{snapshot_id}", response_model=OpportunityRankingDetailResponse)
async def get_ranking(
    snapshot_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> OpportunityRankingDetailResponse:
    """Retrieve a persisted ranking snapshot without recalculating."""
    record = await get_ranking_snapshot(session, snapshot_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Opportunity ranking snapshot not found.",
        )
    return _to_detail(record)


@router.get("/rankings/{snapshot_id}/export")
async def export_ranking(
    snapshot_id: uuid.UUID,
    export_format: Literal["json", "markdown"] = Query(default="json", alias="format"),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Export a persisted ranking snapshot as JSON or Markdown."""
    record = await get_ranking_snapshot(session, snapshot_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Opportunity ranking snapshot not found.",
        )
    if export_format == "markdown":
        content = export_ranking_markdown(record)
        media_type = "text/markdown; charset=utf-8"
        ext = "md"
    else:
        content = export_ranking_json(record)
        media_type = "application/json; charset=utf-8"
        ext = "json"
    filename = f"opportunity-ranking-{snapshot_id}.{ext}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
