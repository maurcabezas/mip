"""Async repository for Phase 6.4.2 Early Signal persistence & lifecycle audit."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.base import utc_now
from mip.storage.models.signals import DetectedSignalRecord, SignalLifecycleEventRecord


async def insert_signal_idempotent(
    session: AsyncSession,
    *,
    signal_fingerprint: str,
    topic_id: uuid.UUID | None,
    signal_type: str,
    provider_code: str,
    market_code: str,
    metric_name: str,
    metric_scale: str,
    granularity: str,
    detection_version: str,
    config_hash: str,
    confidence: str,
    contains_synthetic_data: bool,
    contains_real_data: bool,
    data_origin: str,
    coverage_ratio: float,
    short_growth_pct: float | None,
    long_growth_pct: float | None,
    robust_z_score: float | None,
    seasonal_strength: float | None,
    evidence_observation_ids: list[str],
    reasons: list[str],
    config_json: dict[str, Any],
    created_by: str | None,
) -> tuple[DetectedSignalRecord, bool]:
    """Insert a signal with ON CONFLICT DO NOTHING; returns (record, created)."""
    now = utc_now()
    new_id = uuid.uuid4()
    stmt = (
        pg_insert(DetectedSignalRecord)
        .values(
            id=new_id,
            signal_fingerprint=signal_fingerprint,
            topic_id=topic_id,
            signal_type=signal_type,
            lifecycle_state="new",
            provider_code=provider_code,
            market_code=market_code,
            metric_name=metric_name,
            metric_scale=metric_scale,
            granularity=granularity,
            detection_version=detection_version,
            config_hash=config_hash,
            confidence=confidence,
            contains_synthetic_data=contains_synthetic_data,
            contains_real_data=contains_real_data,
            data_origin=data_origin,
            coverage_ratio=coverage_ratio,
            short_growth_pct=short_growth_pct,
            long_growth_pct=long_growth_pct,
            robust_z_score=robust_z_score,
            seasonal_strength=seasonal_strength,
            evidence_observation_ids_json=evidence_observation_ids,
            reasons_json=reasons,
            config_json=config_json,
            created_by=created_by,
            first_detected_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["signal_fingerprint"])
        .returning(DetectedSignalRecord.id)
    )
    inserted_id = (await session.execute(stmt)).scalar_one_or_none()
    if inserted_id is not None:
        session.add(
            SignalLifecycleEventRecord(
                id=uuid.uuid4(),
                signal_id=inserted_id,
                previous_state=None,
                new_state="new",
                actor=created_by or "system",
                reason="Initial signal detection.",
                created_at=now,
            )
        )
        await session.flush()
        rec = await get_signal(session, inserted_id)
        if rec is None:
            raise RuntimeError(f"Inserted signal {inserted_id} could not be reloaded.")
        return rec, True

    existing_stmt = select(DetectedSignalRecord).where(
        DetectedSignalRecord.signal_fingerprint == signal_fingerprint
    )
    existing = (await session.execute(existing_stmt)).scalar_one()
    return existing, False


async def get_signal(
    session: AsyncSession,
    signal_id: uuid.UUID,
) -> DetectedSignalRecord | None:
    """Fetch a single DetectedSignalRecord by ID."""
    stmt = select(DetectedSignalRecord).where(DetectedSignalRecord.id == signal_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_signal_for_update(
    session: AsyncSession,
    signal_id: uuid.UUID,
) -> DetectedSignalRecord | None:
    """Fetch a DetectedSignalRecord locked FOR UPDATE."""
    stmt = (
        select(DetectedSignalRecord).where(DetectedSignalRecord.id == signal_id).with_for_update()
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_signals(
    session: AsyncSession,
    *,
    signal_type: str | None = None,
    lifecycle_state: str | None = None,
    data_origin: str | None = None,
    confidence: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[DetectedSignalRecord]:
    """List detected signals newest first with deterministic tie-breaker."""
    stmt = (
        select(DetectedSignalRecord)
        .order_by(DetectedSignalRecord.first_detected_at.desc(), DetectedSignalRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if signal_type is not None:
        stmt = stmt.where(DetectedSignalRecord.signal_type == signal_type)
    if lifecycle_state is not None:
        stmt = stmt.where(DetectedSignalRecord.lifecycle_state == lifecycle_state)
    if data_origin is not None:
        stmt = stmt.where(DetectedSignalRecord.data_origin == data_origin)
    if confidence is not None:
        stmt = stmt.where(DetectedSignalRecord.confidence == confidence)
    return list((await session.execute(stmt)).scalars().all())


async def list_signal_lifecycle_events(
    session: AsyncSession,
    signal_id: uuid.UUID,
) -> list[SignalLifecycleEventRecord]:
    """List append-only lifecycle audit events for a signal oldest first."""
    stmt = (
        select(SignalLifecycleEventRecord)
        .where(SignalLifecycleEventRecord.signal_id == signal_id)
        .order_by(SignalLifecycleEventRecord.created_at.asc(), SignalLifecycleEventRecord.id.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def append_lifecycle_event(
    session: AsyncSession,
    *,
    signal_id: uuid.UUID,
    previous_state: str,
    new_state: str,
    actor: str,
    reason: str | None,
) -> SignalLifecycleEventRecord:
    """Append an immutable lifecycle audit event."""
    event = SignalLifecycleEventRecord(
        id=uuid.uuid4(),
        signal_id=signal_id,
        previous_state=previous_state,
        new_state=new_state,
        actor=actor,
        reason=reason,
        created_at=utc_now(),
    )
    session.add(event)
    await session.flush()
    return event


async def acquire_evolution_lock(session: AsyncSession, lock_key: str) -> None:
    """Acquire a transaction-scoped PostgreSQL advisory lock for an evolution identity."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": lock_key},
    )


async def get_latest_comparable_signal(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID | None,
    provider_code: str,
    market_code: str,
    metric_name: str,
    metric_scale: str,
    granularity: str,
    signal_type: str,
    detection_version: str,
    config_hash: str,
    exclude_fingerprint: str,
) -> DetectedSignalRecord | None:
    """Fetch the most recent comparable signal for evolution comparison."""
    stmt = (
        select(DetectedSignalRecord)
        .where(
            DetectedSignalRecord.provider_code == provider_code,
            DetectedSignalRecord.market_code == market_code,
            DetectedSignalRecord.metric_name == metric_name,
            DetectedSignalRecord.metric_scale == metric_scale,
            DetectedSignalRecord.granularity == granularity,
            DetectedSignalRecord.signal_type == signal_type,
            DetectedSignalRecord.detection_version == detection_version,
            DetectedSignalRecord.config_hash == config_hash,
            DetectedSignalRecord.signal_fingerprint != exclude_fingerprint,
            DetectedSignalRecord.confidence != "INSUFFICIENT",
        )
        .order_by(DetectedSignalRecord.first_detected_at.desc(), DetectedSignalRecord.id.desc())
        .limit(1)
    )
    if topic_id is None:
        stmt = stmt.where(DetectedSignalRecord.topic_id.is_(None))
    else:
        stmt = stmt.where(DetectedSignalRecord.topic_id == topic_id)
    return (await session.execute(stmt)).scalar_one_or_none()
