"""Deterministic builder assembling MarketReport from MIP domain outputs."""

from __future__ import annotations

from datetime import UTC, datetime

from mip.analytics.classification import TrendClassificationResult
from mip.analytics.config import ANALYTICS_VERSION, SCORING_FORMULA_VERSION
from mip.analytics.scoring import OpportunityScoreResult
from mip.analytics.seasonality import SeasonalityResult
from mip.analytics.service import TopicTimeSeriesResult
from mip.reports.models import (
    MarketReport,
    RelatedTopicSummary,
    ReportInsight,
    ReportLimitations,
    ReportProvenance,
    ReportSection,
)


def build_market_report(
    *,
    timeseries: TopicTimeSeriesResult,
    classification: TrendClassificationResult | None = None,
    seasonality: SeasonalityResult | None = None,
    opportunity: OpportunityScoreResult | None = None,
    related_topics: list[RelatedTopicSummary] | None = None,
    generated_at: datetime | None = None,
    analytics_version: str = ANALYTICS_VERSION,
    scoring_formula_version: str = SCORING_FORMULA_VERSION,
    config_version: str = "v1.0",
    series_filters: dict[str, str] | None = None,
) -> MarketReport:
    """Build a deterministic MarketReport without LLM calls or fabricated conclusions."""
    ts_sel = timeseries.selected_series
    ts_metrics = timeseries.metrics
    ts_points = timeseries.points
    rel_topics = related_topics or []
    gen_ts = generated_at or datetime.now(UTC)

    provenance = ReportProvenance(
        provider_code=ts_sel.provider_code if ts_sel else None,
        market_code=ts_sel.market_code if ts_sel else None,
        metric_name=ts_sel.metric_name if ts_sel else None,
        metric_scale=ts_sel.metric_scale if ts_sel else None,
        granularity=ts_sel.granularity if ts_sel else None,
        is_synthetic=ts_sel.is_synthetic if ts_sel else False,
        is_relative_index=ts_sel.is_relative_index if ts_sel else False,
        history_start=ts_sel.history_start if ts_sel else None,
        history_end=ts_sel.history_end if ts_sel else None,
        available_series_count=len(timeseries.available_series),
        selected_series_filters=dict(series_filters or {}),
        evidence_observation_ids=(list(ts_metrics.evidence_observation_ids) if ts_metrics else []),
    )

    insufficient_reasons: list[str] = []
    if ts_sel is None or not ts_points:
        insufficient_reasons.append("No observations available for the selected series.")
    if classification is not None and classification.insufficient_data_reason:
        insufficient_reasons.append(classification.insufficient_data_reason)
    if opportunity is not None and opportunity.insufficient_data_reason:
        insufficient_reasons.append(opportunity.insufficient_data_reason)

    limitations = ReportLimitations(
        requested_window=timeseries.requested_window,
        point_count=ts_metrics.point_count if ts_metrics else 0,
        expected_points=ts_metrics.expected_points if ts_metrics else 0,
        missing_points=ts_metrics.missing_points if ts_metrics else 0,
        coverage_ratio=ts_metrics.coverage_ratio if ts_metrics else 0.0,
        missing_opportunity_dimensions=(
            list(opportunity.missing_dimensions) if opportunity else []
        ),
        insufficient_data_reasons=insufficient_reasons,
        warnings=list(timeseries.warnings),
    )

    sections: list[ReportSection] = []

    # 1. Overview & Classification
    if classification is not None:
        cls_insights = [
            ReportInsight(
                category="trend",
                title=f"Classification: {classification.classification}",
                summary=reason,
                evidence_kind="interpreted",
            )
            for reason in classification.reasons
        ]
        cls_summary = (
            f"Topic '{timeseries.topic.title}' is classified as "
            f"{classification.classification} ({classification.confidence} confidence)."
        )
    else:
        cls_insights = [
            ReportInsight(
                category="limitation",
                title="Classification unavailable",
                summary="Trend classification has not been computed for this scope.",
                evidence_kind="insufficient",
            )
        ]
        cls_summary = "Trend classification is not yet available."

    sections.append(
        ReportSection(
            key="overview",
            title="Topic Overview & Classification",
            summary=cls_summary,
            metrics={
                "classification": classification.classification if classification else None,
                "confidence": classification.confidence if classification else None,
                "is_synthetic": provenance.is_synthetic,
            },
            insights=cls_insights,
        )
    )

    # 2. Demand & Trend Indicators
    if ts_metrics is not None and ts_points:
        outlier_count = sum(1 for p in ts_points if p.is_outlier)
        trend_insights = [
            ReportInsight(
                category="trend",
                title=f"Trend direction: {ts_metrics.trend_direction}",
                summary=(
                    f"Growth rate: {ts_metrics.growth_rate_pct}% "
                    f"(strength: {ts_metrics.trend_strength})."
                ),
                evidence_kind="calculated",
            )
        ]
        if outlier_count > 0:
            trend_insights.append(
                ReportInsight(
                    category="outlier",
                    title=f"{outlier_count} outlier observation(s) detected",
                    summary=f"Max MAD z-score: {ts_metrics.max_mad_zscore}.",
                    evidence_kind="calculated",
                )
            )
        trend_summary = (
            f"Observed {ts_metrics.point_count} points "
            f"({ts_metrics.coverage_ratio:.0%} coverage); "
            f"mean={ts_metrics.mean}, median={ts_metrics.median}."
        )
        trend_metrics = {
            "point_count": ts_metrics.point_count,
            "mean": ts_metrics.mean,
            "median": ts_metrics.median,
            "growth_rate_pct": ts_metrics.growth_rate_pct,
            "sma_short": ts_metrics.sma_short,
            "sma_long": ts_metrics.sma_long,
            "ema": ts_metrics.ema,
            "outlier_count": outlier_count,
        }
    else:
        trend_insights = [
            ReportInsight(
                category="limitation",
                title="No time-series observations",
                summary="Cannot compute demand or moving-average indicators without observations.",
                evidence_kind="insufficient",
            )
        ]
        trend_summary = "No time-series observations available."
        trend_metrics = {}

    sections.append(
        ReportSection(
            key="demand_trend",
            title="Demand & Trend Indicators",
            summary=trend_summary,
            metrics=trend_metrics,
            insights=trend_insights,
        )
    )

    # 3. Seasonality & Timing
    if seasonality is not None:
        seas_insights = [
            ReportInsight(
                category="seasonality",
                title="Seasonal pattern" if seasonality.is_seasonal else "Non-seasonal pattern",
                summary=(
                    f"Seasonal strength F_S={seasonality.seasonal_strength}; "
                    f"peak months={seasonality.peak_months}; "
                    f"lead-in months={seasonality.lead_in_months}."
                ),
                evidence_kind="calculated",
            )
        ]
        seas_summary = (
            f"Recurring seasonality detected (peaks: {seasonality.peak_months})."
            if seasonality.is_seasonal
            else "No recurring multi-cycle seasonality detected."
        )
        seas_metrics = {
            "is_seasonal": seasonality.is_seasonal,
            "seasonal_strength": seasonality.seasonal_strength,
            "peak_months": seasonality.peak_months,
            "lead_in_months": seasonality.lead_in_months,
        }
    else:
        seas_insights = [
            ReportInsight(
                category="limitation",
                title="Seasonality unavailable",
                summary="Seasonality analysis has not been computed for this scope.",
                evidence_kind="insufficient",
            )
        ]
        seas_summary = "Seasonality analysis is not yet available."
        seas_metrics = {}

    sections.append(
        ReportSection(
            key="seasonality",
            title="Seasonality & Timing",
            summary=seas_summary,
            metrics=seas_metrics,
            insights=seas_insights,
        )
    )

    # 4. Opportunity Score
    if opportunity is not None:
        opp_insights = [
            ReportInsight(
                category="opportunity",
                title=f"Opportunity score: {opportunity.total_score}",
                summary=(
                    f"Band={opportunity.score_band}, confidence={opportunity.confidence}. "
                    f"Missing dimensions: {opportunity.missing_dimensions or 'none'}."
                ),
                evidence_kind="calculated"
                if opportunity.total_score is not None
                else "insufficient",
            )
        ]
        opp_summary = (
            f"Score: {opportunity.total_score}/100 ({opportunity.score_band})."
            if opportunity.total_score is not None
            else f"Score withheld ({opportunity.insufficient_data_reason or 'insufficient data'})."
        )
        opp_metrics = {
            "total_score": opportunity.total_score,
            "score_band": opportunity.score_band,
            "confidence": opportunity.confidence,
            "normalized_subscores": opportunity.normalized_subscores,
            "effective_weights": opportunity.effective_weights,
            "missing_dimensions": opportunity.missing_dimensions,
        }
    else:
        opp_insights = [
            ReportInsight(
                category="limitation",
                title="Opportunity score unavailable",
                summary="Opportunity scoring has not been computed for this scope.",
                evidence_kind="insufficient",
            )
        ]
        opp_summary = "Opportunity score is not yet available."
        opp_metrics = {}

    sections.append(
        ReportSection(
            key="opportunity",
            title="Opportunity Score Breakdown",
            summary=opp_summary,
            metrics=opp_metrics,
            insights=opp_insights,
        )
    )

    # 5. Related Topics & Clusters
    if rel_topics:
        rel_insights = [
            ReportInsight(
                category="cluster",
                title=f"Related topic: {rt.title}",
                summary=(
                    f"Cluster '{rt.cluster_label}' ({rt.algorithm}), "
                    f"membership_prob={rt.membership_prob:.2f}."
                ),
                evidence_kind="calculated",
            )
            for rt in rel_topics
        ]
        rel_summary = f"Found {len(rel_topics)} related topic(s) in current clusters."
    else:
        rel_insights = []
        rel_summary = "No related topics found in current clusters."

    sections.append(
        ReportSection(
            key="related_topics",
            title="Related Topics & Clusters",
            summary=rel_summary,
            metrics={"related_count": len(rel_topics)},
            insights=rel_insights,
        )
    )

    return MarketReport(
        topic_id=timeseries.topic.id,
        topic_slug=timeseries.topic.slug,
        topic_title=timeseries.topic.title,
        requested_window=timeseries.requested_window,
        generated_at=gen_ts,
        analytics_version=analytics_version,
        scoring_formula_version=scoring_formula_version,
        config_version=config_version,
        classification=classification.classification if classification else None,
        classification_confidence=classification.confidence if classification else None,
        opportunity_score=opportunity.total_score if opportunity else None,
        opportunity_confidence=opportunity.confidence if opportunity else None,
        opportunity_band=opportunity.score_band if opportunity else None,
        provenance=provenance,
        limitations=limitations,
        sections=sections,
    )
