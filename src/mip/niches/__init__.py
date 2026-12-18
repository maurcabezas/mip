"""Pure deterministic Niche Discovery domain (Phase 6.1.1)."""

from mip.niches.comparison import (
    COMPARISON_VERSION,
    CompatibilityAssessment,
    NicheComparisonInput,
    NicheComparisonResult,
    NicheDimensionDelta,
    NicheSimilaritySummary,
    compare_niches,
)
from mip.niches.discovery import (
    NICHE_DISCOVERY_VERSION,
    NICHE_SCORING_VERSION,
    ClusterInput,
    NicheCandidateResult,
    NicheDiscoveryResult,
    NicheMemberTopic,
    NicheScoringConfig,
    TopicSignalInput,
    discover_niches,
)

__all__ = [
    "COMPARISON_VERSION",
    "NICHE_DISCOVERY_VERSION",
    "NICHE_SCORING_VERSION",
    "ClusterInput",
    "CompatibilityAssessment",
    "NicheCandidateResult",
    "NicheComparisonInput",
    "NicheComparisonResult",
    "NicheDimensionDelta",
    "NicheDiscoveryResult",
    "NicheMemberTopic",
    "NicheScoringConfig",
    "NicheSimilaritySummary",
    "TopicSignalInput",
    "compare_niches",
    "discover_niches",
]
