"""Orchestration service for Phase 6.4.2 Early Signal Persistence & Lifecycle."""

from __future__ import annotations

import hashlib
import json
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.service import get_topic_timeseries
from mip.signals.detector import detect_signals
from mip.signals.models import (
    SeriesIdentity,
    SignalDetectionConfig,
    SignalLifecycle,
    SignalObservationPoint,
)
from mip.storage.analytics_repo import get_topic_by_id
from mip.storage.base import utc_now
from mip.storage.models.signals import DetectedSignalRecord
from mip.storage.signals_repo import (
    append_lifecycle_event,
    get_signal_for_update,
    insert_signal_idempotent,
)

ALLOWED_MANUAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"active", "resolved", "expired"}),
    "active": frozenset({"resolved", "expired"}),
    "strengthening": frozenset({"active", "resolved", "expired"}),
    "weakening": frozenset({"active", "resolved", "expired"}),
    "resolved": frozenset(),
    "expired": frozenset(),
}


class SignalTopicNotFoundError(LookupError):
    """Raised when the requested topic does not exist."""


class SignalNotFoundError(LookupError):
    """Raised when the requested signal does not exist."""


class SignalSeriesError(ValueError):
    """Raised when a deterministic compatible series cannot be selected."""


class SignalLifecycleConflictError(ValueError):
    """Raised on disallowed or terminal lifecycle transitions."""


def compute_config_hash(config: SignalDetectionConfig) -> str:
    """Compute canonical SHA-256 hash of a SignalDetectionConfig."""
    payload = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_signal_fingerprint(
    *,
    series_identity: SeriesIdentity,
    signal_type: str,
    detection_version: str,
    config_hash: str,
    evidence_observation_ids: list[str],
) -> str:
    """Compute canonical configuration-aware SHA-256 fingerprint."""
    payload = {
        "series_identity": series_identity.model_dump(mode="json"),
        "signal_type": signal_type,
        "detection_version": detection_version,
        "config_hash": config_hash,
        "evidence_observation_ids": sorted(evidence_observation_ids),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def detect_and_persist_signals(
    session: AsyncSession,
    *,
    topic_id: uuid.UUID,
    window_code: str = "24m",
    market_code: str | None = None,
    config: SignalDetectionConfig | None = None,
    created_by: str | None = None,
) -> list[DetectedSignalRecord]:
    """Load exact analytics series, run pure detect_signals(), and persist idempotently."""
    topic = await get_topic_by_id(session, topic_id)
    if topic is None:
        raise SignalTopicNotFoundError(f"Topic {topic_id} not found.")

    ts_res = await get_topic_timeseries(
        session,
        topic=topic,
        window_code=window_code,
        market_code=market_code,
    )
    sel = ts_res.selected_series
    metrics = ts_res.metrics
    if sel is None or metrics is None or not ts_res.points:
        raise SignalSeriesError(
            f"No compatible time series available for topic {topic_id} ({window_code})."
        )

    identity = SeriesIdentity(
        provider_code=sel.provider_code,
        market_code=sel.market_code,
        metric_name=sel.metric_name,
        metric_scale=sel.metric_scale,
        granularity=sel.granularity,
    )
    points = [
        SignalObservationPoint(
            observation_id=str(pt.observation_id),
            observed_at=pt.observed_at,
            value=float(pt.value),
            is_synthetic=sel.is_synthetic,
        )
        for pt in ts_res.points
    ]

    cfg = config or SignalDetectionConfig()
    cfg_hash = compute_config_hash(cfg)
    result = detect_signals(
        points,
        series_identity=identity,
        coverage_ratio=metrics.coverage_ratio,
        config=cfg,
    )

    persisted: list[DetectedSignalRecord] = []
    for sig in result.signals:
        fp = compute_signal_fingerprint(
            series_identity=identity,
            signal_type=sig.signal_type,
            detection_version=sig.detection_version,
            config_hash=cfg_hash,
            evidence_observation_ids=sig.evidence_observation_ids,
        )
        rec, _created = await insert_signal_idempotent(
            session,
            signal_fingerprint=fp,
            topic_id=topic_id,
            signal_type=sig.signal_type,
            provider_code=identity.provider_code,
            market_code=identity.market_code,
            metric_name=identity.metric_name,
            metric_scale=identity.metric_scale,
            granularity=identity.granularity,
            detection_version=sig.detection_version,
            config_hash=cfg_hash,
            confidence=sig.confidence,
            contains_synthetic_data=sig.contains_synthetic_data,
            contains_real_data=sig.contains_real_data,
            data_origin=sig.data_origin,
            coverage_ratio=sig.coverage_ratio,
            short_growth_pct=sig.short_growth_pct,
            long_growth_pct=sig.long_growth_pct,
            robust_z_score=sig.robust_z_score,
            seasonal_strength=sig.seasonal_strength,
            evidence_observation_ids=list(sig.evidence_observation_ids),
            reasons=list(sig.reasons),
            config_json=cfg.model_dump(mode="json"),
            created_by=created_by,
        )
        persisted.append(rec)
    return persisted


async def transition_signal_lifecycle(
    session: AsyncSession,
    *,
    signal_id: uuid.UUID,
    new_state: SignalLifecycle,
    actor: str,
    reason: str | None = None,
) -> DetectedSignalRecord:
    """Atomically lock signal, validate manual transition, update state & append event."""
    rec = await get_signal_for_update(session, signal_id)
    if rec is None:
        raise SignalNotFoundError(f"Signal {signal_id} not found.")

    if new_state in ("strengthening", "weakening"):
        raise SignalLifecycleConflictError(
            f"Manual transition to '{new_state}' is not allowed; requires new detection evidence."
        )

    allowed = ALLOWED_MANUAL_TRANSITIONS.get(rec.lifecycle_state, frozenset())
    if new_state not in allowed:
        raise SignalLifecycleConflictError(
            f"Invalid lifecycle transition from '{rec.lifecycle_state}' to '{new_state}'."
        )

    prev = rec.lifecycle_state
    rec.lifecycle_state = new_state
    rec.updated_at = utc_now()
    await append_lifecycle_event(
        session,
        signal_id=rec.id,
        previous_state=prev,
        new_state=new_state,
        actor=actor,
        reason=reason,
    )
    await session.flush()
    return rec
