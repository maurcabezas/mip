"""Pure deterministic Niche Discovery domain (Phase 6.1.1)."""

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
    "NICHE_DISCOVERY_VERSION",
    "NICHE_SCORING_VERSION",
    "ClusterInput",
    "NicheCandidateResult",
    "NicheDiscoveryResult",
    "NicheMemberTopic",
    "NicheScoringConfig",
    "TopicSignalInput",
    "discover_niches",
]
