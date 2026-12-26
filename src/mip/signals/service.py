"""Orchestration service for Phase 6.4.2 Early Signal Persistence & Lifecycle."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.seasonality import analyze_seasonality
from mip.analytics.service import get_topic_timeseries
from mip.analytics.timeseries import ObservationPoint
from mip.signals.detector import detect_signals
from mip.signals.evolution import (
    SYSTEM_EVOLUTION_ACTOR,
    EvolutionSnapshot,
    SignalEvolutionConfig,
    evaluate_signal_evolution,
)
from mip.signals.models import (
    ConfidenceLevel,
    SeriesIdentity,
    SignalDetectionConfig,
    SignalLifecycle,
    SignalObservationPoint,
)
from mip.storage.analytics_repo import get_topic_by_id
from mip.storage.base import utc_now
from mip.storage.models.signals import DetectedSignalRecord
from mip.storage.signals_repo import (
    acquire_evolution_lock,
    append_lifecycle_event,
    get_latest_comparable_signal,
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


def compute_config_hash(
    config: SignalDetectionConfig,
    *,
    window_code: str | None = None,
) -> str:
    """Compute canonical SHA-256 hash of effective detection configuration."""
    effective: dict[str, Any] = config.model_dump(mode="json")
    if window_code is not None:
        effective["window_code"] = window_code
    payload = json.dumps(effective, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_evolution_lock_key(
    *,
    topic_id: uuid.UUID | None,
    series_identity: SeriesIdentity,
    signal_type: str,
    detection_version: str,
    window_code: str,
    config_hash: str,
) -> str:
    """Deterministic key for transaction-scoped PostgreSQL advisory locking."""
    payload = {
        "topic_id": str(topic_id) if topic_id is not None else None,
        "series_identity": series_identity.model_dump(mode="json"),
        "signal_type": signal_type,
        "detection_version": detection_version,
        "window_code": window_code,
        "config_hash": config_hash,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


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
    effective_config: dict[str, Any] = {
        **cfg.model_dump(mode="json"),
        "window_code": window_code,
    }
    cfg_hash = compute_config_hash(cfg, window_code=window_code)

    obs_points_for_season = [
        ObservationPoint(
            observation_id=pt.observation_id,
            observed_at=pt.observed_at,
            value=float(pt.value),
            granularity=sel.granularity,
            metric_scale=sel.metric_scale,
        )
        for pt in ts_res.points
    ]
    season_res = analyze_seasonality(obs_points_for_season, coverage_ratio=metrics.coverage_ratio)
    seasonal_strength: float | None = None
    in_seasonal_peak = False
    if season_res.confidence != "INSUFFICIENT":
        seasonal_strength = season_res.seasonal_strength
        latest_month = max(pt.observed_at for pt in ts_res.points).month
        in_seasonal_peak = season_res.is_seasonal and latest_month in season_res.peak_months

    result = detect_signals(
        points,
        series_identity=identity,
        coverage_ratio=metrics.coverage_ratio,
        seasonal_strength=seasonal_strength,
        in_seasonal_peak=in_seasonal_peak,
        config=cfg,
    )

    evolution_cfg = SignalEvolutionConfig()
    lock_items = sorted(
        (
            compute_evolution_lock_key(
                topic_id=topic_id,
                series_identity=identity,
                signal_type=sig.signal_type,
                detection_version=sig.detection_version,
                window_code=window_code,
                config_hash=cfg_hash,
            ),
            sig,
        )
        for sig in result.signals
    )
    for lock_key, _ in lock_items:
        await acquire_evolution_lock(session, lock_key)

    persisted: list[DetectedSignalRecord] = []
    for _lock_key, sig in lock_items:
        fp = compute_signal_fingerprint(
            series_identity=identity,
            signal_type=sig.signal_type,
            detection_version=sig.detection_version,
            config_hash=cfg_hash,
            evidence_observation_ids=sig.evidence_observation_ids,
        )
        prev_rec = await get_latest_comparable_signal(
            session,
            topic_id=topic_id,
            provider_code=identity.provider_code,
            market_code=identity.market_code,
            metric_name=identity.metric_name,
            metric_scale=identity.metric_scale,
            granularity=identity.granularity,
            signal_type=sig.signal_type,
            detection_version=sig.detection_version,
            config_hash=cfg_hash,
            exclude_fingerprint=fp,
        )
        rec, created = await insert_signal_idempotent(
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
            config_json=effective_config,
            created_by=created_by,
        )
        if created and prev_rec is not None:
            prev_snap = EvolutionSnapshot(
                signal_id=str(prev_rec.id),
                signal_fingerprint=prev_rec.signal_fingerprint,
                topic_id=str(prev_rec.topic_id) if prev_rec.topic_id is not None else None,
                provider_code=prev_rec.provider_code,
                market_code=prev_rec.market_code,
                metric_name=prev_rec.metric_name,
                metric_scale=prev_rec.metric_scale,
                granularity=prev_rec.granularity,
                signal_type=prev_rec.signal_type,
                detection_version=prev_rec.detection_version,
                window_code=str(prev_rec.config_json.get("window_code") or "") or None,
                config_hash=prev_rec.config_hash,
                confidence=cast(ConfidenceLevel, prev_rec.confidence),
                short_growth_pct=prev_rec.short_growth_pct,
                robust_z_score=prev_rec.robust_z_score,
            )
            curr_snap = EvolutionSnapshot(
                signal_id=str(rec.id),
                signal_fingerprint=rec.signal_fingerprint,
                topic_id=str(rec.topic_id) if rec.topic_id is not None else None,
                provider_code=rec.provider_code,
                market_code=rec.market_code,
                metric_name=rec.metric_name,
                metric_scale=rec.metric_scale,
                granularity=rec.granularity,
                signal_type=rec.signal_type,
                detection_version=rec.detection_version,
                window_code=window_code,
                config_hash=rec.config_hash,
                confidence=cast(ConfidenceLevel, rec.confidence),
                short_growth_pct=rec.short_growth_pct,
                robust_z_score=rec.robust_z_score,
            )
            decision = evaluate_signal_evolution(prev_snap, curr_snap, config=evolution_cfg)
            if decision.target_state is not None:
                rec.lifecycle_state = decision.target_state
                rec.updated_at = utc_now()
                await append_lifecycle_event(
                    session,
                    signal_id=rec.id,
                    previous_state="new",
                    new_state=decision.target_state,
                    actor=SYSTEM_EVOLUTION_ACTOR,
                    reason=decision.reason,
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
