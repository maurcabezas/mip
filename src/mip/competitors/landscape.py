"""Pure deterministic Competitive Landscape Snapshot domain (Phase 6.3.4.1)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from mip.competitors.metrics import (
    assess_evidence_confidence,
    compute_catalogue_characteristics,
    compute_price_distributions,
    summarize_provenance,
)
from mip.competitors.models import (
    CatalogueCharacteristics,
    CompetitiveConfidence,
    CompetitiveMetricsConfig,
    ListingObservation,
    PriceDistribution,
    ProvenanceSummary,
)

LANDSCAPE_SNAPSHOT_VERSION = "v1.0"

_DEFAULT_LIMITATIONS: tuple[str, ...] = (
    "Reflects only the selected observed sample, not the entire market.",
    "Asking prices are not transaction prices and do not imply sales or demand.",
    "Absence of a listing in a later observation does not establish product removal.",
)


class LandscapeScope(BaseModel):
    """Explicit filters defining the scope of a competitive landscape snapshot."""

    model_config = ConfigDict(frozen=True)

    platform_code: str | None = None
    category: str | None = None
    competitor_keys: list[str] = Field(default_factory=list)
    observed_after: datetime | None = None
    observed_before: datetime | None = None


class CompetitorLandscapeEntry(BaseModel):
    """Per-competitor summary within a competitive landscape snapshot."""

    model_config = ConfigDict(frozen=True)

    competitor_key: str
    observation_count: int
    identified_listing_count: int
    unidentified_observation_count: int
    catalogue: CatalogueCharacteristics
    price_distributions: list[PriceDistribution] = Field(default_factory=list)
    provenance: ProvenanceSummary
    confidence: CompetitiveConfidence


class CompetitiveLandscapeSnapshot(BaseModel):
    """Immutable deterministic snapshot of observed competitive evidence."""

    model_config = ConfigDict(frozen=True)

    snapshot_version: str = LANDSCAPE_SNAPSHOT_VERSION
    scope: LandscapeScope
    generated_at: datetime
    competitor_count: int
    observation_count: int
    identified_listing_count: int
    unidentified_observation_count: int
    is_observed_sample_only: bool = True
    overall_price_distributions: list[PriceDistribution] = Field(default_factory=list)
    overall_catalogue: CatalogueCharacteristics
    competitors: list[CompetitorLandscapeEntry] = Field(default_factory=list)
    provenance: ProvenanceSummary
    confidence: CompetitiveConfidence
    limitations: list[str] = Field(default_factory=list)


def _select_latest_identified(
    observations: list[ListingObservation],
) -> tuple[list[ListingObservation], int, int]:
    """Return (latest_identified + unidentified, identified_count, unidentified_count)."""
    by_listing: dict[tuple[str, str], ListingObservation] = {}
    unidentified: list[ListingObservation] = []

    for obs in observations:
        ext_id = obs.external_listing_id.strip() if obs.external_listing_id else ""
        if not ext_id:
            unidentified.append(obs)
            continue
        key = (obs.competitor_key, ext_id)
        prev = by_listing.get(key)
        if prev is None or (obs.observed_at, obs.collected_at, obs.observation_id) > (
            prev.observed_at,
            prev.collected_at,
            prev.observation_id,
        ):
            by_listing[key] = obs

    latest_identified = sorted(
        by_listing.values(), key=lambda o: (o.competitor_key, o.external_listing_id or "")
    )
    unidentified_sorted = sorted(unidentified, key=lambda o: o.observation_id)
    return latest_identified + unidentified_sorted, len(latest_identified), len(unidentified_sorted)


def build_landscape_snapshot(
    observations: list[ListingObservation],
    *,
    scope: LandscapeScope,
    generated_at: datetime,
    config: CompetitiveMetricsConfig | None = None,
) -> CompetitiveLandscapeSnapshot:
    """Build a deterministic CompetitiveLandscapeSnapshot from supplied observations."""
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware.")

    ids = [o.observation_id for o in observations]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate observation_id detected.")

    by_competitor: dict[str, list[ListingObservation]] = defaultdict(list)
    for obs in observations:
        by_competitor[obs.competitor_key].append(obs)

    entries: list[CompetitorLandscapeEntry] = []
    for comp_key in sorted(by_competitor.keys()):
        comp_obs = by_competitor[comp_key]
        latest_obs, id_count, unid_count = _select_latest_identified(comp_obs)
        entries.append(
            CompetitorLandscapeEntry(
                competitor_key=comp_key,
                observation_count=len(comp_obs),
                identified_listing_count=id_count,
                unidentified_observation_count=unid_count,
                catalogue=compute_catalogue_characteristics(latest_obs),
                price_distributions=compute_price_distributions(latest_obs),
                provenance=summarize_provenance(comp_obs),
                confidence=assess_evidence_confidence(latest_obs, config),
            )
        )

    overall_latest, total_id, total_unid = _select_latest_identified(observations)
    overall_prov = summarize_provenance(observations)
    overall_conf = assess_evidence_confidence(overall_latest, config)

    limitations = list(_DEFAULT_LIMITATIONS)
    if overall_prov.contains_synthetic_data:
        limitations.append("Contains synthetic observations; do not interpret as real market data.")
    if total_unid > 0:
        limitations.append(
            f"{total_unid} observation(s) lack external_listing_id and are counted separately."
        )
    if overall_conf.level == "INSUFFICIENT":
        limitations.append("Evidence sample is insufficient for reliable competitive conclusions.")

    return CompetitiveLandscapeSnapshot(
        snapshot_version=LANDSCAPE_SNAPSHOT_VERSION,
        scope=scope,
        generated_at=generated_at,
        competitor_count=len(entries),
        observation_count=len(observations),
        identified_listing_count=total_id,
        unidentified_observation_count=total_unid,
        is_observed_sample_only=True,
        overall_price_distributions=compute_price_distributions(overall_latest),
        overall_catalogue=compute_catalogue_characteristics(overall_latest),
        competitors=entries,
        provenance=overall_prov,
        confidence=overall_conf,
        limitations=limitations,
    )
