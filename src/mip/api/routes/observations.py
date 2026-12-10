"""Query endpoints for Silver numerical observations."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.ingestion import ObservationResponse
from mip.api.security import require_auth
from mip.storage.observations_repo import query_current_observations

router = APIRouter(
    prefix="/api/v1/observations",
    tags=["observations"],
    dependencies=[Depends(require_auth)],
)


@router.get("", response_model=list[ObservationResponse])
async def list_observations(
    keyword: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    market: str | None = Query(default=None),
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[ObservationResponse]:
    """Query current (is_current=True) UTC numerical observations."""
    rows = await query_current_observations(
        session,
        keyword=keyword,
        provider_code=provider,
        country_code=market,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )
    return [
        ObservationResponse(
            id=r.id,
            metric_name=r.metric_name,
            metric_scale=r.metric_scale,
            value=r.value,
            granularity=r.granularity,
            observed_at=r.observed_at,
            collected_at=r.collected_at,
            revision_seq=r.revision_seq,
        )
        for r in rows
    ]
