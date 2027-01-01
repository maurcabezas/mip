"""Pure deterministic Opportunity Ranking domain (Phase 6.5.1)."""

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
from mip.opportunities.scorer import compute_ranking_config_hash, rank_opportunities

__all__ = [
    "OPPORTUNITY_RANKING_VERSION",
    "DimensionScore",
    "OpportunityDataOrigin",
    "OpportunityInput",
    "OpportunityRankingResult",
    "OpportunitySignalInput",
    "RankedOpportunity",
    "RankingWeightsConfig",
    "compute_ranking_config_hash",
    "rank_opportunities",
]
