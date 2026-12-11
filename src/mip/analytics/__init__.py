"""Deterministic analytics, seasonality, classification, scoring, and clustering."""

from mip.analytics.classification import TrendClassificationResult, classify_topic
from mip.analytics.clustering import (
    ClusteringRunResult,
    ClusterItem,
    ClusterMemberResult,
    ClusterResult,
    cluster_items,
)
from mip.analytics.config import (
    ANALYTICS_VERSION,
    CLUSTERING_VERSION,
    SCORING_FORMULA_VERSION,
    AnalyticsThresholds,
    ClusteringConfig,
    ScoringWeights,
)
from mip.analytics.embeddings import (
    BaseEmbeddingClient,
    NullEmbeddingClient,
    build_embedding_client,
)
from mip.analytics.scoring import (
    OpportunityInputs,
    OpportunityScoreResult,
    compute_opportunity_score,
)
from mip.analytics.seasonality import SeasonalityResult, analyze_seasonality
from mip.analytics.timeseries import (
    IncompatibleSeriesError,
    ObservationPoint,
    TimeSeriesMetrics,
    analyze_timeseries,
    slice_points_to_window,
)

__all__ = [
    "ANALYTICS_VERSION",
    "AnalyticsThresholds",
    "BaseEmbeddingClient",
    "CLUSTERING_VERSION",
    "ClusterItem",
    "ClusterMemberResult",
    "ClusterResult",
    "ClusteringConfig",
    "ClusteringRunResult",
    "IncompatibleSeriesError",
    "NullEmbeddingClient",
    "ObservationPoint",
    "OpportunityInputs",
    "OpportunityScoreResult",
    "SCORING_FORMULA_VERSION",
    "ScoringWeights",
    "SeasonalityResult",
    "TimeSeriesMetrics",
    "TrendClassificationResult",
    "analyze_seasonality",
    "analyze_timeseries",
    "build_embedding_client",
    "classify_topic",
    "cluster_items",
    "compute_opportunity_score",
    "slice_points_to_window",
]
