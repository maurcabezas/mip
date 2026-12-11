"""Pure Plotly chart builders for the MIP Streamlit dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import plotly.graph_objects as go  # type: ignore[import-untyped]

from mip.api.schemas.analytics import TopicTimeSeriesResponse


def build_timeseries_figure(ts: TopicTimeSeriesResponse) -> go.Figure:
    """Build an interactive Plotly time-series figure from TopicTimeSeriesResponse.

    Plots actual observations only (no interpolation or zero-filling) and highlights
    outliers with a separate marker trace without distorting the observed line.
    """
    fig = go.Figure()
    if not ts.points or ts.selected_series is None:
        fig.update_layout(
            title=f"{ts.topic.title} — No observations available",
            xaxis_title="Observed At (UTC)",
            yaxis_title="Value",
            template="plotly_white",
            height=420,
        )
        return fig

    dates = [pt.observed_at for pt in ts.points]
    values = [pt.value for pt in ts.points]

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=values,
            mode="lines+markers",
            name="Observed",
            line={"color": "#1f77b4", "width": 2.5},
            marker={"size": 6},
        )
    )

    ma_cfg = ts.moving_average_config
    sma_short_label = f"SMA ({ma_cfg.sma_short_window})" if ma_cfg else "SMA Short"
    sma_long_label = f"SMA ({ma_cfg.sma_long_window})" if ma_cfg else "SMA Long"
    ema_label = f"EMA ({ma_cfg.ema_span})" if ma_cfg else "EMA"

    sma_short_vals = [pt.sma_short for pt in ts.points]
    if any(v is not None for v in sma_short_vals):
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sma_short_vals,
                mode="lines",
                name=sma_short_label,
                line={"color": "#ff7f0e", "width": 1.8, "dash": "dash"},
            )
        )

    sma_long_vals = [pt.sma_long for pt in ts.points]
    if any(v is not None for v in sma_long_vals):
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sma_long_vals,
                mode="lines",
                name=sma_long_label,
                line={"color": "#2ca02c", "width": 1.8, "dash": "dot"},
            )
        )

    ema_vals = [pt.ema for pt in ts.points]
    if any(v is not None for v in ema_vals):
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=ema_vals,
                mode="lines",
                name=ema_label,
                line={"color": "#9467bd", "width": 1.5},
            )
        )

    outlier_pts = [pt for pt in ts.points if pt.is_outlier]
    if outlier_pts:
        fig.add_trace(
            go.Scatter(
                x=[pt.observed_at for pt in outlier_pts],
                y=[pt.value for pt in outlier_pts],
                mode="markers",
                name="Outlier",
                marker={
                    "color": "#d62728",
                    "size": 11,
                    "symbol": "diamond-open",
                    "line": {"width": 2.5, "color": "#d62728"},
                },
            )
        )

    sel = ts.selected_series
    scale_suffix = "0–100 relative index" if sel.is_relative_index else sel.metric_scale
    yaxis_title = f"{sel.metric_name} ({scale_suffix})"
    synthetic_tag = " [SYNTHETIC]" if sel.is_synthetic else ""
    fig.update_layout(
        title=(
            f"{ts.topic.title}{synthetic_tag} — "
            f"{sel.provider_code} / {sel.market_code} ({sel.granularity})"
        ),
        xaxis_title="Observed At (UTC)",
        yaxis_title=yaxis_title,
        hovermode="x unified",
        template="plotly_white",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        height=440,
        margin={"l": 50, "r": 25, "t": 65, "b": 45},
    )
    return fig


@dataclass(frozen=True)
class SeriesCompatibilityResult:
    """Structured result of checking whether two topic series can be compared."""

    compatible: bool
    reason: str | None = None
    overlap_start: datetime | None = None
    overlap_end: datetime | None = None


def validate_series_compatibility(
    primary: TopicTimeSeriesResponse,
    candidate: TopicTimeSeriesResponse,
) -> SeriesCompatibilityResult:
    """Validate that candidate matches primary's scale/provider/market/granularity & overlaps."""
    p_sel = primary.selected_series
    c_sel = candidate.selected_series
    if p_sel is None or not primary.points:
        return SeriesCompatibilityResult(
            compatible=False, reason="Primary topic has no selected observations."
        )
    if c_sel is None or not candidate.points:
        return SeriesCompatibilityResult(
            compatible=False,
            reason=(
                f"'{candidate.topic.title}' has no observations for "
                f"{p_sel.provider_code}/{p_sel.market_code}/{p_sel.metric_name}."
            ),
        )
    if (
        p_sel.provider_code != c_sel.provider_code
        or p_sel.market_code != c_sel.market_code
        or p_sel.metric_name != c_sel.metric_name
        or p_sel.metric_scale != c_sel.metric_scale
        or p_sel.granularity != c_sel.granularity
    ):
        return SeriesCompatibilityResult(
            compatible=False,
            reason=(
                f"Incompatible series for '{candidate.topic.title}': "
                f"{c_sel.provider_code}/{c_sel.market_code}/{c_sel.metric_name} "
                f"({c_sel.metric_scale}, {c_sel.granularity}) != "
                f"{p_sel.provider_code}/{p_sel.market_code}/{p_sel.metric_name} "
                f"({p_sel.metric_scale}, {p_sel.granularity})."
            ),
        )
    p_dates = [pt.observed_at for pt in primary.points]
    c_dates = [pt.observed_at for pt in candidate.points]
    overlap_start = max(min(p_dates), min(c_dates))
    overlap_end = min(max(p_dates), max(c_dates))
    if overlap_start > overlap_end:
        return SeriesCompatibilityResult(
            compatible=False,
            reason=f"'{candidate.topic.title}' has no overlapping date range with primary topic.",
        )
    return SeriesCompatibilityResult(
        compatible=True,
        overlap_start=overlap_start,
        overlap_end=overlap_end,
    )


def build_comparison_figure(
    primary: TopicTimeSeriesResponse,
    compatible_candidates: list[TopicTimeSeriesResponse],
) -> go.Figure:
    """Build a multi-topic Plotly comparison chart without rescaling or zero-filling."""
    fig = go.Figure()
    p_sel = primary.selected_series
    if p_sel is None or not primary.points:
        fig.update_layout(title="No compatible series to compare", template="plotly_white")
        return fig

    for idx, series in enumerate([primary, *compatible_candidates]):
        fig.add_trace(
            go.Scatter(
                x=[pt.observed_at for pt in series.points],
                y=[pt.value for pt in series.points],
                mode="lines+markers",
                name=series.topic.title,
                line={"width": 2.5 if idx == 0 else 2.0},
                marker={"size": 6},
            )
        )

    scale_suffix = "0–100 relative index" if p_sel.is_relative_index else p_sel.metric_scale
    fig.update_layout(
        title=(
            f"Compatible Topic Comparison — "
            f"{p_sel.provider_code} / {p_sel.market_code} ({p_sel.granularity})"
        ),
        xaxis_title="Observed At (UTC)",
        yaxis_title=f"{p_sel.metric_name} ({scale_suffix})",
        hovermode="x unified",
        template="plotly_white",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        height=400,
        margin={"l": 50, "r": 25, "t": 65, "b": 45},
    )
    return fig
