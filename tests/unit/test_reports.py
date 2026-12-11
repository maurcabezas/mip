"""Unit tests for deterministic Market Intelligence Report domain, builder, and exporters."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from mip.analytics.classification import classify_topic
from mip.analytics.scoring import OpportunityInputs, compute_opportunity_score
from mip.analytics.seasonality import analyze_seasonality
from mip.analytics.service import TopicSummary, TopicTimeSeriesResult, build_topic_timeseries
from mip.analytics.timeseries import ObservationPoint, analyze_timeseries
from mip.providers.base import CollectionRequest, NormalisedObservationRecord
from mip.providers.sample_seed import SampleSeedProvider
from mip.reports import (
    REPORT_SCHEMA_VERSION,
    MarketReport,
    RelatedTopicSummary,
    build_market_report,
    export_report_json,
    export_report_markdown,
)


@pytest.mark.asyncio
async def test_build_market_report_for_all_synthetic_v2_classifications() -> None:
    provider = SampleSeedProvider()
    raws = [r async for r in provider.collect(CollectionRequest())]
    records = [r for r in provider.normalise(raws[0]) if isinstance(r, NormalisedObservationRecord)]

    by_keyword: dict[str, list[NormalisedObservationRecord]] = defaultdict(list)
    for rec in records:
        by_keyword[rec.keyword].append(rec)

    fixed_now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    expected = {
        "halloween gothic t-shirt": "Seasonal",
        "minimalist coffee mug": "Evergreen",
        "botanical wall art": "Emerging",
        "fidget spinner vintage": "Declining",
        "solar eclipse poster": "Event-driven",
        "new ceramic vase": "Unclassified",
    }

    for kw, expected_cls in expected.items():
        recs = by_keyword[kw]
        tid = uuid.uuid4()
        topic = SimpleNamespace(
            id=tid,
            slug=kw.replace(" ", "-"),
            title=kw,
            description=None,
            status="active",
            created_at=fixed_now,
        )
        rows = [
            (
                SimpleNamespace(
                    id=i + 1,
                    observed_at=r.observed_at,
                    value=r.value,
                    metric_name=r.metric_name,
                    metric_scale=r.metric_scale,
                    granularity=r.granularity,
                ),
                provider.code,
                r.country_code,
                {"is_synthetic": True},
            )
            for i, r in enumerate(recs)
        ]
        ts_res = build_topic_timeseries(topic, rows, window_code="24m")  # type: ignore[arg-type]

        pts = [
            ObservationPoint(
                observation_id=i + 1,
                observed_at=r.observed_at,
                value=r.value,
                granularity=r.granularity,
                metric_scale=r.metric_scale,
                provider_code=provider.code,
            )
            for i, r in enumerate(recs)
        ]
        ts_metrics = analyze_timeseries(pts, window_code="24m")
        full_ts = analyze_timeseries(pts, window_code="5y")
        seas = analyze_seasonality(pts, coverage_ratio=full_ts.coverage_ratio)
        cls = classify_topic(ts_metrics, seas, provider_count=1)
        opp = compute_opportunity_score(
            ts_metrics, seas, cls, inputs=OpportunityInputs(provider_count=1, market_count=1)
        )

        report = build_market_report(
            timeseries=ts_res,
            classification=cls,
            seasonality=seas,
            opportunity=opp,
            generated_at=fixed_now,
            series_filters={"provider_code": "sample_seed", "market_code": "US"},
        )

        assert report.report_schema_version == REPORT_SCHEMA_VERSION
        assert report.classification == expected_cls
        assert report.provenance.is_synthetic is True
        assert report.provenance.is_relative_index is True
        assert report.provenance.selected_series_filters == {
            "provider_code": "sample_seed",
            "market_code": "US",
        }
        assert "competition" in report.limitations.missing_opportunity_dimensions

        if expected_cls == "Unclassified":
            assert report.opportunity_score is None
            assert len(report.limitations.insufficient_data_reasons) >= 1
        else:
            assert report.opportunity_score is not None

        # Deterministic JSON & Markdown export + JSON round-trip
        json_a = export_report_json(report)
        json_b = export_report_json(report)
        assert json_a == json_b
        assert MarketReport.model_validate_json(json_a) == report

        md_a = export_report_markdown(report)
        md_b = export_report_markdown(report)
        assert md_a == md_b
        assert f"# Market Intelligence Report: {kw}" in md_a
        assert "Synthetic Sample Data:** Yes" in md_a


def test_build_market_report_handles_missing_observations_and_related_topics() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    tid = uuid.uuid4()
    empty_ts = TopicTimeSeriesResult(
        topic=TopicSummary(
            id=tid,
            slug="empty-topic",
            title="empty topic",
            description=None,
            status="active",
            created_at=now,
        ),
        requested_window="24m",
        available_series=[],
        warnings=["No current observations are available for this topic."],
    )
    related = [
        RelatedTopicSummary(
            topic_id=uuid.uuid4(),
            title="related botanical",
            cluster_label="botanical",
            algorithm="agglomerative_lexical",
            membership_prob=0.91,
            distance_to_centroid=0.09,
        )
    ]

    report = build_market_report(
        timeseries=empty_ts,
        related_topics=related,
        generated_at=now,
    )
    assert report.classification is None
    assert report.opportunity_score is None
    assert report.provenance.provider_code is None
    assert report.limitations.point_count == 0
    assert "No observations available" in report.limitations.insufficient_data_reasons[0]
    md = export_report_markdown(report)
    assert "related botanical" in md
    assert "No time-series observations available." in md
