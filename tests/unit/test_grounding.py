"""Unit tests for Phase 5.2 Evidence Packager & Deterministic Grounding Verifier."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from mip.analytics.classification import TrendClassificationResult
from mip.analytics.scoring import OpportunityScoreResult
from mip.analytics.service import TopicTimeSeriesResult, build_topic_timeseries
from mip.genai.grounding import (
    IntelligenceClaim,
    build_evidence_package,
    verify_claims_grounding,
)
from mip.reports.builder import build_market_report


def _sample_report(*, title: str = "botanical wall art\x00\x07") -> tuple[uuid.UUID, object]:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    tid = uuid.uuid4()
    topic = SimpleNamespace(
        id=tid,
        slug="botanical-wall-art",
        title=title,
        description=None,
        status="active",
        created_at=now,
    )
    rows = [
        (
            SimpleNamespace(
                id=i + 1,
                observed_at=datetime(2026, m, 1, tzinfo=UTC),
                value=float(40 + i * 10),
                metric_name="interest_index",
                metric_scale="relative_index",
                granularity="monthly",
            ),
            "sample_seed",
            "US",
            {"is_synthetic": True},
        )
        for i, m in enumerate([1, 2, 3])
    ]
    ts_res: TopicTimeSeriesResult = build_topic_timeseries(topic, rows, window_code="24m")  # type: ignore[arg-type]
    cls = TrendClassificationResult(
        classification="Rising", confidence="MEDIUM", reasons=["Growth >= 5%"]
    )
    opp = OpportunityScoreResult(
        total_score=68.5,
        confidence="MEDIUM",
        score_band="promising",
        formula_version="v1.0",
        config_version="v1.0",
        missing_dimensions=["competition"],
    )
    report = build_market_report(
        timeseries=ts_res, classification=cls, opportunity=opp, generated_at=now
    )
    return tid, report


def test_evidence_package_sanitizes_truncates_and_delimits() -> None:
    _, report = _sample_report()
    rid = uuid.uuid4()
    pkg = build_evidence_package(report, source_report_id=rid, max_items=5, max_text_len=40)  # type: ignore[arg-type]
    assert pkg.source_report_id == rid
    assert "\x00" not in pkg.topic_title
    assert pkg.truncated is True
    assert pkg.omitted_count > 0
    assert pkg.delimited_prompt_block.startswith("<UNTRUSTED_REPORT_EVIDENCE>")
    assert pkg.delimited_prompt_block.endswith("</UNTRUSTED_REPORT_EVIDENCE>")


def test_grounding_verifier_accepts_valid_and_rejects_ungrounded_claims() -> None:
    _, report = _sample_report(title="botanical wall art")
    pkg = build_evidence_package(report)  # type: ignore[arg-type]

    valid = IntelligenceClaim(
        claim_text="Opportunity score is 68.5.",
        claim_type="opportunity",
        evidence_ids=["sec:opportunity:metric:total_score"],
        section_key="opportunity",
        topic_title="botanical wall art",
        metric_name="total_score",
        claimed_value=68.5,
        date_context="2026-02-01T00:00:00Z",
    )
    res_ok = verify_claims_grounding([valid], pkg)
    assert res_ok.passed is True
    assert res_ok.overall_status == "verified"

    bad_claims = [
        IntelligenceClaim(
            claim_text="Missing citations.",
            claim_type="trend",
            evidence_ids=[],
            section_key="overview",
        ),
        IntelligenceClaim(
            claim_text="Unknown ID.",
            claim_type="trend",
            evidence_ids=["obs:9999"],
            section_key="overview",
        ),
        IntelligenceClaim(
            claim_text="Wrong number for cited metric.",
            claim_type="opportunity",
            evidence_ids=["sec:opportunity:metric:total_score"],
            section_key="opportunity",
            claimed_value=99.9,
        ),
        IntelligenceClaim(
            claim_text="High monthly searches and search volume.",
            claim_type="trend",
            evidence_ids=["obs:1"],
            section_key="demand_trend",
        ),
        IntelligenceClaim(
            claim_text="This niche has low competition.",
            claim_type="opportunity",
            evidence_ids=["sec:opportunity:metric:total_score"],
            section_key="opportunity",
        ),
    ]
    res_bad = verify_claims_grounding(bad_claims, pkg)
    assert res_bad.passed is False
    assert res_bad.overall_status == "rejected"
    assert res_bad.results[0].status == "needs_review"
    assert all(r.status == "rejected" for r in res_bad.results[1:])


def test_grounding_verifier_rejects_wrong_metric_topic_and_flags_bad_date() -> None:
    _, report = _sample_report(title="botanical wall art")
    pkg = build_evidence_package(report)  # type: ignore[arg-type]

    wrong_metric = IntelligenceClaim(
        claim_text="Score is 68.5.",
        claim_type="opportunity",
        evidence_ids=["sec:opportunity:metric:total_score"],
        section_key="opportunity",
        metric_name="growth_rate_pct",
        claimed_value=68.5,
    )
    wrong_topic = IntelligenceClaim(
        claim_text="Score is 68.5.",
        claim_type="opportunity",
        evidence_ids=["sec:opportunity:metric:total_score"],
        section_key="opportunity",
        topic_title="unrelated topic",
        claimed_value=68.5,
    )
    bad_date = IntelligenceClaim(
        claim_text="Score is 68.5.",
        claim_type="opportunity",
        evidence_ids=["sec:opportunity:metric:total_score"],
        section_key="opportunity",
        claimed_value=68.5,
        date_context="2020-01-01T00:00:00Z",
    )

    res_metric = verify_claims_grounding([wrong_metric], pkg)
    assert res_metric.overall_status == "rejected"
    res_topic = verify_claims_grounding([wrong_topic], pkg)
    assert res_topic.overall_status == "rejected"
    res_date = verify_claims_grounding([bad_date], pkg)
    assert res_date.overall_status == "needs_review"
