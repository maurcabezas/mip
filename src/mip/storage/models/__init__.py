"""ORM models for Phase 1 & Phase 2."""

from mip.storage.models.analytics import (
    ClusterMembership,
    Embedding,
    OpportunityScore,
    SemanticCluster,
    Topic,
    TopicKeyword,
    TrendClassification,
)
from mip.storage.models.audit import AuditEvent
from mip.storage.models.catalog import GeographicMarket, Keyword
from mip.storage.models.competitors import (
    CompetitiveLandscapeSnapshotRecord,
    CompetitorCsvImportRecord,
    CompetitorListingObservationRecord,
    CompetitorRecord,
)
from mip.storage.models.evidence import ContentEvidence
from mip.storage.models.intelligence import AIIntelligenceReportRecord
from mip.storage.models.jobs import BackgroundJob, JobStatus
from mip.storage.models.niches import (
    NicheCandidateRecord,
    NicheCandidateTopicRecord,
    NicheComparisonRecord,
    NicheDiscoveryRunRecord,
)
from mip.storage.models.observations import (
    DataQualityRecord,
    NormalizedObservation,
    RawObservation,
)
from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord
from mip.storage.models.providers import CollectionJob, Provider, ProviderConfig
from mip.storage.models.reports import MarketReportRecord
from mip.storage.models.signals import DetectedSignalRecord, SignalLifecycleEventRecord

__all__ = [
    "AIIntelligenceReportRecord",
    "AuditEvent",
    "BackgroundJob",
    "ClusterMembership",
    "CollectionJob",
    "CompetitiveLandscapeSnapshotRecord",
    "CompetitorCsvImportRecord",
    "CompetitorListingObservationRecord",
    "CompetitorRecord",
    "ContentEvidence",
    "DataQualityRecord",
    "DetectedSignalRecord",
    "Embedding",
    "GeographicMarket",
    "JobStatus",
    "Keyword",
    "MarketReportRecord",
    "NicheCandidateRecord",
    "NicheCandidateTopicRecord",
    "NicheComparisonRecord",
    "NicheDiscoveryRunRecord",
    "NormalizedObservation",
    "OpportunityRankingSnapshotRecord",
    "OpportunityScore",
    "Provider",
    "ProviderConfig",
    "RawObservation",
    "SemanticCluster",
    "SignalLifecycleEventRecord",
    "Topic",
    "TopicKeyword",
    "TrendClassification",
]
