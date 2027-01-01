"""Application service for Phase 6.5.2 Opportunity Ranking persistence."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, cast

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from mip.opportunities.models import (
    OPPORTUNITY_RANKING_VERSION,
    OpportunityInput,
    OpportunityRankingResult,
    OpportunitySignalInput,
    RankingWeightsConfig,
)
from mip.opportunities.scorer import compute_ranking_config_hash, rank_opportunities
from mip.signals.models import ConfidenceLevel, SeriesIdentity, SignalLifecycle, SignalType
from mip.storage.base import utc_now
from mip.storage.models.niches import NicheCandidateRecord, NicheDiscoveryRunRecord
from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord
from mip.storage.models.signals import DetectedSignalRecord
from mip.storage.opportunities_repo import insert_ranking_snapshot


class OpportunityNotFoundError(Exception):
    """Raised when a requested ranking snapshot or niche candidate is missing."""


def compute_result_checksum(result_json: dict[str, Any]) -> str:
    """Compute canonical SHA-256 checksum of a serialised ranking result."""
    payload = json.dumps(result_json, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _signal_record_to_input(rec: DetectedSignalRecord) -> OpportunitySignalInput:
    return OpportunitySignalInput(
        signal_id=str(rec.id),
        series_identity=SeriesIdentity(
            provider_code=rec.provider_code,
            market_code=rec.market_code,
            metric_name=rec.metric_name,
            metric_scale=rec.metric_scale,
            granularity=rec.granularity,
        ),
        signal_type=cast(SignalType, rec.signal_type),
        lifecycle_state=cast(SignalLifecycle, rec.lifecycle_state),
        confidence=cast(ConfidenceLevel, rec.confidence),
        first_detected_at=rec.first_detected_at,
    )


async def _load_candidates(
    session: AsyncSession,
    *,
    niche_ids: list[uuid.UUID] | None,
    market_code: str | None,
) -> list[NicheCandidateRecord]:
    if niche_ids is not None:
        if not niche_ids:
            return []
        unique_ids = list(dict.fromkeys(niche_ids))
        stmt = (
            select(NicheCandidateRecord)
            .options(selectinload(NicheCandidateRecord.members))
            .where(NicheCandidateRecord.id.in_(unique_ids))
        )
        if market_code is not None:
            stmt = stmt.where(NicheCandidateRecord.market_code == market_code.strip().upper())
        rows = list((await session.execute(stmt)).scalars().all())
        found_ids = {r.id for r in rows}
        missing = [str(uid) for uid in unique_ids if uid not in found_ids]
        if missing:
            raise OpportunityNotFoundError(f"Niche candidate(s) not found: {', '.join(missing)}")
        return rows

    run_stmt = (
        select(NicheDiscoveryRunRecord)
        .where(NicheDiscoveryRunRecord.status == "succeeded")
        .order_by(
            NicheDiscoveryRunRecord.completed_at.desc().nulls_last(),
            desc(NicheDiscoveryRunRecord.created_at),
            desc(NicheDiscoveryRunRecord.id),
        )
        .limit(1)
    )
    latest_run = (await session.execute(run_stmt)).scalar_one_or_none()
    if latest_run is None:
        return []

    cand_stmt = (
        select(NicheCandidateRecord)
        .options(selectinload(NicheCandidateRecord.members))
        .where(NicheCandidateRecord.run_id == latest_run.id)
    )
    if market_code is not None:
        cand_stmt = cand_stmt.where(NicheCandidateRecord.market_code == market_code.strip().upper())
    return list((await session.execute(cand_stmt)).scalars().all())


async def generate_and_persist_ranking(
    session: AsyncSession,
    *,
    config: RankingWeightsConfig | None = None,
    niche_ids: list[uuid.UUID] | None = None,
    market_code: str | None = None,
    actor: str | None = None,
) -> tuple[OpportunityRankingSnapshotRecord, OpportunityRankingResult]:
    """Load persisted inputs, run pure domain ranker, and store immutable snapshot."""
    cfg = config or RankingWeightsConfig()
    candidates = await _load_candidates(session, niche_ids=niche_ids, market_code=market_code)

    topic_ids: set[uuid.UUID] = set()
    for cand in candidates:
        for member in cand.members:
            topic_ids.add(member.topic_id)

    signals_by_topic: dict[uuid.UUID, list[DetectedSignalRecord]] = {}
    if topic_ids:
        sig_stmt = select(DetectedSignalRecord).where(DetectedSignalRecord.topic_id.in_(topic_ids))
        for sig in (await session.execute(sig_stmt)).scalars().all():
            if sig.topic_id is not None:
                signals_by_topic.setdefault(sig.topic_id, []).append(sig)

    inputs: list[OpportunityInput] = []
    for cand in candidates:
        seen_signal_ids: set[uuid.UUID] = set()
        cand_signals: list[OpportunitySignalInput] = []
        for member in cand.members:
            for sig in signals_by_topic.get(member.topic_id, []):
                if sig.id in seen_signal_ids:
                    continue
                seen_signal_ids.add(sig.id)
                cand_signals.append(_signal_record_to_input(sig))

        # Competitive context is intentionally left unavailable because
        # CompetitiveLandscapeSnapshotRecord does not store market_code or niche_id.
        inputs.append(
            OpportunityInput(
                niche_id=str(cand.id),
                niche_slug=cand.slug,
                title=cand.title,
                market_code=cand.market_code,
                niche_score=cand.niche_score,
                coverage_ratio=cand.coverage_ratio,
                dominant_classification=cand.dominant_classification,
                signals=cand_signals,
                landscape_market_code=None,
                landscape_confidence=None,
                landscape_competitor_count=None,
                contains_synthetic_data=cand.contains_synthetic_data,
                contains_real_data=cand.contains_real_data,
            )
        )

    generated_at = utc_now()
    result = rank_opportunities(inputs, generated_at=generated_at, config=cfg)
    result_json = result.model_dump(mode="json")
    checksum = compute_result_checksum(result_json)

    record = OpportunityRankingSnapshotRecord(
        ranking_version=OPPORTUNITY_RANKING_VERSION,
        config_hash=compute_ranking_config_hash(cfg),
        config_json=cfg.model_dump(mode="json"),
        generated_at=generated_at,
        contains_synthetic_data=result.contains_synthetic_data,
        contains_real_data=result.contains_real_data,
        data_origin=result.data_origin,
        opportunity_count=len(result.opportunities),
        result_json=result_json,
        result_checksum=checksum,
        created_by=actor,
    )
    persisted = await insert_ranking_snapshot(session, record)
    return persisted, result
