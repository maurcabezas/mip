"""Pure deterministic competitive metrics for Phase 6.3.1."""

from __future__ import annotations

from collections import defaultdict

from mip.competitors.models import (
    CatalogueCharacteristics,
    CompetitiveConfidence,
    CompetitiveMetricsConfig,
    CompetitorIdentity,
    CompetitorIdentityKey,
    ListingChangesSummary,
    ListingObservation,
    PriceChangeEntry,
    PriceDistribution,
    PriceType,
    ProvenanceSummary,
)
from mip.competitors.validation import slugify_name


def compute_identity_key(identity: CompetitorIdentity) -> CompetitorIdentityKey:
    """Compute a deterministic identity key following priority rules."""
    if identity.external_id and identity.external_id.strip():
        ext = identity.external_id.strip()
        return CompetitorIdentityKey(
            key=f"{identity.platform_code}:id:{ext}",
            match_kind="platform_external_id",
            confirmed_identity=True,
        )
    if identity.normalized_domain:
        return CompetitorIdentityKey(
            key=f"{identity.platform_code}:domain:{identity.normalized_domain}",
            match_kind="platform_domain",
            confirmed_identity=True,
        )
    slug = slugify_name(identity.canonical_name)
    return CompetitorIdentityKey(
        key=f"{identity.platform_code}:name:{slug}",
        match_kind="name_candidate",
        confirmed_identity=False,
    )


def _check_unique_observation_ids(observations: list[ListingObservation]) -> None:
    ids = [obs.observation_id for obs in observations]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate observation_id detected.")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 4)
    idx = (len(sorted_vals) - 1) * pct
    lower = int(idx)
    upper = min(lower + 1, len(sorted_vals) - 1)
    frac = idx - lower
    return round(sorted_vals[lower] + (sorted_vals[upper] - sorted_vals[lower]) * frac, 4)


def summarize_provenance(observations: list[ListingObservation]) -> ProvenanceSummary:
    """Aggregate synthetic/real provenance flags deterministically."""
    _check_unique_observation_ids(observations)
    has_synth = any(o.is_synthetic for o in observations)
    has_real = any(not o.is_synthetic for o in observations)
    if has_synth and has_real:
        origin = "mixed"
    elif has_synth:
        origin = "synthetic_only"
    else:
        origin = "real_only"
    sources = sorted({o.source_type for o in observations})
    return ProvenanceSummary(
        contains_synthetic_data=has_synth,
        contains_real_data=has_real,
        data_origin=origin,
        source_types=sources,
    )


def compute_price_distributions(
    observations: list[ListingObservation],
) -> list[PriceDistribution]:
    """Compute asking-price distributions grouped strictly by (currency, price_type)."""
    _check_unique_observation_ids(observations)
    buckets: dict[tuple[str, PriceType], list[float]] = defaultdict(list)
    for obs in observations:
        if obs.asking_price is None or obs.currency is None:
            continue
        buckets[(obs.currency, obs.price_type)].append(obs.asking_price)

    results: list[PriceDistribution] = []
    for currency, price_type in sorted(buckets.keys()):
        vals = sorted(buckets[(currency, price_type)])
        results.append(
            PriceDistribution(
                currency=currency,
                price_type=price_type,
                count=len(vals),
                minimum=round(vals[0], 4),
                p25=_percentile(vals, 0.25),
                median=_percentile(vals, 0.50),
                p75=_percentile(vals, 0.75),
                maximum=round(vals[-1], 4),
            )
        )
    return results


def compute_catalogue_characteristics(
    observations: list[ListingObservation],
) -> CatalogueCharacteristics:
    """Characterise the observed sample of listings (not total store catalogue)."""
    _check_unique_observation_ids(observations)
    if not observations:
        return CatalogueCharacteristics(
            observed_listing_count=0,
            observed_category_count=0,
            categories=[],
            attribute_key_coverage={},
        )

    listing_keys = {o.external_listing_id or o.observation_id for o in observations}
    categories = sorted(
        {o.category.strip() for o in observations if o.category and o.category.strip()}
    )
    attr_counts: dict[str, int] = defaultdict(int)
    for obs in observations:
        for key in obs.attributes:
            attr_counts[key] += 1
    total = len(observations)
    coverage = {k: round(attr_counts[k] / total, 4) for k in sorted(attr_counts.keys())}

    return CatalogueCharacteristics(
        observed_listing_count=len(listing_keys),
        observed_category_count=len(categories),
        categories=categories,
        attribute_key_coverage=coverage,
        is_observed_sample_only=True,
    )


def compute_listing_changes(
    previous: list[ListingObservation],
    current: list[ListingObservation],
) -> ListingChangesSummary:
    """Compute deterministic differences between two observation snapshots."""
    _check_unique_observation_ids(previous)
    _check_unique_observation_ids(current)

    prev_map = {o.external_listing_id or o.observation_id: o for o in previous}
    curr_map = {o.external_listing_id or o.observation_id: o for o in current}

    prev_keys = set(prev_map.keys())
    curr_keys = set(curr_map.keys())

    newly_observed = sorted(curr_keys - prev_keys)
    no_longer_observed = sorted(prev_keys - curr_keys)

    price_changes: list[PriceChangeEntry] = []
    availability_changes = []
    for key in sorted(prev_keys & curr_keys):
        p, c = prev_map[key], curr_map[key]
        if (
            p.asking_price is not None
            and c.asking_price is not None
            and p.currency == c.currency
            and p.currency is not None
            and p.asking_price != c.asking_price
        ):
            price_changes.append(
                PriceChangeEntry(
                    listing_key=key,
                    currency=p.currency,
                    previous_price=p.asking_price,
                    current_price=c.asking_price,
                    delta=round(c.asking_price - p.asking_price, 4),
                )
            )
        if p.availability_status != c.availability_status:
            from mip.competitors.models import AvailabilityChangeEntry

            availability_changes.append(
                AvailabilityChangeEntry(
                    listing_key=key,
                    previous_status=p.availability_status,
                    current_status=c.availability_status,
                )
            )

    return ListingChangesSummary(
        newly_observed=newly_observed,
        no_longer_observed=no_longer_observed,
        price_changes=price_changes,
        availability_changes=availability_changes,
        absence_implies_removal=False,
    )


def assess_evidence_confidence(
    observations: list[ListingObservation],
    config: CompetitiveMetricsConfig | None = None,
) -> CompetitiveConfidence:
    """Assess evidence sufficiency deterministically (not commercial opportunity)."""
    _check_unique_observation_ids(observations)
    cfg = config or CompetitiveMetricsConfig()
    count = len(observations)
    if count == 0:
        return CompetitiveConfidence(
            level="INSUFFICIENT",
            observation_count=0,
            price_completeness=0.0,
            reasons=["No observations supplied."],
        )

    priced = sum(1 for o in observations if o.asking_price is not None and o.currency is not None)
    completeness = round(priced / count, 4)
    reasons: list[str] = []

    if count < cfg.min_observations_low:
        reasons.append(f"Observation count ({count}) below minimum ({cfg.min_observations_low}).")
        return CompetitiveConfidence(
            level="INSUFFICIENT",
            observation_count=count,
            price_completeness=completeness,
            reasons=reasons,
        )

    if count >= cfg.min_observations_high and completeness >= cfg.min_price_completeness_high:
        return CompetitiveConfidence(
            level="HIGH",
            observation_count=count,
            price_completeness=completeness,
            reasons=["Sufficient sample size and price completeness."],
        )
    if count >= cfg.min_observations_medium and completeness >= cfg.min_price_completeness_medium:
        reasons.append("Moderate sample size or partial price completeness.")
        return CompetitiveConfidence(
            level="MEDIUM",
            observation_count=count,
            price_completeness=completeness,
            reasons=reasons,
        )
    reasons.append("Limited sample size or low price completeness.")
    return CompetitiveConfidence(
        level="LOW",
        observation_count=count,
        price_completeness=completeness,
        reasons=reasons,
    )
