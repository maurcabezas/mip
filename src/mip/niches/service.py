"""Service converting persisted MIP analytics/clusters into Phase 6.1.1 & 6.2.2 inputs."""

from __future__ import annotations

import uuid
from typing import Any, Literal, cast

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.service import get_topic_timeseries
from mip.niches.comparison import NicheComparisonInput, compare_niches
from mip.niches.discovery import (
    ClusterInput,
    NicheCandidateResult,
    NicheMemberTopic,
    NicheScoringConfig,
    TopicSignalInput,
)
from mip.storage.analytics_repo import (
    list_current_clusters,
    list_opportunity_scores,
    list_topics,
    list_trend_classifications,
)
from mip.storage.models.catalog import GeographicMarket
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheComparisonRecord,
    NicheDiscoveryRunRecord,
)
from mip.storage.niches_repo import create_niche_comparison, get_niche_candidates_with_runs


async def load_discovery_inputs(
    session: AsyncSession,
    *,
    market_code: str | None = None,
    window_code: str = "24m",
) -> tuple[list[TopicSignalInput], list[ClusterInput], dict[uuid.UUID, list[int]]]:
    """Load persisted topics, clusters, and analytics into pure discovery inputs."""
    topics = await list_topics(session, limit=500, offset=0)
    trends = await list_trend_classifications(session, window_code=window_code, limit=500, offset=0)
    opps = await list_opportunity_scores(session, window_code=window_code, limit=500, offset=0)
    mkt_rows = (await session.execute(select(GeographicMarket))).scalars().all()
    mkt_code_by_id = {m.id: m.country_code for m in mkt_rows}

    trend_by_topic: dict[uuid.UUID, Any] = {}
    for t in trends:
        if market_code and mkt_code_by_id.get(t.market_id, "").upper() != market_code.upper():
            continue
        trend_by_topic.setdefault(t.topic_id, t)

    opp_by_topic: dict[uuid.UUID, Any] = {}
    for o in opps:
        if market_code and mkt_code_by_id.get(o.market_id, "").upper() != market_code.upper():
            continue
        opp_by_topic.setdefault(o.topic_id, o)

    signals: list[TopicSignalInput] = []
    evidence_by_topic: dict[uuid.UUID, list[int]] = {}

    for topic in topics:
        ts_res = await get_topic_timeseries(
            session,
            topic=topic,
            window_code=window_code,
            market_code=market_code,
        )
        sel = ts_res.selected_series
        metrics = ts_res.metrics
        if sel is None or metrics is None:
            continue

        tr = trend_by_topic.get(topic.id)
        op = opp_by_topic.get(topic.id)
        evidence_by_topic[topic.id] = list(metrics.evidence_observation_ids)

        signals.append(
            TopicSignalInput(
                topic_id=topic.id,
                slug=topic.slug,
                title=topic.title,
                market_code=sel.market_code,
                provider_code=sel.provider_code,
                metric_name=sel.metric_name,
                metric_scale=sel.metric_scale,
                granularity=sel.granularity,
                classification=tr.classification if tr else "Unclassified",
                classification_confidence=cast(
                    Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"],
                    tr.confidence if tr else "INSUFFICIENT",
                ),
                opportunity_score=op.total_score if op else None,
                coverage_ratio=metrics.coverage_ratio,
                is_synthetic=sel.is_synthetic,
                missing_dimensions=list(op.missing_dimensions) if op else [],
            )
        )

    raw_clusters = await list_current_clusters(session)
    clusters = [
        ClusterInput(
            cluster_id=cl.id,
            label=cl.label,
            algorithm=cl.algorithm,
            member_topic_ids=[m.subject_id for m in members if m.subject_type == "topic"],
            member_weights={
                m.subject_id: m.membership_prob for m in members if m.subject_type == "topic"
            },
        )
        for cl, members in raw_clusters
    ]
    return signals, clusters, evidence_by_topic


class ComparisonInputError(ValueError):
    """Raised when comparison request inputs are invalid."""


class ComparisonNotFoundError(LookupError):
    """Raised when one or more requested candidate niches do not exist."""

    def __init__(self, missing_ids: list[uuid.UUID]) -> None:
        self.missing_ids = missing_ids
        formatted = ", ".join(str(mid) for mid in missing_ids)
        super().__init__(f"Niche candidate(s) not found: {formatted}")


class ComparisonSourceIntegrityError(ValueError):
    """Raised when source discovery run state or stored scoring config is invalid."""


def _record_to_candidate(rec: NicheCandidateRecord) -> NicheCandidateResult:
    members = [
        NicheMemberTopic(
            topic_id=m.topic_id,
            slug=m.topic_slug,
            title=m.topic_title,
            role=cast(Literal["core", "supporting"], m.role),
            weight=m.weight,
        )
        for m in rec.members
    ]
    return NicheCandidateResult(
        slug=rec.slug,
        title=rec.title,
        source_cluster_id=rec.source_cluster_id,
        market_code=rec.market_code,
        provider_code=rec.provider_code,
        metric_name=rec.metric_name,
        metric_scale=rec.metric_scale,
        granularity=rec.granularity,
        dominant_classification=rec.dominant_classification,
        niche_score=rec.niche_score,
        confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], rec.confidence),
        breadth_count=rec.breadth_count,
        coverage_ratio=rec.coverage_ratio,
        contains_synthetic_data=rec.contains_synthetic_data,
        contains_real_data=rec.contains_real_data,
        data_origin=cast(Literal["synthetic_only", "real_only", "mixed"], rec.data_origin),
        missing_dimensions=list(rec.missing_dimensions_json),
        overlapping_niche_slugs=list(rec.overlapping_niche_slugs_json),
        insufficient_data_reason=rec.insufficient_data_reason,
        members=members,
    )


def _validate_scoring_config(run: NicheDiscoveryRunRecord) -> NicheScoringConfig:
    if not run.config_json:
        raise ComparisonSourceIntegrityError(
            f"Discovery run {run.id} is missing stored scoring configuration."
        )
    try:
        return NicheScoringConfig.model_validate(run.config_json)
    except ValidationError as exc:
        raise ComparisonSourceIntegrityError(
            f"Discovery run {run.id} has invalid stored scoring configuration."
        ) from exc


async def create_and_persist_comparison(
    session: AsyncSession,
    niche_ids: list[uuid.UUID],
) -> NicheComparisonRecord:
    """Load candidates, run pure compare_niches(), and persist an immutable snapshot."""
    if len(niche_ids) < 2:
        raise ComparisonInputError("At least two candidate niche IDs are required.")
    if len(set(niche_ids)) != len(niche_ids):
        raise ComparisonInputError("Duplicate candidate niche IDs are not allowed.")

    rows = await get_niche_candidates_with_runs(session, niche_ids)
    by_id = {cand.id: (cand, run) for cand, run in rows}
    missing = [nid for nid in niche_ids if nid not in by_id]
    if missing:
        raise ComparisonNotFoundError(missing)

    inputs: list[NicheComparisonInput] = []
    source_run_ids: list[str] = []
    scoring_versions: dict[str, str] = {}

    for nid in niche_ids:
        cand, run = by_id[nid]
        if run.status != "succeeded":
            raise ComparisonSourceIntegrityError(
                f"Discovery run {run.id} for candidate {cand.id} is not completed "
                f"(status={run.status})."
            )
        scoring_cfg = _validate_scoring_config(run)
        inputs.append(
            NicheComparisonInput(
                niche_id=cand.id,
                run_id=run.id,
                candidate=_record_to_candidate(cand),
                window_code=run.window_code,
                scoring_version=run.scoring_version,
                scoring_config=scoring_cfg,
            )
        )
        run_id_str = str(run.id)
        if run_id_str not in source_run_ids:
            source_run_ids.append(run_id_str)
        scoring_versions[str(cand.id)] = run.scoring_version

    try:
        result = compare_niches(inputs)
    except ValueError as exc:
        raise ComparisonInputError(str(exc)) from exc

    winner_slug: str | None = None
    for dim in result.dimensions:
        if dim.dimension == "niche_score":
            winner_slug = dim.winner_slug
            break

    return await create_niche_comparison(
        session,
        comparison_version=result.comparison_version,
        compatibility_status=result.compatibility.status,
        confidence=result.confidence,
        contains_synthetic_data=result.contains_synthetic_data,
        contains_real_data=result.contains_real_data,
        data_origin=result.data_origin,
        winner_slug=winner_slug,
        candidate_niche_ids=[str(nid) for nid in niche_ids],
        compared_slugs=list(result.compared_slugs),
        source_run_ids=source_run_ids,
        scoring_versions=scoring_versions,
        result_json=result.model_dump(mode="json"),
    )
