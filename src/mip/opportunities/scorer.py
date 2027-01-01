"""Pure deterministic Opportunity Ranking engine (Phase 6.5.1)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from mip.opportunities.models import (
    OPPORTUNITY_RANKING_VERSION,
    DimensionScore,
    OpportunityDataOrigin,
    OpportunityInput,
    OpportunityRankingResult,
    OpportunitySignalInput,
    RankedOpportunity,
    RankingWeightsConfig,
)
from mip.signals.models import ConfidenceLevel

_SIGNAL_POLARITY: dict[str, float] = {
    "emerging": 25.0,
    "accelerating": 15.0,
    "anomalous": 0.0,
    "seasonal_context": 0.0,
    "decelerating": -15.0,
    "declining": -25.0,
}
_LIFECYCLE_MULT: dict[str, float] = {
    "strengthening": 1.25,
    "active": 1.0,
    "new": 0.85,
    "weakening": 0.60,
}
_CONFIDENCE_MULT: dict[str, float] = {
    "HIGH": 1.0,
    "MEDIUM": 0.75,
    "LOW": 0.50,
}

_DEFAULT_LIMITATIONS: tuple[str, ...] = (
    "Experimental hypothesis weights; not empirically validated predictors.",
    "Relative search interest indices are not absolute search volume.",
    "Competitive context uses observed sample counts only, not market share or sales.",
)


def compute_ranking_config_hash(config: RankingWeightsConfig) -> str:
    """Compute canonical SHA-256 hash of a RankingWeightsConfig."""
    payload = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _origin(has_synth: bool, has_real: bool) -> OpportunityDataOrigin:
    if has_synth and has_real:
        return "mixed"
    if has_synth:
        return "synthetic_only"
    if has_real:
        return "real_only"
    return "unknown"


def _select_latest_signals(
    signals: list[OpportunitySignalInput],
) -> list[OpportunitySignalInput]:
    """Select the single latest non-terminal, non-INSUFFICIENT signal per (series, type)."""
    latest: dict[tuple[str, str], OpportunitySignalInput] = {}
    for sig in signals:
        if sig.lifecycle_state in ("resolved", "expired") or sig.confidence == "INSUFFICIENT":
            continue
        series_key = json.dumps(
            sig.series_identity.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        group_key = (series_key, sig.signal_type)
        prev = latest.get(group_key)
        if prev is None or (sig.first_detected_at, sig.signal_id) > (
            prev.first_detected_at,
            prev.signal_id,
        ):
            latest[group_key] = sig
    return sorted(latest.values(), key=lambda s: (s.signal_type, s.signal_id))


def _compute_signal_score(
    signals: list[OpportunitySignalInput],
) -> tuple[float | None, str]:
    selected = _select_latest_signals(signals)
    if not selected:
        return None, "No active non-INSUFFICIENT signals available."
    total_delta = 0.0
    for sig in selected:
        base = _SIGNAL_POLARITY[sig.signal_type]
        lc_mult = _LIFECYCLE_MULT[sig.lifecycle_state]
        c_mult = _CONFIDENCE_MULT[sig.confidence]
        total_delta += base * lc_mult * c_mult
    clamped = max(-50.0, min(50.0, total_delta))
    return round(50.0 + clamped, 2), f"Derived from {len(selected)} deduplicated active signal(s)."


def _compute_competitive_score(item: OpportunityInput) -> tuple[float | None, str]:
    if item.landscape_competitor_count is None or item.landscape_competitor_count <= 0:
        return None, "No observed competitors in landscape sample."
    if item.landscape_confidence in (None, "INSUFFICIENT"):
        return None, "Landscape snapshot confidence is missing or insufficient."
    if (
        item.landscape_market_code is None
        or item.landscape_market_code.strip().upper() != item.market_code.strip().upper()
    ):
        return None, "Landscape market compatibility could not be established."
    raw = round(100.0 / (1.0 + 0.15 * item.landscape_competitor_count), 2)
    return (
        raw,
        f"Observed-sample-only inverse density proxy ({item.landscape_competitor_count} "
        "competitors); not saturation, sales, revenue, or market share.",
    )


def _determine_confidence(
    *,
    available_weight: float,
    coverage_ratio: float | None,
    data_origin: OpportunityDataOrigin,
    landscape_confidence: ConfidenceLevel | None,
) -> ConfidenceLevel:
    """Exhaustive ordered confidence decision tree (zero unclassified gaps)."""
    if available_weight < 0.50 or coverage_ratio is None or coverage_ratio < 0.70:
        return "INSUFFICIENT"
    if data_origin == "synthetic_only":
        return "LOW"
    if (
        available_weight == 1.0
        and coverage_ratio >= 0.90
        and data_origin == "real_only"
        and landscape_confidence == "HIGH"
    ):
        return "HIGH"
    if (
        available_weight >= 0.75
        and coverage_ratio >= 0.80
        and data_origin in ("real_only", "mixed")
    ):
        return "MEDIUM"
    return "LOW"


def rank_opportunities(
    items: list[OpportunityInput],
    *,
    generated_at: datetime,
    config: RankingWeightsConfig | None = None,
) -> OpportunityRankingResult:
    """Deterministically score and rank candidate niches."""
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware.")

    cfg = config or RankingWeightsConfig()
    cfg_hash = compute_ranking_config_hash(cfg)

    any_synth = any(i.contains_synthetic_data for i in items)
    any_real = any(i.contains_real_data for i in items)
    overall_origin = _origin(any_synth, any_real)

    scored: list[RankedOpportunity] = []
    for item in items:
        sig_raw, sig_note = _compute_signal_score(item.signals)
        comp_raw, comp_note = _compute_competitive_score(item)
        cov_raw = round(item.coverage_ratio * 100.0, 2) if item.coverage_ratio is not None else None
        cov_note = (
            "Evidence-quality coverage indicator (not independent demand)."
            if cov_raw is not None
            else "Coverage ratio unavailable."
        )
        niche_note = (
            "Persisted niche_score (already incorporates coverage weighting)."
            if item.niche_score is not None
            else "Niche score unavailable."
        )

        raw_dims = [
            ("niche_quality", item.niche_score, cfg.niche_quality, niche_note),
            ("signal_strength", sig_raw, cfg.signal_strength, sig_note),
            ("data_coverage", cov_raw, cfg.data_coverage, cov_note),
            ("competitive_context", comp_raw, cfg.competitive_context, comp_note),
        ]

        avail_weight = round(sum(w for _, val, w, _ in raw_dims if val is not None), 6)
        missing_dims = [name for name, val, _, _ in raw_dims if val is None]
        item_origin = _origin(item.contains_synthetic_data, item.contains_real_data)
        conf = _determine_confidence(
            available_weight=avail_weight,
            coverage_ratio=item.coverage_ratio,
            data_origin=item_origin,
            landscape_confidence=item.landscape_confidence,
        )

        dimensions: list[DimensionScore] = []
        composite: float | None = None
        if avail_weight >= 0.50:
            contrib_sum = 0.0
            for name, val, w, note in raw_dims:
                if val is None:
                    dimensions.append(
                        DimensionScore(
                            dimension=name,
                            raw_score=None,
                            weight=w,
                            effective_weight=None,
                            weighted_contribution=None,
                            available=False,
                            note=note,
                        )
                    )
                else:
                    eff_w = w / avail_weight
                    contrib = round(val * eff_w, 4)
                    contrib_sum += contrib
                    dimensions.append(
                        DimensionScore(
                            dimension=name,
                            raw_score=val,
                            weight=w,
                            effective_weight=round(eff_w, 4),
                            weighted_contribution=contrib,
                            available=True,
                            note=note,
                        )
                    )
            composite = round(contrib_sum, 2)
        else:
            for name, val, w, note in raw_dims:
                dimensions.append(
                    DimensionScore(
                        dimension=name,
                        raw_score=val,
                        weight=w,
                        effective_weight=None,
                        weighted_contribution=None,
                        available=val is not None,
                        note=note,
                    )
                )

        item_lims = list(_DEFAULT_LIMITATIONS)
        if item.contains_synthetic_data:
            item_lims.append("Contains synthetic data; confidence capped below MEDIUM.")
        if item_origin == "unknown":
            item_lims.append("Data origin unknown; neither synthetic nor real evidence declared.")
        if missing_dims:
            item_lims.append(f"Missing dimensions: {', '.join(missing_dims)}.")

        reasons = [f"{d.dimension}={d.raw_score}" for d in dimensions if d.available]
        scored.append(
            RankedOpportunity(
                rank=0,
                niche_id=item.niche_id,
                niche_slug=item.niche_slug,
                title=item.title,
                market_code=item.market_code,
                composite_score=composite,
                available_weight=avail_weight,
                confidence=conf,
                contains_synthetic_data=item.contains_synthetic_data,
                contains_real_data=item.contains_real_data,
                data_origin=item_origin,
                dimensions=dimensions,
                missing_dimensions=missing_dims,
                reasons=reasons,
                limitations=item_lims,
            )
        )

    ordered = sorted(
        scored,
        key=lambda o: (
            o.composite_score is None,
            -(o.composite_score if o.composite_score is not None else 0.0),
            o.niche_slug,
        ),
    )
    ranked = [opp.model_copy(update={"rank": idx + 1}) for idx, opp in enumerate(ordered)]

    return OpportunityRankingResult(
        ranking_version=OPPORTUNITY_RANKING_VERSION,
        config_hash=cfg_hash,
        generated_at=generated_at,
        contains_synthetic_data=any_synth,
        contains_real_data=any_real,
        data_origin=overall_origin,
        opportunities=ranked,
        limitations=list(_DEFAULT_LIMITATIONS),
    )
