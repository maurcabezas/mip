"""Deterministic semantic clustering (embedding cosine or lexical fallback)."""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass

from mip.analytics.config import CLUSTERING_VERSION, ClusteringConfig


@dataclass(frozen=True)
class ClusterItem:
    """Input item for deterministic clustering."""

    subject_id: uuid.UUID
    label: str
    subject_type: str = "topic"


@dataclass(frozen=True)
class ClusterMemberResult:
    """Membership record inside a deterministic cluster."""

    subject_id: uuid.UUID
    subject_type: str
    label: str
    distance_to_centroid: float
    membership_prob: float


@dataclass(frozen=True)
class ClusterResult:
    """Single deterministic cluster with coherence and member assignments."""

    label: str
    coherence_score: float
    members: list[ClusterMemberResult]


@dataclass(frozen=True)
class ClusteringRunResult:
    """Complete deterministic clustering run output."""

    algorithm: str
    algorithm_version: str
    similarity_threshold: float
    clusters: list[ClusterResult]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _lexical_grams(text: str) -> set[str]:
    clean = re.sub(r"[^a-z0-9\s]", " ", text.lower()).strip()
    tokens = {t for t in clean.split() if len(t) >= 2}
    grams: set[str] = set(tokens)
    compact = clean.replace(" ", "")
    for i in range(max(0, len(compact) - 2)):
        grams.add(compact[i : i + 3])
    return grams


def _lexical_similarity(a: str, b: str) -> float:
    ga = _lexical_grams(a)
    gb = _lexical_grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def cluster_items(
    items: list[ClusterItem],
    *,
    embeddings: dict[uuid.UUID, list[float]] | None = None,
    config: ClusteringConfig | None = None,
) -> ClusteringRunResult:
    """Deterministically cluster items using cosine embeddings or lexical Jaccard fallback."""
    cfg = config or ClusteringConfig()
    ordered = sorted(items, key=lambda it: (it.label.lower(), str(it.subject_id)))

    use_embeddings = embeddings is not None and all(it.subject_id in embeddings for it in ordered)
    algorithm = "agglomerative_cosine" if use_embeddings else "agglomerative_lexical"
    threshold = (
        cfg.embedding_similarity_threshold if use_embeddings else cfg.lexical_similarity_threshold
    )

    if not ordered:
        return ClusteringRunResult(
            algorithm=algorithm,
            algorithm_version=CLUSTERING_VERSION,
            similarity_threshold=threshold,
            clusters=[],
        )

    n = len(ordered)
    sim_matrix: list[list[float]] = [[1.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if use_embeddings and embeddings is not None:
                s = _cosine_similarity(
                    embeddings[ordered[i].subject_id], embeddings[ordered[j].subject_id]
                )
            else:
                s = _lexical_similarity(ordered[i].label, ordered[j].label)
            sim_matrix[i][j] = s
            sim_matrix[j][i] = s

    groups: list[list[int]] = [[i] for i in range(n)]
    while len(groups) > 1:
        best_pair: tuple[int, int] | None = None
        best_sim = -1.0
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                sims = [sim_matrix[i][j] for i in groups[a] for j in groups[b]]
                avg_sim = sum(sims) / len(sims)
                if avg_sim > best_sim:
                    best_sim = avg_sim
                    best_pair = (a, b)
        if best_pair is None or best_sim < threshold:
            break
        a, b = best_pair
        groups[a] = sorted(groups[a] + groups[b])
        groups.pop(b)

    clusters: list[ClusterResult] = []
    for grp in groups:
        if len(grp) == 1:
            coherence = 1.0
        else:
            pair_sims = [
                sim_matrix[grp[i]][grp[j]] for i in range(len(grp)) for j in range(i + 1, len(grp))
            ]
            coherence = sum(pair_sims) / len(pair_sims)
        members: list[ClusterMemberResult] = []
        for idx in grp:
            avg_to_others = (
                sum(sim_matrix[idx][other] for other in grp if other != idx) / (len(grp) - 1)
                if len(grp) > 1
                else 1.0
            )
            members.append(
                ClusterMemberResult(
                    subject_id=ordered[idx].subject_id,
                    subject_type=ordered[idx].subject_type,
                    label=ordered[idx].label,
                    distance_to_centroid=round(max(0.0, 1.0 - avg_to_others), 4),
                    membership_prob=round(max(0.0, min(1.0, avg_to_others)), 4),
                )
            )
        clusters.append(
            ClusterResult(
                label=ordered[grp[0]].label,
                coherence_score=round(coherence, 4),
                members=members,
            )
        )

    return ClusteringRunResult(
        algorithm=algorithm,
        algorithm_version=CLUSTERING_VERSION,
        similarity_threshold=threshold,
        clusters=clusters,
    )
