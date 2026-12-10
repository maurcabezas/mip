"""Contract tests for WikimediaPageviewsProvider using recorded HTTP fixtures."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from mip.providers.base import CollectionRequest
from mip.providers.wikimedia import WikimediaPageviewsProvider


@pytest.mark.asyncio
async def test_wikimedia_collect_retries_429_and_normalises_cc0() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "MIP/0.1" in request.headers["User-Agent"]
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "project": "en.wikipedia",
                        "article": "Botanical_illustration",
                        "granularity": "daily",
                        "timestamp": "2026120100",
                        "views": 1420,
                    }
                ]
            },
        )

    provider = WikimediaPageviewsProvider(transport=httpx.MockTransport(handler))
    req = CollectionRequest(
        keywords=["Botanical illustration"],
        start_date=datetime(2026, 12, 1, tzinfo=UTC),
        end_date=datetime(2026, 12, 2, tzinfo=UTC),
    )
    raw_items = [r async for r in provider.collect(req)]
    assert len(raw_items) == 1
    assert raw_items[0].source_metadata["license"] == "CC0-1.0"
    assert raw_items[0].source_metadata["article"] == "Botanical illustration"

    norm_items = provider.normalise(raw_items[0])
    assert len(norm_items) == 1
    obs = norm_items[0]
    assert obs.metric_scale == "absolute_count"  # type: ignore[union-attr]
    assert obs.value == 1420.0  # type: ignore[union-attr]
