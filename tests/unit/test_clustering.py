"""Unit tests for deterministic semantic & lexical clustering."""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mip.analytics.clustering import ClusterItem, cluster_items
from mip.analytics.config import ClusteringConfig
from mip.analytics.embeddings import (
    BaseEmbeddingClient,
    NullEmbeddingClient,
    build_embedding_client,
)
from mip.analytics.service import run_semantic_clustering
from mip.config.settings import Settings
from mip.storage.models.analytics import Topic


def test_lexical_clustering_deterministic_and_handles_small_inputs() -> None:
    empty = cluster_items([])
    assert empty.clusters == []
    assert empty.algorithm == "agglomerative_lexical"

    items = [
        ClusterItem(subject_id=uuid.uuid4(), label="botanical wall art"),
        ClusterItem(subject_id=uuid.uuid4(), label="botanical wall posters"),
        ClusterItem(subject_id=uuid.uuid4(), label="gaming mechanical keyboard"),
    ]
    r1 = cluster_items(items, config=ClusteringConfig(lexical_similarity_threshold=0.35))
    r2 = cluster_items(
        list(reversed(items)), config=ClusteringConfig(lexical_similarity_threshold=0.35)
    )
    assert len(r1.clusters) == 2
    assert [c.label for c in r1.clusters] == [c.label for c in r2.clusters]


def test_embedding_cosine_clustering_and_null_client() -> None:
    id1, id2, id3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    items = [
        ClusterItem(subject_id=id1, label="herbarium prints"),
        ClusterItem(subject_id=id2, label="botanical posters"),
        ClusterItem(subject_id=id3, label="espresso grinder"),
    ]
    embeddings = {
        id1: [1.0, 0.0, 0.0],
        id2: [0.95, 0.31, 0.0],
        id3: [0.0, 0.0, 1.0],
    }
    res = cluster_items(
        items,
        embeddings=embeddings,
        config=ClusteringConfig(embedding_similarity_threshold=0.78),
    )
    assert res.algorithm == "agglomerative_cosine"
    assert len(res.clusters) == 2

    client = build_embedding_client(Settings(_env_file=None))
    assert isinstance(client, NullEmbeddingClient)
    assert client.embed_texts(["hello"]) == []
    assert "sentence_transformers" not in sys.modules


@pytest.mark.asyncio
async def test_run_semantic_clustering_offloads_blocking_inference() -> None:
    class _SlowClient(BaseEmbeddingClient):
        provider_name = "local"
        model_name = "slow-test"
        model_version = "v1"
        dimensions = 3

        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            time.sleep(0.08)
            return [[1.0, 0.0, 0.0] for _ in texts]

    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        for _ in range(4):
            await asyncio.sleep(0.015)
            ticks += 1

    fake_topic = Topic(id=uuid.uuid4(), slug="t1", title="Topic One", status="active")
    session = MagicMock()
    with (
        patch(
            "mip.analytics.service.ensure_topics_for_all_keywords",
            new=AsyncMock(return_value=[fake_topic]),
        ),
        patch("mip.analytics.service.get_cached_embeddings", new=AsyncMock(return_value={})),
        patch("mip.analytics.service.upsert_embeddings", new=AsyncMock()),
        patch("mip.analytics.service.replace_semantic_clusters", new=AsyncMock(return_value=[])),
    ):
        res, _ = await asyncio.gather(
            run_semantic_clustering(
                session, settings=Settings(_env_file=None), embedding_client=_SlowClient()
            ),
            ticker(),
        )
    assert res["topics_clustered"] == 1
    assert ticks >= 2
