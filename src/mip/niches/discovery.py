"""Pure deterministic Niche Discovery domain logic (Phase 6.1.1).

Scoring formula (NICHE_SCORING_VERSION = "v1.0"):
    niche_score = round(
        weight_opportunity * mean(member.opportunity_score)
        + weight_breadth * min(1.0, breadth_count / 5.0) * 100.0
        + weight_coverage * (mean_coverage_ratio * 100.0),
        2,
    )
Default weights: opportunity=0.60, breadth=0.20, coverage=0.20 (sum = 1.0).
Withheld (niche_score=None, confidence="INSUFFICIENT") if no member has an
opportunity_score or mean_coverage_ratio < min_coverage_for_score.
"""

from __future__ import annotations

import statistics
import uuid
from collections import Counter, defaultdict
from typing import Literal

from pydantic import BaseModel, Field, model_validator

NICHE_DISCOVERY_VERSION = "v1.0"
NICHE_SCORING_VERSION = "v1.0"


class NicheScoringConfig(BaseModel):
    """Versioned deterministic configuration for niche discovery and scoring."""

    weight_opportunity: float = Field(default=0.60, ge=0.0, le=1.0)
    weight_breadth: float = Field(default=0.20, ge=0.0, le=1.0)
    weight_coverage: float = Field(default=0.20, ge=0.0, le=1.0)
    overlap_jaccard_threshold: float = Field(default=0.50, ge=0.0, le=1.0)
    min_coverage_for_score: float = Field(default=0.50, ge=0.0, le=1.0)
    singleton_eligible_classifications: tuple[str, ...] = (
        "Emerging",
        "Rising",
        "Seasonal",
        "Evergreen",
    )

    @model_validator(mode="after")
    def _validate_weights_sum(self) -> NicheScoringConfig:
        total = self.weight_opportunity + self.weight_breadth + self.weight_coverage
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"NicheScoringConfig weights must sum to 1.0, got {total}")
        return self


class TopicSignalInput(BaseModel):
    """Domain input representing a single topic's homogeneous series & analytics."""

    topic_id: uuid.UUID
    slug: str
    title: str
    market_code: str
    provider_code: str
    metric_name: str
    metric_scale: str
    granularity: Literal["daily", "weekly", "monthly"]
    classification: str
    classification_confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    opportunity_score: float | None = None
    coverage_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    is_synthetic: bool = False
    missing_dimensions: list[str] = Field(default_factory=list)


class ClusterInput(BaseModel):
    """Persisted cluster input supplied to discovery."""

    cluster_id: uuid.UUID
    label: str
    algorithm: str
    member_topic_ids: list[uuid.UUID] = Field(default_factory=list)
    member_weights: dict[uuid.UUID, float] = Field(default_factory=dict)


class NicheMemberTopic(BaseModel):
    """Constituent topic inside a discovered niche candidate."""

    topic_id: uuid.UUID
    slug: str
    title: str
    role: Literal["core", "supporting"]
    weight: float = 1.0


class NicheCandidateResult(BaseModel):
    """Deterministic candidate niche with provenance, score, and confidence."""

    slug: str
    title: str
    source_cluster_id: uuid.UUID | None = None
    market_code: str
    provider_code: str
    metric_name: str
    metric_scale: str
    granularity: Literal["daily", "weekly", "monthly"]
    dominant_classification: str
    niche_score: float | None = None
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    breadth_count: int
    coverage_ratio: float
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: Literal["synthetic_only", "real_only", "mixed"]
    missing_dimensions: list[str] = Field(default_factory=list)
    members: list[NicheMemberTopic] = Field(default_factory=list)
    overlapping_niche_slugs: list[str] = Field(default_factory=list)
    insufficient_data_reason: str | None = None


class NicheDiscoveryResult(BaseModel):
    """Complete deterministic output of a niche discovery run."""

    discovery_version: str = NICHE_DISCOVERY_VERSION
    scoring_version: str = NICHE_SCORING_VERSION
    candidates: list[NicheCandidateResult] = Field(default_factory=list)


def _score_candidate(
    *,
    slug: str,
    title: str,
    source_cluster_id: uuid.UUID | None,
    signals: list[TopicSignalInput],
    member_weights: dict[uuid.UUID, float],
    cfg: NicheScoringConfig,
) -> NicheCandidateResult:
    first = signals[0]
    breadth = len(signals)
    mean_cov = round(float(statistics.fmean(s.coverage_ratio for s in signals)), 4)
    opp_scores = [s.opportunity_score for s in signals if s.opportunity_score is not None]

    has_synth = any(s.is_synthetic for s in signals)
    has_real = any(not s.is_synthetic for s in signals)
    if has_synth and has_real:
        data_origin: Literal["synthetic_only", "real_only", "mixed"] = "mixed"
    elif has_synth:
        data_origin = "synthetic_only"
    else:
        data_origin = "real_only"

    missing_dims = sorted({d for s in signals for d in s.missing_dimensions})

    cls_weights: Counter[str] = Counter()
    for s in signals:
        cls_weights[s.classification] += int(round(member_weights.get(s.topic_id, 1.0) * 100))
    dominant_cls = cls_weights.most_common(1)[0][0]

    insufficient_reason: str | None = None
    if not opp_scores:
        niche_score: float | None = None
        confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] = "INSUFFICIENT"
        insufficient_reason = "No constituent topics have an opportunity score."
    elif mean_cov < cfg.min_coverage_for_score:
        niche_score = None
        confidence = "INSUFFICIENT"
        insufficient_reason = (
            f"Mean coverage {mean_cov:.0%} is below minimum {cfg.min_coverage_for_score:.0%}."
        )
    else:
        mean_opp = float(statistics.fmean(opp_scores))
        breadth_norm = min(1.0, breadth / 5.0) * 100.0
        cov_norm = mean_cov * 100.0
        niche_score = round(
            cfg.weight_opportunity * mean_opp
            + cfg.weight_breadth * breadth_norm
            + cfg.weight_coverage * cov_norm,
            2,
        )
        # Confidence reflects evidence reliability/sufficiency, not commercial promise.
        if mean_cov >= 0.85 and breadth >= 2 and not missing_dims:
            confidence = "HIGH"
        elif mean_cov >= 0.70 and not missing_dims:
            confidence = "MEDIUM"
        elif mean_cov >= cfg.min_coverage_for_score:
            confidence = "LOW" if missing_dims else "MEDIUM"
        else:
            confidence = "INSUFFICIENT"

    members = [
        NicheMemberTopic(
            topic_id=s.topic_id,
            slug=s.slug,
            title=s.title,
            role="core" if member_weights.get(s.topic_id, 1.0) >= 0.75 else "supporting",
            weight=round(member_weights.get(s.topic_id, 1.0), 4),
        )
        for s in sorted(signals, key=lambda x: (-member_weights.get(x.topic_id, 1.0), x.slug))
    ]

    return NicheCandidateResult(
        slug=slug,
        title=title,
        source_cluster_id=source_cluster_id,
        market_code=first.market_code,
        provider_code=first.provider_code,
        metric_name=first.metric_name,
        metric_scale=first.metric_scale,
        granularity=first.granularity,
        dominant_classification=dominant_cls,
        niche_score=niche_score,
        confidence=confidence,
        breadth_count=breadth,
        coverage_ratio=mean_cov,
        contains_synthetic_data=has_synth,
        contains_real_data=has_real,
        data_origin=data_origin,
        missing_dimensions=missing_dims,
        members=members,
        insufficient_data_reason=insufficient_reason,
    )


def discover_niches(
    topics: list[TopicSignalInput],
    clusters: list[ClusterInput],
    *,
    config: NicheScoringConfig | None = None,
) -> NicheDiscoveryResult:
    """Discover and score candidate niches without mixing incompatible series."""
    cfg = config or NicheScoringConfig()
    if not topics:
        return NicheDiscoveryResult()

    # Group topics by strict compatible-series key.
    series_groups: dict[
        tuple[str, str, str, str, Literal["daily", "weekly", "monthly"]],
        dict[uuid.UUID, TopicSignalInput],
    ] = defaultdict(dict)
    for t in topics:
        key = (t.market_code.upper(), t.provider_code, t.metric_name, t.metric_scale, t.granularity)
        series_groups[key][t.topic_id] = t

    candidates: list[NicheCandidateResult] = []
    clustered_topic_ids: set[tuple[tuple[str, str, str, str, str], uuid.UUID]] = set()

    for series_key, topic_map in sorted(series_groups.items()):
        for cl in sorted(clusters, key=lambda c: c.label):
            member_signals = [topic_map[tid] for tid in cl.member_topic_ids if tid in topic_map]
            if len(member_signals) < 2:
                continue
            for s in member_signals:
                clustered_topic_ids.add((series_key, s.topic_id))
            slug = f"{cl.label}-{series_key[0].lower()}-{series_key[1]}"
            candidates.append(
                _score_candidate(
                    slug=slug,
                    title=cl.label,
                    source_cluster_id=cl.cluster_id,
                    signals=member_signals,
                    member_weights=cl.member_weights,
                    cfg=cfg,
                )
            )

        for tid, sig in sorted(topic_map.items(), key=lambda kv: kv[1].slug):
            if (series_key, tid) in clustered_topic_ids:
                continue
            if (
                sig.opportunity_score is None
                or sig.classification not in cfg.singleton_eligible_classifications
            ):
                continue
            slug = f"{sig.slug}-{series_key[0].lower()}-{series_key[1]}"
            candidates.append(
                _score_candidate(
                    slug=slug,
                    title=sig.title,
                    source_cluster_id=None,
                    signals=[sig],
                    member_weights={tid: 1.0},
                    cfg=cfg,
                )
            )

    # Flag overlapping candidates via Jaccard similarity (never merge or delete).
    member_sets = [{m.topic_id for m in c.members} for c in candidates]
    for i, cand in enumerate(candidates):
        overlaps: list[str] = []
        for j, other in enumerate(candidates):
            if i == j:
                continue
            union = member_sets[i] | member_sets[j]
            if not union:
                continue
            jaccard = len(member_sets[i] & member_sets[j]) / len(union)
            if jaccard >= cfg.overlap_jaccard_threshold:
                overlaps.append(other.slug)
        cand.overlapping_niche_slugs = sorted(overlaps)

    candidates.sort(
        key=lambda c: (
            c.niche_score is None,
            -(c.niche_score or 0.0),
            c.slug,
        )
    )
    return NicheDiscoveryResult(candidates=candidates)
