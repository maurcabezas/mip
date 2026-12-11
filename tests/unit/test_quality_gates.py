"""Unit tests for SampleSeedProvider and numerical/content quality gates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from mip.normalisation.quality import validate_content_evidence, validate_numerical_observation
from mip.providers.base import (
    CollectionRequest,
    NormalisedContentEvidenceRecord,
    NormalisedObservationRecord,
)
from mip.providers.sample_seed import SampleSeedProvider


@pytest.mark.asyncio
async def test_sample_seed_provider_collects_and_normalises() -> None:
    provider = SampleSeedProvider()
    assert provider.validate_config({}).valid is True
    raws = [r async for r in provider.collect(CollectionRequest())]
    assert len(raws) == 1
    assert raws[0].source_metadata["dataset_version"] == "synthetic_sample_v2"
    assert raws[0].source_metadata["is_synthetic"] is True
    norm = provider.normalise(raws[0])
    assert len(norm) == 153
    assert all(isinstance(n, NormalisedObservationRecord) for n in norm)


def test_quality_gates_quarantine_nan_negative_and_future_timestamps() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    nan_obs = NormalisedObservationRecord(
        keyword="test",
        metric_name="views",
        metric_scale="absolute_count",
        value=float("nan"),
        granularity="daily",
        observed_at=now,
        collected_at=now,
    )
    assert validate_numerical_observation(nan_obs, now=now).passed is False

    neg_obs = nan_obs.model_copy(update={"value": -5.0})
    assert validate_numerical_observation(neg_obs, now=now).passed is False

    future_obs = nan_obs.model_copy(update={"value": 10.0, "observed_at": now + timedelta(hours=3)})
    assert validate_numerical_observation(future_obs, now=now).passed is False

    bad_content = NormalisedContentEvidenceRecord(
        feed_url="https://example.com/rss",
        external_entry_id="1",
        entry_hash="abc",
        title="Valid Title",
        canonical_url="javascript:alert(1)",
        collected_at=now,
    )
    assert validate_content_evidence(bad_content).passed is False
