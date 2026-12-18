"""Authenticated Phase 6.1.2 Niche Discovery endpoints."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.niches import (
    CreateNicheComparisonRequest,
    DiscoverNichesRequest,
    DiscoverNichesResponse,
    NicheCandidateResponse,
    NicheComparisonResponse,
    NicheDiscoveryRunResponse,
    NicheMemberResponse,
)
from mip.api.security import require_auth
from mip.niches.comparison import NicheComparisonResult
from mip.niches.discovery import (
    NICHE_DISCOVERY_VERSION,
    NICHE_SCORING_VERSION,
    NicheScoringConfig,
)
from mip.niches.service import (
    ComparisonInputError,
    ComparisonNotFoundError,
    ComparisonSourceIntegrityError,
    create_and_persist_comparison,
)
from mip.storage.jobs_repo import enqueue_job
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheComparisonRecord,
    NicheDiscoveryRunRecord,
)
from mip.storage.niches_repo import (
    create_discovery_run,
    get_discovery_run,
    get_niche_candidate_by_id,
    get_niche_comparison,
    list_discovery_runs,
    list_niche_candidates,
    list_niche_comparisons,
)

router = APIRouter(
    prefix="/api/v1/niches",
    tags=["niches"],
    dependencies=[Depends(require_auth)],
)


def _run_to_response(r: NicheDiscoveryRunRecord) -> NicheDiscoveryRunResponse:
    return NicheDiscoveryRunResponse(
        id=r.id,
        background_job_id=r.background_job_id,
        market_code=r.market_code,
        window_code=r.window_code,
        status=cast(Literal["pending", "running", "succeeded", "failed"], r.status),
        candidate_count=r.candidate_count,
        discovery_version=r.discovery_version,
        scoring_version=r.scoring_version,
        config_json=dict(r.config_json),
        error_message=r.error_message,
        created_at=r.created_at,
        completed_at=r.completed_at,
    )


def _cand_to_response(c: NicheCandidateRecord) -> NicheCandidateResponse:
    return NicheCandidateResponse(
        id=c.id,
        run_id=c.run_id,
        slug=c.slug,
        title=c.title,
        source_cluster_id=c.source_cluster_id,
        market_code=c.market_code,
        provider_code=c.provider_code,
        metric_name=c.metric_name,
        metric_scale=c.metric_scale,
        granularity=c.granularity,
        dominant_classification=c.dominant_classification,
        niche_score=c.niche_score,
        confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], c.confidence),
        breadth_count=c.breadth_count,
        coverage_ratio=c.coverage_ratio,
        contains_synthetic_data=c.contains_synthetic_data,
        contains_real_data=c.contains_real_data,
        data_origin=cast(Literal["synthetic_only", "real_only", "mixed"], c.data_origin),
        missing_dimensions=list(c.missing_dimensions_json),
        overlapping_niche_slugs=list(c.overlapping_niche_slugs_json),
        evidence_observation_ids=list(c.evidence_observation_ids_json),
        insufficient_data_reason=c.insufficient_data_reason,
        members=[
            NicheMemberResponse(
                topic_id=m.topic_id,
                topic_slug=m.topic_slug,
                topic_title=m.topic_title,
                role=m.role,
                weight=m.weight,
            )
            for m in c.members
        ],
        created_at=c.created_at,
    )


@router.post(
    "/discover", response_model=DiscoverNichesResponse, status_code=status.HTTP_202_ACCEPTED
)
async def discover_niches_endpoint(
    body: DiscoverNichesRequest,
    session: AsyncSession = Depends(get_db_session),
) -> DiscoverNichesResponse:
    """Atomically create a discovery run and enqueue a background job."""
    cfg = NicheScoringConfig()
    run = await create_discovery_run(
        session,
        market_code=body.market_code,
        window_code=body.window_code,
        discovery_version=NICHE_DISCOVERY_VERSION,
        scoring_version=NICHE_SCORING_VERSION,
        config_json=cfg.model_dump(mode="json"),
    )
    job = await enqueue_job(
        session,
        job_type="discover_niches",
        payload={"run_id": str(run.id)},
        idempotency_key=body.idempotency_key,
    )
    if job is not None:
        run.background_job_id = job.id
    await session.commit()
    return DiscoverNichesResponse(
        run_id=run.id,
        background_job_id=job.id if job else None,
        status=run.status,
    )


@router.get("/runs", response_model=list[NicheDiscoveryRunResponse])
async def list_runs_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[NicheDiscoveryRunResponse]:
    """List Niche Discovery runs newest first."""
    rows = await list_discovery_runs(session, limit=limit, offset=offset)
    return [_run_to_response(r) for r in rows]


@router.get("/runs/{run_id}", response_model=NicheDiscoveryRunResponse)
async def get_run_endpoint(
    run_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> NicheDiscoveryRunResponse:
    """Retrieve a single Niche Discovery run."""
    run = await get_discovery_run(session, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Discovery run not found."
        )
    return _run_to_response(run)


@router.get("", response_model=list[NicheCandidateResponse])
async def list_niches_endpoint(
    run_id: uuid.UUID | None = Query(default=None),
    market_code: str | None = Query(default=None, min_length=2, max_length=8),
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] | None = Query(default=None),
    classification: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] | None = Query(default=None),
    data_origin: Literal["synthetic_only", "real_only", "mixed"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[NicheCandidateResponse]:
    """List persisted niche candidates with filtering and stable pagination."""
    rows = await list_niche_candidates(
        session,
        run_id=run_id,
        market_code=market_code,
        window_code=window_code,
        classification=classification,
        min_score=min_score,
        confidence=confidence,
        data_origin=data_origin,
        limit=limit,
        offset=offset,
    )
    return [_cand_to_response(c) for c in rows]


def _comparison_to_response(c: NicheComparisonRecord) -> NicheComparisonResponse:
    return NicheComparisonResponse(
        id=c.id,
        comparison_version=c.comparison_version,
        compatibility_status=cast(
            Literal["comparable", "partially_comparable", "not_comparable"],
            c.compatibility_status,
        ),
        confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], c.confidence),
        contains_synthetic_data=c.contains_synthetic_data,
        contains_real_data=c.contains_real_data,
        data_origin=cast(Literal["synthetic_only", "real_only", "mixed"], c.data_origin),
        winner_slug=c.winner_slug,
        candidate_niche_ids=[uuid.UUID(nid) for nid in c.candidate_niche_ids_json],
        compared_slugs=list(c.compared_slugs_json),
        source_run_ids=[uuid.UUID(rid) for rid in c.source_run_ids_json],
        scoring_versions=dict(c.scoring_versions_json),
        result=NicheComparisonResult.model_validate(c.result_json),
        created_at=c.created_at,
    )


@router.post(
    "/comparisons",
    response_model=NicheComparisonResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_comparison_endpoint(
    body: CreateNicheComparisonRequest,
    session: AsyncSession = Depends(get_db_session),
) -> NicheComparisonResponse:
    """Create and persist an immutable deterministic comparison snapshot."""
    try:
        rec = await create_and_persist_comparison(session, body.niche_ids)
    except ComparisonNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (ComparisonInputError, ComparisonSourceIntegrityError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    await session.commit()
    return _comparison_to_response(rec)


@router.get("/comparisons", response_model=list[NicheComparisonResponse])
async def list_comparisons_endpoint(
    compatibility_status: Literal["comparable", "partially_comparable", "not_comparable"]
    | None = Query(default=None),
    data_origin: Literal["synthetic_only", "real_only", "mixed"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[NicheComparisonResponse]:
    """List persisted niche comparison snapshots newest first."""
    rows = await list_niche_comparisons(
        session,
        compatibility_status=compatibility_status,
        data_origin=data_origin,
        limit=limit,
        offset=offset,
    )
    return [_comparison_to_response(c) for c in rows]


@router.get("/comparisons/{comparison_id}", response_model=NicheComparisonResponse)
async def get_comparison_endpoint(
    comparison_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> NicheComparisonResponse:
    """Retrieve a single immutable niche comparison snapshot."""
    rec = await get_niche_comparison(session, comparison_id)
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Niche comparison not found."
        )
    return _comparison_to_response(rec)


@router.get("/{niche_id}", response_model=NicheCandidateResponse)
async def get_niche_endpoint(
    niche_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> NicheCandidateResponse:
    """Retrieve a single niche candidate with constituent topics and provenance."""
    cand = await get_niche_candidate_by_id(session, niche_id)
    if cand is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Niche candidate not found."
        )
    return _cand_to_response(cand)
