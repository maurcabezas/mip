"""Unit tests for Phase 3 analytics and clustering orchestration service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from mip.analytics.embeddings import BaseEmbeddingClient
from mip.analytics.service import run_semantic_clustering, run_topic_analytics
from mip.config.settings import Settings


class _StubEmbeddingClient(BaseEmbeddingClient):
    provider_name = "local"
    model_name = "stub-384"
    model_version = "v1"
    dimensions = 4

    def __init__(self, vectors: list[list[float]]) -> None:
        self._vectors = vectors

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._vectors


@pytest.mark.asyncio
async def test_run_topic_analytics_selects_dominant_series_and_upserts() -> None:
    session = AsyncMock()
    settings = Settings(_env_file=None)
    tid = uuid.uuid4()
    mid = uuid.uuid4()
    base_dt = datetime(2025, 1, 1, tzinfo=UTC)

    # 12 monthly relative_index points + 1 minority weekly absolute_count point
    rows = [
        (
            SimpleNamespace(
                id=i + 1,
                observed_at=base_dt + timedelta(days=30 * i),
                value=50.0 + i,
                granularity="monthly",
                metric_scale="relative_index",
            ),
            "sample_seed",
        )
        for i in range(12)
    ]
    rows.append(
        (
            SimpleNamespace(
                id=999,
                observed_at=base_dt,
                value=1000.0,
                granularity="weekly",
                metric_scale="absolute_count",
            ),
            "wikimedia_pageviews",
        )
    )

    empty_tid = uuid.uuid4()
    with (
        patch("mip.analytics.service.ensure_topics_for_all_keywords", new=AsyncMock()),
        patch(
            "mip.analytics.service.list_topic_market_scopes",
            new=AsyncMock(return_value=[(empty_tid, mid), (tid, mid)]),
        ),
        patch(
            "mip.analytics.service.get_topic_observation_rows",
            new=AsyncMock(side_effect=[[], rows]),
        ),
        patch("mip.analytics.service.get_topic_market_count", new=AsyncMock(return_value=1)),
        patch(
            "mip.analytics.service.upsert_trend_classification", new=AsyncMock()
        ) as mock_upsert_trend,
        patch(
            "mip.analytics.service.upsert_opportunity_score", new=AsyncMock()
        ) as mock_upsert_score,
    ):
        res = await run_topic_analytics(session, settings=settings, window_code="12m")

    assert res == {"scopes_processed": 1}
    mock_upsert_trend.assert_awaited_once()
    mock_upsert_score.assert_awaited_once()
    assert mock_upsert_score.call_args.kwargs["total_score"] is not None


@pytest.mark.asyncio
async def test_run_semantic_clustering_handles_cache_and_validates_outputs() -> None:
    session = AsyncMock()
    settings = Settings(_env_file=None)
    t1 = SimpleNamespace(id=uuid.uuid4(), title="botanical wall art")
    t2 = SimpleNamespace(id=uuid.uuid4(), title="botanical art print")

    with (
        patch(
            "mip.analytics.service.ensure_topics_for_all_keywords",
            new=AsyncMock(return_value=[t1, t2]),
        ),
        patch(
            "mip.analytics.service.get_cached_embeddings",
            new=AsyncMock(return_value={t1.id: [1.0, 0.0, 0.0, 0.0]}),
        ),
        patch("mip.analytics.service.upsert_embeddings", new=AsyncMock()) as mock_upsert_emb,
        patch(
            "mip.analytics.service.replace_semantic_clusters",
            new=AsyncMock(return_value=[SimpleNamespace(id=uuid.uuid4())]),
        ),
    ):
        ok = await run_semantic_clustering(
            session,
            settings=settings,
            embedding_client=_StubEmbeddingClient([[0.99, 0.1, 0.0, 0.0]]),
        )
    assert ok == {"topics_clustered": 2, "clusters_created": 1, "algorithm": "agglomerative_cosine"}
    mock_upsert_emb.assert_awaited_once()

    # Count mismatch rejected
    with (
        patch(
            "mip.analytics.service.ensure_topics_for_all_keywords", new=AsyncMock(return_value=[t1])
        ),
        patch("mip.analytics.service.get_cached_embeddings", new=AsyncMock(return_value={})),
        pytest.raises(ValueError, match="count mismatch"),
    ):
        await run_semantic_clustering(
            session, settings=settings, embedding_client=_StubEmbeddingClient([])
        )

    # Dimension mismatch rejected
    with (
        patch(
            "mip.analytics.service.ensure_topics_for_all_keywords", new=AsyncMock(return_value=[t1])
        ),
        patch("mip.analytics.service.get_cached_embeddings", new=AsyncMock(return_value={})),
        pytest.raises(ValueError, match="dimension mismatch"),
    ):
        await run_semantic_clustering(
            session, settings=settings, embedding_client=_StubEmbeddingClient([[1.0, 2.0]])
        )
