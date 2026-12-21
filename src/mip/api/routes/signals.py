"""Authenticated Phase 6.4.2 Early Signal Persistence & API routes."""

from __future__ import annotations

import uuid
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.signals import (
    DetectedSignalResponse,
    DetectSignalsRequest,
    SignalLifecycleEventResponse,
    TransitionLifecycleRequest,
)
from mip.api.security import AuthContext, require_auth
from mip.signals.models import ConfidenceLevel, DataOrigin, SignalLifecycle, SignalType
from mip.signals.service import (
    SignalLifecycleConflictError,
    SignalNotFoundError,
    SignalSeriesError,
    SignalTopicNotFoundError,
    detect_and_persist_signals,
    transition_signal_lifecycle,
)
from mip.storage.models.signals import DetectedSignalRecord, SignalLifecycleEventRecord
from mip.storage.signals_repo import (
    get_signal,
    list_signal_lifecycle_events,
    list_signals,
)

router = APIRouter(
    prefix="/api/v1/signals",
    tags=["signals"],
    dependencies=[Depends(require_auth)],
)


def _event_to_response(ev: SignalLifecycleEventRecord) -> SignalLifecycleEventResponse:
    return SignalLifecycleEventResponse(
        id=ev.id,
        signal_id=ev.signal_id,
        previous_state=ev.previous_state,
        new_state=cast(SignalLifecycle, ev.new_state),
        actor=ev.actor,
        reason=ev.reason,
        created_at=ev.created_at,
    )


def _signal_to_response(
    rec: DetectedSignalRecord,
    *,
    events: list[SignalLifecycleEventRecord] | None = None,
) -> DetectedSignalResponse:
    return DetectedSignalResponse(
        id=rec.id,
        signal_fingerprint=rec.signal_fingerprint,
        topic_id=rec.topic_id,
        signal_type=cast(SignalType, rec.signal_type),
        lifecycle_state=cast(SignalLifecycle, rec.lifecycle_state),
        provider_code=rec.provider_code,
        market_code=rec.market_code,
        metric_name=rec.metric_name,
        metric_scale=rec.metric_scale,
        granularity=rec.granularity,
        detection_version=rec.detection_version,
        config_hash=rec.config_hash,
        confidence=cast(ConfidenceLevel, rec.confidence),
        contains_synthetic_data=rec.contains_synthetic_data,
        contains_real_data=rec.contains_real_data,
        data_origin=cast(DataOrigin, rec.data_origin),
        coverage_ratio=rec.coverage_ratio,
        short_growth_pct=rec.short_growth_pct,
        long_growth_pct=rec.long_growth_pct,
        robust_z_score=rec.robust_z_score,
        seasonal_strength=rec.seasonal_strength,
        evidence_observation_ids=list(rec.evidence_observation_ids_json),
        reasons=list(rec.reasons_json),
        config_json=dict(rec.config_json),
        created_by=rec.created_by,
        first_detected_at=rec.first_detected_at,
        updated_at=rec.updated_at,
        lifecycle_events=[_event_to_response(e) for e in (events or [])],
    )


@router.post("/detect", response_model=list[DetectedSignalResponse])
async def detect_signals_endpoint(
    body: DetectSignalsRequest,
    principal: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> list[DetectedSignalResponse]:
    """Deterministically detect and idempotently persist signals for a topic."""
    try:
        records = await detect_and_persist_signals(
            session,
            topic_id=body.topic_id,
            window_code=body.window_code,
            market_code=body.market_code,
            config=body.config,
            created_by=principal.actor,
        )
    except SignalTopicNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SignalSeriesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await session.commit()
    return [_signal_to_response(r) for r in records]


@router.get("", response_model=list[DetectedSignalResponse])
async def list_signals_endpoint(
    signal_type: SignalType | None = Query(default=None),
    lifecycle_state: SignalLifecycle | None = Query(default=None),
    data_origin: DataOrigin | None = Query(default=None),
    confidence: ConfidenceLevel | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[DetectedSignalResponse]:
    """List persisted detected signals newest first."""
    rows = await list_signals(
        session,
        signal_type=signal_type,
        lifecycle_state=lifecycle_state,
        data_origin=data_origin,
        confidence=confidence,
        limit=limit,
        offset=offset,
    )
    return [_signal_to_response(r) for r in rows]


@router.get("/{signal_id}", response_model=DetectedSignalResponse)
async def get_signal_endpoint(
    signal_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> DetectedSignalResponse:
    """Retrieve a single signal with its append-only lifecycle audit history."""
    rec = await get_signal(session, signal_id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Signal not found.")
    events = await list_signal_lifecycle_events(session, signal_id)
    return _signal_to_response(rec, events=events)


@router.patch("/{signal_id}/lifecycle", response_model=DetectedSignalResponse)
async def transition_lifecycle_endpoint(
    signal_id: uuid.UUID,
    body: TransitionLifecycleRequest,
    principal: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> DetectedSignalResponse:
    """Apply an allowed manual lifecycle transition and append an audit event."""
    try:
        rec = await transition_signal_lifecycle(
            session,
            signal_id=signal_id,
            new_state=body.new_state,
            actor=principal.actor,
            reason=body.reason,
        )
    except SignalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SignalLifecycleConflictError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    events = await list_signal_lifecycle_events(session, signal_id)
    return _signal_to_response(rec, events=events)
