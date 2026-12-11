"""Service orchestrating deterministic MarketReport generation and persistence."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from mip.analytics.classification import TrendClassificationResult
from mip.analytics.config import ANALYTICS_VERSION, SCORING_FORMULA_VERSION
from mip.analytics.scoring import OpportunityScoreResult
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.service import get_topic_timeseries
from mip.config.settings import Settings
from mip.reports.builder import build_market_report
from mip.reports.models import MarketReport, RelatedTopicSummary
from mip.storage.analytics_repo import (
    get_topic_by_id,
    list_current_clusters,
    list_opportunity_scores,
    list_topics,
    list_trend_classifications,
)
from mip.storage.models.reports import MarketReportRecord
from mip.storage.reports_repo import create_market_report


class TopicNotFoundError(LookupError):
    """Raised when the requested topic_id does not exist."""


class SeriesSelectionError(ValueError):
    """Raised when explicit series filters match no compatible series."""


async def generate_and_persist_report(
    session: AsyncSession,
    *,
    settings: Settings,
    topic_id: uuid.UUID,
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "24m",
    market_code: str | None = None,
    provider_code: str | None = None,
    metric_name: str | None = None,
    metric_scale: str | None = None,
    granularity: str | None = None,
) -> tuple[MarketReportRecord, MarketReport]:
    """Generate a deterministic MarketReport and persist an immutable snapshot."""
    topic = await get_topic_by_id(session, topic_id)
    if topic is None:
        raise TopicNotFoundError("Topic not found.")

    ts_res = await get_topic_timeseries(
        session,
        topic=topic,
        window_code=window_code,
        market_code=market_code,
        provider_code=provider_code,
        metric_name=metric_name,
        metric_scale=metric_scale,
        granularity=granularity,
    )

    series_filters = {
        k: v
        for k, v in {
            "market_code": market_code,
            "provider_code": provider_code,
            "metric_name": metric_name,
            "metric_scale": metric_scale,
            "granularity": granularity,
        }.items()
        if v is not None
    }
    if series_filters and ts_res.available_series and ts_res.selected_series is None:
        raise SeriesSelectionError(
            "No compatible observation series matched the requested series filters."
        )

    trends = await list_trend_classifications(session, topic_id=topic_id, window_code=window_code)
    cls_res: TrendClassificationResult | None = None
    seas_res: SeasonalityResult | None = None
    if trends:
        t = trends[0]
        reasons = t.metrics_json.get("reasons", [])
        cls_res = TrendClassificationResult(
            classification=cast(
                Literal[
                    "Seasonal",
                    "Event-driven",
                    "Emerging",
                    "Rising",
                    "Declining",
                    "Evergreen",
                    "Volatile",
                    "Stable",
                    "Unclassified",
                ],
                t.classification,
            ),
            confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], t.confidence),
            reasons=list(reasons) if isinstance(reasons, list) else [],
            insufficient_data_reason=t.metrics_json.get("insufficient_data_reason"),
        )
        seas_raw = t.metrics_json.get("seasonality")
        if isinstance(seas_raw, dict):
            seas_res = SeasonalityResult.model_validate(seas_raw)

    opps = await list_opportunity_scores(session, topic_id=topic_id, window_code=window_code)
    opp_res: OpportunityScoreResult | None = None
    if opps:
        o = opps[0]
        dims = o.dimensions_json
        opp_res = OpportunityScoreResult(
            total_score=o.total_score,
            confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], o.confidence),
            score_band=dims.get("score_band", "INSUFFICIENT"),
            formula_version=o.formula_version,
            config_version=o.config_version,
            raw_inputs=dict(dims.get("raw_inputs", {})),
            normalized_subscores=dict(dims.get("normalized_subscores", {})),
            effective_weights=dict(dims.get("effective_weights", {})),
            contributions=dict(dims.get("contributions", {})),
            missing_dimensions=list(o.missing_dimensions),
            evidence_ids=list(dims.get("evidence_ids", [])),
            insufficient_data_reason=dims.get("insufficient_data_reason"),
        )

    related: list[RelatedTopicSummary] = []
    clusters = await list_current_clusters(session)
    if clusters:
        all_topics = await list_topics(session, limit=500, offset=0)
        topic_titles = {tp.id: tp.title for tp in all_topics}
        for cl, members in clusters:
            if not any(m.subject_type == "topic" and m.subject_id == topic_id for m in members):
                continue
            for m in members:
                if m.subject_type == "topic" and m.subject_id != topic_id:
                    title = topic_titles.get(m.subject_id)
                    if title is not None:
                        related.append(
                            RelatedTopicSummary(
                                topic_id=m.subject_id,
                                title=title,
                                cluster_label=cl.label,
                                algorithm=cl.algorithm,
                                membership_prob=m.membership_prob,
                                distance_to_centroid=m.distance_to_centroid,
                            )
                        )

    report = build_market_report(
        timeseries=ts_res,
        classification=cls_res,
        seasonality=seas_res,
        opportunity=opp_res,
        related_topics=related,
        analytics_version=ANALYTICS_VERSION,
        scoring_formula_version=SCORING_FORMULA_VERSION,
        config_version=settings.MIP_ANALYTICS_CONFIG_VERSION,
        series_filters=series_filters,
    )

    resolved_market = ts_res.selected_series.market_code if ts_res.selected_series else market_code
    record = await create_market_report(
        session,
        topic_id=topic_id,
        market_code=resolved_market,
        window_code=window_code,
        report_schema_version=report.report_schema_version,
        analytics_version=report.analytics_version,
        scoring_formula_version=report.scoring_formula_version,
        config_version=report.config_version,
        series_filters_json=series_filters,
        is_synthetic=report.provenance.is_synthetic,
        report_json=report.model_dump(mode="json"),
    )
    return record, report
