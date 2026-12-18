"""Pure deterministic Market & Niche Comparison domain (Phase 6.2.1)."""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from mip.niches.discovery import NICHE_SCORING_VERSION, NicheCandidateResult, NicheScoringConfig

COMPARISON_VERSION = "v1.0"
_CONFIDENCE_ORDER = {"INSUFFICIENT": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
_CONFIDENCE_BY_RANK = {0: "INSUFFICIENT", 1: "LOW", 2: "MEDIUM", 3: "HIGH"}


class NicheComparisonInput(BaseModel):
    """Input wrapper for a single discovered niche candidate to compare."""

    niche_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    candidate: NicheCandidateResult
    window_code: str = "24m"
    scoring_version: str = NICHE_SCORING_VERSION
    scoring_config: NicheScoringConfig = Field(default_factory=NicheScoringConfig)
    analysis_start: datetime | None = None
    analysis_end: datetime | None = None
    growth_rate_pct: float | None = None
    volatility_cv: float | None = None
    seasonal_strength: float | None = None

    @model_validator(mode="after")
    def _validate_fields(self) -> NicheComparisonInput:
        if (
            self.analysis_start is not None
            and self.analysis_end is not None
            and self.analysis_start > self.analysis_end
        ):
            raise ValueError("analysis_start must be <= analysis_end.")
        for name in ("growth_rate_pct", "volatility_cv", "seasonal_strength"):
            val = getattr(self, name)
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} must be finite.")
        return self


class CompatibilityAssessment(BaseModel):
    """Explicit compatibility classification and reasons."""

    status: Literal["comparable", "partially_comparable", "not_comparable"]
    reasons: list[str] = Field(default_factory=list)
    excluded_dimensions: list[str] = Field(default_factory=list)
    scoring_compatible: bool = True
    temporal_compatible: bool = True


class NicheDimensionDelta(BaseModel):
    """Per-dimension comparison values and optional winner."""

    dimension: str
    values_by_slug: dict[str, float | str | None] = Field(default_factory=dict)
    winner_slug: str | None = None
    comparable: bool = True
    note: str | None = None


class NicheSimilaritySummary(BaseModel):
    """Pairwise structural similarity between two niches (separate from opportunity)."""

    pair: tuple[str, str]
    topic_jaccard: float
    shared_topic_slugs: list[str] = Field(default_factory=list)
    same_classification: bool


class NicheComparisonResult(BaseModel):
    """Complete deterministic comparison output."""

    comparison_version: str = COMPARISON_VERSION
    compared_slugs: list[str] = Field(default_factory=list)
    compatibility: CompatibilityAssessment
    dimensions: list[NicheDimensionDelta] = Field(default_factory=list)
    similarities: list[NicheSimilaritySummary] = Field(default_factory=list)
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: Literal["synthetic_only", "real_only", "mixed"]
    missing_dimensions: list[str] = Field(default_factory=list)
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]


def _assess_compatibility(inputs: list[NicheComparisonInput]) -> CompatibilityAssessment:
    scales = {i.candidate.metric_scale for i in inputs}
    granularities = {i.candidate.granularity for i in inputs}
    metrics = {i.candidate.metric_name for i in inputs}
    markets = {i.candidate.market_code.upper() for i in inputs}
    providers = {i.candidate.provider_code for i in inputs}
    windows = {i.window_code for i in inputs}
    scoring_vers = {i.scoring_version for i in inputs}
    scoring_cfgs = {i.scoring_config.model_dump_json() for i in inputs}

    reasons: list[str] = []
    excluded: list[str] = []

    if len(scales) > 1 or len(granularities) > 1 or len(metrics) > 1:
        if len(scales) > 1:
            reasons.append(f"Incompatible metric scales: {sorted(scales)}.")
        if len(granularities) > 1:
            reasons.append(f"Incompatible granularities: {sorted(granularities)}.")
        if len(metrics) > 1:
            reasons.append(f"Incompatible metric names: {sorted(metrics)}.")
        excluded.extend(["niche_score", "growth_rate_pct", "volatility_cv", "seasonal_strength"])
        return CompatibilityAssessment(
            status="not_comparable",
            reasons=reasons,
            excluded_dimensions=excluded,
            scoring_compatible=False,
            temporal_compatible=False,
        )

    partial = False
    scoring_ok = len(scoring_vers) == 1 and len(scoring_cfgs) == 1
    if not scoring_ok:
        partial = True
        reasons.append("Scoring versions or configurations differ; scores are contextual only.")
        excluded.append("niche_score")

    temporal_ok = len(windows) == 1
    if not temporal_ok:
        partial = True
        reasons.append(f"Analysis windows differ: {sorted(windows)}.")
        excluded.extend(["growth_rate_pct", "volatility_cv", "seasonal_strength"])

    dated = [i for i in inputs if i.analysis_start is not None and i.analysis_end is not None]
    if 0 < len(dated) < len(inputs):
        partial = True
        temporal_ok = False
        reasons.append(
            "Some niches lack analysis date bounds; temporal periods cannot be verified."
        )
        for dim in ("growth_rate_pct", "volatility_cv", "seasonal_strength"):
            if dim not in excluded:
                excluded.append(dim)
    elif len(dated) >= 2:
        overlap_start = max(i.analysis_start for i in dated if i.analysis_start is not None)
        overlap_end = min(i.analysis_end for i in dated if i.analysis_end is not None)
        distinct_ranges = {(i.analysis_start, i.analysis_end) for i in dated}
        if overlap_start > overlap_end:
            partial = True
            temporal_ok = False
            reasons.append("Analysis time ranges do not overlap.")
            for dim in ("growth_rate_pct", "volatility_cv", "seasonal_strength"):
                if dim not in excluded:
                    excluded.append(dim)
        elif len(distinct_ranges) > 1:
            partial = True
            temporal_ok = False
            reasons.append("Analysis time ranges only partially overlap.")
            for dim in ("growth_rate_pct", "volatility_cv", "seasonal_strength"):
                if dim not in excluded:
                    excluded.append(dim)

    if len(markets) > 1:
        partial = True
        reasons.append(f"Different geographic markets: {sorted(markets)}.")
    if len(providers) > 1:
        partial = True
        reasons.append(f"Different providers: {sorted(providers)}.")

    status: Literal["comparable", "partially_comparable"] = (
        "partially_comparable" if partial else "comparable"
    )
    return CompatibilityAssessment(
        status=status,
        reasons=reasons,
        excluded_dimensions=sorted(set(excluded)),
        scoring_compatible=scoring_ok,
        temporal_compatible=temporal_ok,
    )


def compare_niches(inputs: list[NicheComparisonInput]) -> NicheComparisonResult:
    """Deterministically compare two or more discovered niches."""
    if len(inputs) < 2:
        raise ValueError("At least two niches are required for comparison.")
    slugs = [i.candidate.slug for i in inputs]
    if len(set(slugs)) != len(slugs):
        raise ValueError("Duplicate niche slugs cannot be compared.")

    ordered = sorted(inputs, key=lambda x: x.candidate.slug)
    compat = _assess_compatibility(ordered)

    has_synth = any(i.candidate.contains_synthetic_data for i in ordered)
    has_real = any(i.candidate.contains_real_data for i in ordered)
    if has_synth and has_real:
        data_origin: Literal["synthetic_only", "real_only", "mixed"] = "mixed"
    elif has_synth:
        data_origin = "synthetic_only"
    else:
        data_origin = "real_only"

    missing_dims = sorted({d for i in ordered for d in i.candidate.missing_dimensions})

    # Opportunity score comparison (never declare winner if incompatible or missing)
    scores_by_slug = {i.candidate.slug: i.candidate.niche_score for i in ordered}
    all_have_score = all(v is not None for v in scores_by_slug.values())
    score_comparable = (
        compat.status != "not_comparable" and compat.scoring_compatible and all_have_score
    )
    score_winner: str | None = None
    score_note: str | None = (
        None if score_comparable else "Contextual only; not directly comparable."
    )
    if score_comparable and compat.status == "comparable":
        max_score = max(v for v in scores_by_slug.values() if v is not None)
        leaders = [slug for slug, val in scores_by_slug.items() if val == max_score]
        if len(leaders) == 1:
            score_winner = leaders[0]
        else:
            score_note = "Tied niche_score; no single winner."

    dimensions: list[NicheDimensionDelta] = [
        NicheDimensionDelta(
            dimension="niche_score",
            values_by_slug={k: v for k, v in scores_by_slug.items()},
            winner_slug=score_winner,
            comparable=score_comparable,
            note=score_note,
        ),
        NicheDimensionDelta(
            dimension="breadth_count",
            values_by_slug={i.candidate.slug: float(i.candidate.breadth_count) for i in ordered},
            winner_slug=None,
            comparable=True,
        ),
        NicheDimensionDelta(
            dimension="coverage_ratio",
            values_by_slug={i.candidate.slug: i.candidate.coverage_ratio for i in ordered},
            winner_slug=None,
            comparable=True,
        ),
    ]

    for dim_name in ("growth_rate_pct", "volatility_cv", "seasonal_strength"):
        vals = {i.candidate.slug: getattr(i, dim_name) for i in ordered}
        dim_ok = (
            compat.status != "not_comparable"
            and compat.temporal_compatible
            and all(v is not None for v in vals.values())
        )
        dimensions.append(
            NicheDimensionDelta(
                dimension=dim_name,
                values_by_slug=vals,
                winner_slug=None,
                comparable=dim_ok,
                note=None if dim_ok else "Excluded or incomplete.",
            )
        )

    # Pairwise structural similarity
    similarities: list[NicheSimilaritySummary] = []
    for idx_a in range(len(ordered)):
        for idx_b in range(idx_a + 1, len(ordered)):
            a, b = ordered[idx_a], ordered[idx_b]
            set_a = {m.topic_id for m in a.candidate.members}
            set_b = {m.topic_id for m in b.candidate.members}
            union = set_a | set_b
            jaccard = round(len(set_a & set_b) / len(union), 4) if union else 0.0
            slugs_a = {m.topic_id: m.slug for m in a.candidate.members}
            shared_slugs = sorted(slugs_a[tid] for tid in (set_a & set_b))
            similarities.append(
                NicheSimilaritySummary(
                    pair=(a.candidate.slug, b.candidate.slug),
                    topic_jaccard=jaccard,
                    shared_topic_slugs=shared_slugs,
                    same_classification=(
                        a.candidate.dominant_classification == b.candidate.dominant_classification
                    ),
                )
            )

    min_rank = min(_CONFIDENCE_ORDER[i.candidate.confidence] for i in ordered)
    if compat.status == "not_comparable":
        final_rank = 0
    elif compat.status == "partially_comparable" and min_rank > 1:
        final_rank = min_rank - 1
    else:
        final_rank = min_rank
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] = _CONFIDENCE_BY_RANK[final_rank]  # type: ignore[assignment]

    return NicheComparisonResult(
        compared_slugs=[i.candidate.slug for i in ordered],
        compatibility=compat,
        dimensions=dimensions,
        similarities=similarities,
        contains_synthetic_data=has_synth,
        contains_real_data=has_real,
        data_origin=data_origin,
        missing_dimensions=missing_dims,
        confidence=confidence,
    )
