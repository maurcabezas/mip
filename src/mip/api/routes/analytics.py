"""Authenticated Phase 3 analytics, trend, opportunity, and clustering endpoints."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.service import get_topic_timeseries
from mip.api.dependencies import get_db_session
from mip.api.schemas.analytics import (
    AnalyticsJobRequest,
    AnalyticsJobStatusResponse,
    ClusterMemberResponse,
    OpportunityScoreResponse,
    SemanticClusterResponse,
    TopicDetailResponse,
    TopicResponse,
    TopicTimeSeriesResponse,
    TrendClassificationResponse,
)
from mip.api.schemas.ingestion import EnqueueJobResponse
from mip.api.security import require_auth
from mip.storage.analytics_repo import (
    get_topic_by_id,
    list_current_clusters,
    list_opportunity_scores,
    list_topics,
    list_trend_classifications,
)
from mip.storage.jobs_repo import enqueue_job, list_background_jobs
from mip.storage.models.jobs import BackgroundJob, JobStatus

router = APIRouter(
    prefix="/api/v1/analytics",
    tags=["analytics"],
    dependencies=[Depends(require_auth)],
)


@router.post("/jobs", response_model=EnqueueJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def enqueue_analytics_job(
    body: AnalyticsJobRequest,
    session: AsyncSession = Depends(get_db_session),
) -> EnqueueJobResponse:
    """Enqueue an asynchronous analytics or clustering job into PostgreSQL background_jobs."""
    payload = {
        "topic_ids": [str(tid) for tid in body.topic_ids],
        "market_code": body.market_code,
        "window_code": body.window_code,
    }
    job = await enqueue_job(
        session,
        job_type=body.job_type,
        payload=payload,
        priority=body.priority,
        idempotency_key=body.idempotency_key,
    )
    await session.commit()
    return EnqueueJobResponse(enqueued=job is not None, background_job_id=job.id if job else None)


@router.get("/jobs", response_model=list[AnalyticsJobStatusResponse])
async def list_analytics_jobs(
    job_type: Literal["run_analytics", "run_clustering"] | None = Query(default=None),
    job_status: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[AnalyticsJobStatusResponse]:
    """List persisted analytics and clustering background jobs with bounded pagination."""
    allowed_types = (job_type,) if job_type is not None else ("run_analytics", "run_clustering")
    rows = await list_background_jobs(
        session,
        job_types=allowed_types,
        status=job_status.value if job_status is not None else None,
        limit=limit,
        offset=offset,
    )
    return [
        AnalyticsJobStatusResponse(
            job_id=row.id,
            job_type=row.job_type,
            status=row.status,
            attempts=row.attempts,
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.get("/jobs/{job_id}", response_model=AnalyticsJobStatusResponse)
async def get_analytics_job_status(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsJobStatusResponse:
    """Retrieve status of a queued or completed analytics background job."""
    row = (
        await session.execute(select(BackgroundJob).where(BackgroundJob.id == job_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return AnalyticsJobStatusResponse(
        job_id=row.id,
        job_type=row.job_type,
        status=row.status,
        attempts=row.attempts,
        last_error=row.last_error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/topics", response_model=list[TopicResponse])
async def get_topics(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[TopicResponse]:
    """List active market topics."""
    rows = await list_topics(session, limit=limit, offset=offset)
    return [
        TopicResponse(
            id=r.id,
            slug=r.slug,
            title=r.title,
            description=r.description,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/topics/{topic_id}", response_model=TopicDetailResponse)
async def get_topic_detail(
    topic_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> TopicDetailResponse:
    """Retrieve a topic with its trend classifications and opportunity scores."""
    topic = await get_topic_by_id(session, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    trends = await list_trend_classifications(session, topic_id=topic_id)
    opps = await list_opportunity_scores(session, topic_id=topic_id)
    return TopicDetailResponse(
        topic=TopicResponse(
            id=topic.id,
            slug=topic.slug,
            title=topic.title,
            description=topic.description,
            status=topic.status,
            created_at=topic.created_at,
        ),
        trends=[
            TrendClassificationResponse(
                id=t.id,
                topic_id=t.topic_id,
                market_id=t.market_id,
                window_code=t.window_code,
                classification=t.classification,
                confidence=t.confidence,
                analytics_version=t.analytics_version,
                config_version=t.config_version,
                metrics_json=t.metrics_json,
                computed_at=t.computed_at,
            )
            for t in trends
        ],
        opportunities=[
            OpportunityScoreResponse(
                id=o.id,
                topic_id=o.topic_id,
                market_id=o.market_id,
                window_code=o.window_code,
                total_score=o.total_score,
                confidence=o.confidence,
                formula_version=o.formula_version,
                config_version=o.config_version,
                dimensions_json=o.dimensions_json,
                missing_dimensions=list(o.missing_dimensions),
                computed_at=o.computed_at,
            )
            for o in opps
        ],
    )


@router.get("/topics/{topic_id}/timeseries", response_model=TopicTimeSeriesResponse)
async def get_topic_timeseries_endpoint(
    topic_id: uuid.UUID,
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = Query(default="24m"),
    market_code: str | None = Query(default=None, min_length=2, max_length=8),
    provider_code: str | None = Query(default=None, max_length=64),
    metric_name: str | None = Query(default=None, max_length=64),
    metric_scale: Literal["relative_index", "absolute_count", "growth_pct", "currency_amount"]
    | None = Query(default=None),
    granularity: Literal["daily", "weekly", "monthly"] | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> TopicTimeSeriesResponse:
    """Retrieve historical time series for a topic with strict provider/metric/market isolation."""
    topic = await get_topic_by_id(session, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    return TopicTimeSeriesResponse.model_validate(
        await get_topic_timeseries(
            session,
            topic=topic,
            window_code=window_code,
            market_code=market_code,
            provider_code=provider_code,
            metric_name=metric_name,
            metric_scale=metric_scale,
            granularity=granularity,
        ),
        from_attributes=True,
    )


@router.get("/trends", response_model=list[TrendClassificationResponse])
async def get_trends(
    topic_id: uuid.UUID | None = Query(default=None),
    classification: str | None = Query(default=None),
    window_code: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[TrendClassificationResponse]:
    """Retrieve deterministic trend classifications."""
    rows = await list_trend_classifications(
        session,
        topic_id=topic_id,
        classification=classification,
        window_code=window_code,
        limit=limit,
        offset=offset,
    )
    return [
        TrendClassificationResponse(
            id=t.id,
            topic_id=t.topic_id,
            market_id=t.market_id,
            window_code=t.window_code,
            classification=t.classification,
            confidence=t.confidence,
            analytics_version=t.analytics_version,
            config_version=t.config_version,
            metrics_json=t.metrics_json,
            computed_at=t.computed_at,
        )
        for t in rows
    ]


@router.get("/opportunities", response_model=list[OpportunityScoreResponse])
async def get_opportunities(
    topic_id: uuid.UUID | None = Query(default=None),
    window_code: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[OpportunityScoreResponse]:
    """Retrieve explainable 0-100 market opportunity scores."""
    rows = await list_opportunity_scores(
        session,
        topic_id=topic_id,
        window_code=window_code,
        min_score=min_score,
        limit=limit,
        offset=offset,
    )
    return [
        OpportunityScoreResponse(
            id=o.id,
            topic_id=o.topic_id,
            market_id=o.market_id,
            window_code=o.window_code,
            total_score=o.total_score,
            confidence=o.confidence,
            formula_version=o.formula_version,
            config_version=o.config_version,
            dimensions_json=o.dimensions_json,
            missing_dimensions=list(o.missing_dimensions),
            computed_at=o.computed_at,
        )
        for o in rows
    ]


@router.get("/clusters", response_model=list[SemanticClusterResponse])
async def get_clusters(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[SemanticClusterResponse]:
    """Retrieve current semantic clusters and their members."""
    rows = await list_current_clusters(session, limit=limit, offset=offset)
    return [
        SemanticClusterResponse(
            id=cl.id,
            run_id=cl.run_id,
            label=cl.label,
            algorithm=cl.algorithm,
            algorithm_version=cl.algorithm_version,
            config_json=cl.config_json,
            coherence_score=cl.coherence_score,
            member_count=cl.member_count,
            members=[
                ClusterMemberResponse(
                    subject_type=m.subject_type,
                    subject_id=m.subject_id,
                    distance_to_centroid=m.distance_to_centroid,
                    membership_prob=m.membership_prob,
                )
                for m in members
            ],
            created_at=cl.created_at,
        )
        for cl, members in rows
    ]
