"""Query endpoints for Silver RSS/Atom content evidence (ADR-014)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.ingestion import ContentEvidenceResponse
from mip.api.security import require_auth
from mip.storage.evidence_repo import query_content_evidence

router = APIRouter(
    prefix="/api/v1/evidence",
    tags=["evidence"],
    dependencies=[Depends(require_auth)],
)


@router.get("", response_model=list[ContentEvidenceResponse])
async def list_evidence(
    feed_url: str | None = Query(default=None),
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[ContentEvidenceResponse]:
    """Query normalised RSS/Atom content evidence."""
    rows = await query_content_evidence(
        session,
        feed_url=feed_url,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )
    return [
        ContentEvidenceResponse(
            id=r.id,
            feed_url=r.feed_url,
            external_entry_id=r.external_entry_id,
            title=r.title,
            canonical_url=r.canonical_url,
            summary_text=r.summary_text,
            categories=list(r.categories_json),
            published_at=r.published_at,
            collected_at=r.collected_at,
        )
        for r in rows
    ]
