"""Phase 4.1 Streamlit application: readiness, providers, seeding, and job monitoring."""

from __future__ import annotations

import re
import uuid
from typing import Literal, cast

import httpx
import streamlit as st

from mip.api.schemas.analytics import (
    AnalyticsJobRequest,
    SeriesDescriptorResponse,
    TopicDetailResponse,
    TopicResponse,
    TopicTimeSeriesResponse,
    TrendClassificationResponse,
)
from mip.api.schemas.competitors import (
    CreateLandscapeSnapshotRequest,
    LandscapeSnapshotResponse,
)
from mip.api.schemas.intelligence import AIIntelligenceResponse, GenerateIntelligenceRequest
from mip.api.schemas.niches import (
    DiscoverNichesRequest,
    NicheCandidateResponse,
    NicheComparisonResponse,
)
from mip.api.schemas.reports import GenerateReportRequest, MarketReportResponse
from mip.api.schemas.signals import DetectedSignalResponse, TransitionLifecycleRequest
from mip.dashboard.api_client import DashboardApiError, DashboardAuthError, MIPApiClient
from mip.dashboard.auth import (
    DashboardSession,
    clear_token_session,
    require_dashboard_session,
)
from mip.dashboard.charts import (
    build_comparison_figure,
    build_timeseries_figure,
    validate_series_compatibility,
)
from mip.dashboard.config import DashboardSettings, get_dashboard_settings
from mip.signals.models import SignalLifecycle

_WINDOW_OPTIONS: tuple[Literal["30d", "90d", "6m", "12m", "24m", "5y"], ...] = (
    "30d",
    "90d",
    "6m",
    "12m",
    "24m",
    "5y",
)
_STATUS_FILTERS: tuple[str, ...] = (
    "All",
    "pending",
    "running",
    "retry_scheduled",
    "succeeded",
    "failed",
    "dead_letter",
    "cancelled",
)
_JOB_TYPE_FILTERS: tuple[str, ...] = ("All", "run_analytics", "run_clustering")


def _handle_api_error(exc: DashboardApiError, session: DashboardSession) -> None:
    if isinstance(exc, DashboardAuthError) and session.auth_mode == "token":
        clear_token_session()
        st.error("Session expired or unauthorized. Please sign in again.")
        st.rerun()
    st.error(f"API error ({exc.error_code}): {exc.message}")


def _render_readiness_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("1. System Readiness")
    try:
        health = client.get_health()
        readiness = client.get_system_readiness()
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("API Liveness", health.status.upper())
    col2.metric("Overall Readiness", readiness.status.upper())
    col3.metric("PostgreSQL", readiness.database.upper())
    col4.metric("pgvector", readiness.pgvector.upper())
    col5.metric("Migrations", readiness.migrations.upper())


def _render_providers_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("2. Provider Health")
    try:
        providers = client.list_providers()
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not providers:
        st.info("No providers are currently registered.")
        return

    rows = [
        {
            "Code": p.code,
            "Name": p.name,
            "Tier": p.tier,
            "Enabled": p.is_enabled,
            "Output Kind": p.capabilities.output_kind,
            "Metric Scale": p.capabilities.metric_scale or "n/a",
            "Health": p.health.status,
            "Consecutive Failures": p.health.consecutive_failures,
        }
        for p in providers
    ]
    st.dataframe(rows, width="stretch", hide_index=True)


def _render_actions_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("3. Sample Dataset Seeding & Analytics Jobs")
    seed_col, job_col = st.columns(2)

    with seed_col:
        st.subheader("Sample Dataset Seeder")
        st.caption("Idempotently seeds the bundled synthetic sample observations.")
        if st.button("Seed Sample Dataset", key="btn_seed_sample"):
            try:
                res = client.seed_sample_dataset()
                st.session_state["mip_last_seed_result"] = res.model_dump(mode="json")
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

        last_seed = st.session_state.get("mip_last_seed_result")
        if isinstance(last_seed, dict):
            st.success(f"Seed completed (collection job `{last_seed['collection_job_id']}`).")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Raw", str(last_seed["items_raw"]))
            m2.metric("Normalised", str(last_seed["items_norm"]))
            m3.metric("Skipped", str(last_seed["items_skipped"]))
            m4.metric("Quarantined", str(last_seed["items_quarantined"]))

    with job_col:
        st.subheader("Submit Analytics / Clustering Job")
        job_type = cast(
            Literal["run_analytics", "run_clustering"],
            st.selectbox("Job Type", ("run_analytics", "run_clustering"), key="sel_job_type"),
        )
        window_code = st.selectbox(
            "Analysis Window",
            _WINDOW_OPTIONS,
            index=3,
            disabled=(job_type == "run_clustering"),
            key="sel_window_code",
        )
        market_raw = st.text_input(
            "Market Code (optional, e.g. US or GLOBAL)",
            value="",
            disabled=(job_type == "run_clustering"),
            key="txt_market_code",
        ).strip()

        b1, b2 = st.columns(2)
        if b1.button("Enqueue Job", key="btn_enqueue_single"):
            req = AnalyticsJobRequest(
                job_type=job_type,
                window_code=window_code,
                market_code=(market_raw.upper() or None) if job_type == "run_analytics" else None,
            )
            try:
                enqueued = client.enqueue_analytics_job(req)
                st.session_state["mip_last_enqueued_msg"] = (
                    f"Enqueued `{job_type}` (job ID: `{enqueued.background_job_id}`)."
                )
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

        if b2.button("Enqueue Analytics + Clustering", key="btn_enqueue_both"):
            try:
                anl_res = client.enqueue_analytics_job(
                    AnalyticsJobRequest(
                        job_type="run_analytics",
                        window_code=window_code,
                        market_code=market_raw.upper() or None,
                    )
                )
                cls_res = client.enqueue_analytics_job(
                    AnalyticsJobRequest(job_type="run_clustering")
                )
                st.session_state["mip_last_enqueued_msg"] = (
                    f"Enqueued `run_analytics` (`{anl_res.background_job_id}`) and "
                    f"`run_clustering` (`{cls_res.background_job_id}`)."
                )
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

        last_msg = st.session_state.get("mip_last_enqueued_msg")
        if isinstance(last_msg, str) and last_msg:
            st.info(last_msg)


def _render_job_monitor_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("4. Background Job Status Monitor")
    f1, f2, f3, f4 = st.columns([2, 2, 1, 1])
    selected_type = f1.selectbox("Filter Job Type", _JOB_TYPE_FILTERS, key="flt_job_type")
    selected_status = f2.selectbox("Filter Status", _STATUS_FILTERS, key="flt_job_status")
    selected_limit = int(f3.selectbox("Limit", (10, 20, 50, 100), index=1, key="flt_job_limit"))
    f4.write("")
    f4.button("Refresh Jobs", key="btn_refresh_jobs")

    job_type_arg = (
        cast(Literal["run_analytics", "run_clustering"], selected_type)
        if selected_type != "All"
        else None
    )
    status_arg = selected_status if selected_status != "All" else None

    try:
        jobs = client.list_analytics_jobs(
            job_type=job_type_arg,
            status=status_arg,
            limit=selected_limit,
            offset=0,
        )
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not jobs:
        st.info("No background jobs match the current filter.")
        return

    rows = [
        {
            "Job ID": str(j.job_id),
            "Type": j.job_type,
            "Status": j.status,
            "Attempts": j.attempts,
            "Created (UTC)": j.created_at.isoformat(),
            "Updated (UTC)": j.updated_at.isoformat(),
            "Last Error": j.last_error or "",
        }
        for j in jobs
    ]
    st.dataframe(rows, width="stretch", hide_index=True)


def _pick_trend_for_window(
    detail: TopicDetailResponse,
    window_code: str,
) -> TrendClassificationResponse | None:
    """Select the persisted trend matching window_code, or the most recently computed one."""
    matching = [t for t in detail.trends if t.window_code == window_code]
    candidates = matching or detail.trends
    if not candidates:
        return None
    return max(candidates, key=lambda t: t.computed_at)


def _format_series_label(series: SeriesDescriptorResponse) -> str:
    synth = " [synthetic]" if series.is_synthetic else ""
    return (
        f"{series.provider_code} | {series.market_code} | "
        f"{series.metric_name} ({series.metric_scale}, {series.granularity}){synth}"
    )


def _render_topic_explorer_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("Topic Explorer")
    try:
        topics: list[TopicResponse] = client.list_topics(limit=500, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not topics:
        st.info(
            "No topics found yet. Open the Operations tab to seed the sample dataset "
            "or run ingestion and analytics."
        )
        return

    search_col, topic_col, win_col = st.columns([2, 3, 1])
    query = search_col.text_input("Search topics", value="", key="explorer_topic_search").strip()
    filtered_topics = (
        [t for t in topics if query.lower() in t.title.lower() or query.lower() in t.slug.lower()]
        if query
        else topics
    )
    if not filtered_topics:
        st.warning(f"No topics matched '{query}'.")
        return

    topic_map = {t.title: t for t in filtered_topics}
    selected_title = topic_col.selectbox(
        "Select topic",
        options=list(topic_map.keys()),
        key="explorer_topic_select",
    )
    selected_topic = topic_map[selected_title]
    window_code = win_col.selectbox(
        "Window",
        options=list(_WINDOW_OPTIONS),
        index=4,
        key="explorer_window_select",
    )

    try:
        detail = client.get_topic_detail(selected_topic.id)
        ts = client.get_topic_timeseries(selected_topic.id, window_code=window_code)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if len(ts.available_series) > 1:
        series_labels = [_format_series_label(s) for s in ts.available_series]
        default_idx = 0
        if ts.selected_series is not None:
            for idx, s in enumerate(ts.available_series):
                if s == ts.selected_series:
                    default_idx = idx
                    break
        chosen_label = st.selectbox(
            "Observation series (provider / market / metric)",
            options=series_labels,
            index=default_idx,
            key=f"explorer_series_{selected_topic.id}",
        )
        chosen_series = ts.available_series[series_labels.index(chosen_label)]
        if ts.selected_series != chosen_series:
            try:
                ts = client.get_topic_timeseries(
                    selected_topic.id,
                    window_code=window_code,
                    market_code=chosen_series.market_code,
                    provider_code=chosen_series.provider_code,
                    metric_name=chosen_series.metric_name,
                    metric_scale=chosen_series.metric_scale,
                    granularity=chosen_series.granularity,
                )
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

    if ts.selected_series is not None and ts.selected_series.is_synthetic:
        st.info("Synthetic sample data: observations are generated for demonstration and testing.")

    for warning in ts.warnings:
        if "Synthetic sample data" not in warning:
            st.warning(warning)

    trend = _pick_trend_for_window(detail, window_code)
    c1, c2, c3 = st.columns(3)
    if trend is not None:
        c1.metric("Classification", f"{trend.classification} ({trend.confidence})")
        seas = trend.metrics_json.get("seasonality", {})
        if isinstance(seas, dict) and seas.get("is_seasonal"):
            peaks = seas.get("peak_months") or []
            c2.metric("Seasonality", f"Seasonal (peaks: {', '.join(str(m) for m in peaks)})")
        else:
            c2.metric("Seasonality", "Non-seasonal / insufficient")
    else:
        c1.metric("Classification", "Not yet computed")
        c2.metric("Seasonality", "Not yet computed")

    if ts.metrics is not None:
        c3.metric(
            "Coverage",
            f"{ts.metrics.point_count}/{ts.metrics.expected_points} "
            f"({ts.metrics.coverage_ratio:.0%})",
        )
    else:
        c3.metric("Coverage", "0/0")

    if ts.points:
        st.plotly_chart(build_timeseries_figure(ts), use_container_width=True)
    else:
        st.info("No observations available for the selected topic and series.")

    _render_clusters_section(client, session, selected_topic, topics)
    _render_comparison_section(client, session, selected_topic, topics, ts, window_code)
    _render_provenance_section(ts)


def _select_explorer_topic(title: str) -> None:
    st.session_state["explorer_topic_select"] = title


def _render_clusters_section(
    client: MIPApiClient,
    session: DashboardSession,
    selected_topic: TopicResponse,
    topics: list[TopicResponse],
) -> None:
    with st.expander("Related Topics & Clusters", expanded=False):
        try:
            clusters = client.list_clusters(limit=100, offset=0)
        except DashboardApiError as exc:
            _handle_api_error(exc, session)
            return

        if not clusters:
            st.info("No semantic or lexical clusters computed yet. Run clustering in Operations.")
            return

        matching = [
            cl
            for cl in clusters
            if any(
                m.subject_type == "topic" and m.subject_id == selected_topic.id for m in cl.members
            )
        ]
        if not matching:
            st.info(f"'{selected_topic.title}' is not currently a member of any cluster.")
            return

        topic_by_id = {t.id: t for t in topics}
        for cl in matching:
            is_lexical = cl.algorithm == "agglomerative_lexical"
            algo_label = "Lexical (token+trigram)" if is_lexical else f"Semantic ({cl.algorithm})"
            provider = cl.config_json.get("embedding_provider", "none")
            model_name = cl.config_json.get("model_name", "n/a")
            st.markdown(
                f"**Cluster:** `{cl.label}` · **Method:** {algo_label} · "
                f"**Embedding:** `{provider}` (`{model_name}`)"
            )
            for m in cl.members:
                if m.subject_type != "topic":
                    st.caption(f"Non-topic member ({m.subject_type}): `{m.subject_id}`")
                    continue
                member_topic = topic_by_id.get(m.subject_id)
                if member_topic is None:
                    st.caption(f"Unresolved topic member: `{m.subject_id}`")
                    continue
                if member_topic.id == selected_topic.id:
                    continue
                col_a, col_b = st.columns([4, 1])
                col_a.write(
                    f"- **{member_topic.title}** "
                    f"(prob: {m.membership_prob:.2f}, dist: {m.distance_to_centroid:.2f})"
                )
                col_b.button(
                    "Explore",
                    key=f"btn_explore_{cl.id}_{member_topic.id}",
                    on_click=_select_explorer_topic,
                    args=(member_topic.title,),
                )


def _render_comparison_section(
    client: MIPApiClient,
    session: DashboardSession,
    selected_topic: TopicResponse,
    topics: list[TopicResponse],
    primary_ts: TopicTimeSeriesResponse,
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"],
) -> None:
    with st.expander("Compatible Topic Comparison", expanded=False):
        if primary_ts.selected_series is None or not primary_ts.points:
            st.info("Select a topic with observations to compare against other topics.")
            return
        candidates = [t for t in topics if t.id != selected_topic.id]
        if not candidates:
            st.info("No other topics are available for comparison.")
            return

        cand_map = {t.title: t for t in candidates}
        chosen_titles = st.multiselect(
            "Compare with up to 3 compatible topics",
            options=list(cand_map.keys()),
            max_selections=3,
            key=f"explorer_compare_{selected_topic.id}",
        )
        if not chosen_titles:
            return

        p_sel = primary_ts.selected_series
        compatible: list[TopicTimeSeriesResponse] = []
        for title in chosen_titles:
            cand = cand_map[title]
            try:
                cand_ts = client.get_topic_timeseries(
                    cand.id,
                    window_code=window_code,
                    market_code=p_sel.market_code,
                    provider_code=p_sel.provider_code,
                    metric_name=p_sel.metric_name,
                    metric_scale=p_sel.metric_scale,
                    granularity=p_sel.granularity,
                )
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

            check = validate_series_compatibility(primary_ts, cand_ts)
            if not check.compatible:
                st.warning(check.reason or f"'{title}' is incompatible.")
            else:
                compatible.append(cand_ts)
                if check.overlap_start and check.overlap_end:
                    st.caption(
                        f"Overlap with **{title}**: "
                        f"{check.overlap_start.date()} → {check.overlap_end.date()}"
                    )

        if compatible:
            st.plotly_chart(
                build_comparison_figure(primary_ts, compatible),
                use_container_width=True,
            )


def _render_provenance_section(ts: TopicTimeSeriesResponse) -> None:
    with st.expander("Data Provenance & Evidence", expanded=False):
        sel = ts.selected_series
        if sel is None:
            st.info("No series selected; provenance is unavailable.")
            return
        source_kind = "Synthetic sample dataset" if sel.is_synthetic else "External provider"
        st.markdown(
            f"- **Source:** `{sel.provider_code}` ({source_kind})\n"
            f"- **Market / Metric:** `{sel.market_code}` · `{sel.metric_name}` "
            f"(`{sel.metric_scale}`, `{sel.granularity}`)\n"
            f"- **Available History:** {sel.history_start.date()} → {sel.history_end.date()} "
            f"({sel.point_count} observations)"
        )
        if ts.metrics is not None:
            st.markdown(
                f"- **Window Coverage:** {ts.metrics.point_count}/{ts.metrics.expected_points} "
                f"({ts.metrics.coverage_ratio:.0%}, {ts.metrics.missing_points} missing)\n"
                f"- **Observation Evidence IDs:** {len(ts.metrics.evidence_observation_ids)} "
                f"normalised observation(s)"
            )
        st.caption(
            "Topic-linked RSS/Atom content evidence is not yet exposed by the API; "
            "unrelated content evidence is not shown."
        )


def _safe_report_filename(slug: str, report_id: uuid.UUID, ext: str) -> str:
    clean_slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")[:60] or "report"
    return f"mip-report-{clean_slug}-{str(report_id)[:8]}.{ext}"


def _render_report_viewer(
    client: MIPApiClient,
    session: DashboardSession,
    report_resp: MarketReportResponse,
) -> None:
    report = report_resp.report
    st.subheader(f"Report: {report.topic_title}")
    st.caption(
        f"Report ID: `{report_resp.report_id}` · Window: `{report.requested_window}` · "
        f"Generated: {report.generated_at.isoformat()} · Schema: `{report.report_schema_version}`"
    )

    if report.provenance.is_synthetic:
        st.info("Synthetic sample data: report is based on generated demonstration observations.")
    for warn in report.limitations.warnings:
        if "Synthetic sample data" not in warn:
            st.warning(warn)
    for reason in report.limitations.insufficient_data_reasons:
        st.warning(f"Insufficient data: {reason}")

    dl_col1, dl_col2 = st.columns(2)
    try:
        md_content = client.export_report(report_resp.report_id, export_format="markdown")
        json_content = client.export_report(report_resp.report_id, export_format="json")
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
    else:
        dl_col1.download_button(
            "Download Markdown",
            data=md_content,
            file_name=_safe_report_filename(report.topic_slug, report_resp.report_id, "md"),
            mime="text/markdown",
            key=f"dl_md_{report_resp.report_id}",
        )
        dl_col2.download_button(
            "Download JSON",
            data=json_content,
            file_name=_safe_report_filename(report.topic_slug, report_resp.report_id, "json"),
            mime="application/json",
            key=f"dl_json_{report_resp.report_id}",
        )

    for sec in report.sections:
        with st.expander(sec.title, expanded=(sec.key == "overview")):
            st.write(sec.summary)
            if sec.metrics:
                st.json(sec.metrics)
            for ins in sec.insights:
                st.markdown(f"- **[{ins.evidence_kind}] {ins.title}:** {ins.summary}")

    prov = report.provenance
    lim = report.limitations
    with st.expander("Provenance & Coverage Details", expanded=False):
        st.markdown(
            f"- **Provider / Market:** `{prov.provider_code or 'n/a'}` / "
            f"`{prov.market_code or 'n/a'}`\n"
            f"- **Metric / Scale / Granularity:** `{prov.metric_name or 'n/a'}` / "
            f"`{prov.metric_scale or 'n/a'}` / `{prov.granularity or 'n/a'}`\n"
            f"- **Coverage:** {lim.point_count}/{lim.expected_points} "
            f"({lim.coverage_ratio:.0%}, {lim.missing_points} missing)\n"
            f"- **Evidence Observation IDs:** {len(prov.evidence_observation_ids)} observation(s)"
        )


def _render_reports_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("Market Intelligence Reports")
    try:
        topics = client.list_topics(limit=500, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not topics:
        st.info(
            "No topics found yet. Open the Operations tab to seed the sample dataset "
            "or run ingestion and analytics."
        )
        return

    topic_map = {t.title: t for t in topics}
    gen_col1, gen_col2, gen_col3 = st.columns([3, 1, 1])
    selected_title = gen_col1.selectbox(
        "Topic",
        options=list(topic_map.keys()),
        key="reports_topic_select",
    )
    selected_topic = topic_map[selected_title]
    window_code = gen_col2.selectbox(
        "Window",
        options=list(_WINDOW_OPTIONS),
        index=4,
        key="reports_window_select",
    )
    if gen_col3.button("Generate Report", key="btn_generate_report"):
        with st.spinner("Generating report..."):
            try:
                created = client.generate_report(
                    GenerateReportRequest(topic_id=selected_topic.id, window_code=window_code)
                )
                st.session_state["mip_active_report_id"] = str(created.report_id)
                st.success(f"Report `{created.report_id}` generated.")
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
                return

    st.subheader("Report History")
    try:
        history = client.list_reports(topic_id=selected_topic.id, limit=50, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not history:
        st.info(f"No reports generated yet for '{selected_topic.title}'.")
        return

    history_labels = {
        (
            f"{str(r.report_id)[:8]} · {r.window_code} · "
            f"{r.created_at.strftime('%Y-%m-%d %H:%M UTC')}"
        ): r.report_id
        for r in history
    }
    active_id = st.session_state.get("mip_active_report_id")
    default_idx = 0
    for idx, rid in enumerate(history_labels.values()):
        if str(rid) == active_id:
            default_idx = idx
            break

    chosen_label = st.selectbox(
        "Select a persisted report snapshot",
        options=list(history_labels.keys()),
        index=default_idx,
        key=f"reports_history_select_{selected_topic.id}",
    )
    chosen_id = history_labels[chosen_label]

    try:
        report_resp = client.get_report(chosen_id)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    _render_report_viewer(client, session, report_resp)


def _render_intelligence_viewer(
    client: MIPApiClient,
    session: DashboardSession,
    rec: AIIntelligenceResponse,
    *,
    is_synthetic: bool = False,
) -> None:
    st.subheader(f"AI Intelligence `{str(rec.id)[:8]}`")
    if is_synthetic:
        st.info(
            "Synthetic sample data: this AI intelligence is based on a synthetic Market Report."
        )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Execution", rec.status)
    m2.metric("Grounding", rec.grounding_status)
    m3.metric("Approval", rec.approval_status)
    m4.metric("Provider", f"{rec.provider} ({rec.model_name or 'n/a'})")

    meta_parts = [f"Source Report: `{rec.source_report_id}`", f"Prompt: `{rec.prompt_version}`"]
    if rec.latency_ms is not None:
        meta_parts.append(f"Latency: {rec.latency_ms:.0f} ms")
    if rec.token_usage:
        meta_parts.append(f"Tokens: {rec.token_usage}")
    st.caption(" · ".join(meta_parts))

    if rec.status == "needs_review":
        st.warning("This AI interpretation requires human review (grounding did not pass).")
    elif rec.status in ("provider_disabled", "provider_unavailable", "failed"):
        st.error(rec.error_message or f"Execution ended with status '{rec.status}'.")

    if rec.intelligence:
        intel = rec.intelligence
        if intel.get("executive_summary"):
            st.markdown(f"**Executive Summary:** {intel['executive_summary']}")
        for label, key in (
            ("Key Findings", "key_findings"),
            ("Risks & Uncertainties", "risks_and_uncertainties"),
            ("Next Research Steps", "next_research_steps"),
        ):
            items = intel.get(key) or []
            if items:
                st.markdown(f"**{label}:**")
                for item in items:
                    st.markdown(f"- {item}")
        claims = intel.get("claims") or []
        if claims:
            with st.expander(f"Structured Claims ({len(claims)})", expanded=False):
                for c in claims:
                    st.markdown(
                        f"- **[{c.get('claim_type', 'claim')}]** {c.get('claim_text', '')} "
                        f"(evidence: `{c.get('evidence_ids', [])}`)"
                    )

    with st.expander("Grounding & Verification Evidence", expanded=False):
        if rec.grounding_issues:
            for issue in rec.grounding_issues:
                st.warning(issue)
        else:
            st.info("No grounding issues recorded.")
        if rec.verification_history:
            st.json(rec.verification_history)

    if rec.approval_status != "pending":
        st.info(
            f"Decision: **{rec.approval_status}** by `{rec.approved_by or 'unknown'}` "
            f"at {rec.approved_at.isoformat() if rec.approved_at else 'n/a'}"
        )
    elif rec.status in ("succeeded", "needs_review"):
        confirmed = st.checkbox(
            "Confirm approval or rejection decision", key=f"intel_confirm_{rec.id}"
        )
        col_app, col_rej = st.columns(2)
        can_approve = confirmed and rec.grounding_passed and rec.status == "succeeded"
        if col_app.button("Approve", key=f"btn_approve_{rec.id}", disabled=not can_approve):
            try:
                updated = client.approve_intelligence(rec.id)
                st.success(f"Approved by {updated.approved_by}.")
                st.rerun()
            except DashboardApiError as exc:
                _handle_api_error(exc, session)
        if col_rej.button("Reject", key=f"btn_reject_{rec.id}", disabled=not confirmed):
            try:
                updated = client.reject_intelligence(rec.id)
                st.success(f"Rejected by {updated.approved_by}.")
                st.rerun()
            except DashboardApiError as exc:
                _handle_api_error(exc, session)


def _render_intelligence_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("AI Intelligence")
    try:
        reports = client.list_reports(limit=100, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not reports:
        st.info("No deterministic Market Reports found yet. Generate one in the Reports tab first.")
    else:
        report_labels = {
            (
                f"{str(r.report_id)[:8]} · {r.window_code} · "
                f"{'[SYNTHETIC] ' if r.is_synthetic else ''}"
                f"{r.created_at.strftime('%Y-%m-%d %H:%M UTC')}"
            ): r
            for r in reports
        }
        sel_col, btn_col = st.columns([4, 1])
        chosen_rep_label = sel_col.selectbox(
            "Source Market Report",
            options=list(report_labels.keys()),
            key="intel_source_report_select",
        )
        chosen_rep = report_labels[chosen_rep_label]
        if btn_col.button("Generate Intelligence", key="btn_generate_intel"):
            try:
                res = client.request_intelligence(
                    GenerateIntelligenceRequest(source_report_id=chosen_rep.report_id)
                )
                st.session_state["mip_active_intelligence_id"] = str(res.intelligence_id)
                st.success(
                    f"Enqueued intelligence `{res.intelligence_id}` "
                    f"(job `{res.background_job_id}`)."
                )
            except DashboardApiError as exc:
                if exc.status_code == 503:
                    st.info(exc.message)
                else:
                    _handle_api_error(exc, session)

    st.subheader("Intelligence History")
    if st.button("Refresh Intelligence", key="btn_refresh_intel"):
        st.rerun()
    try:
        history = client.list_intelligence(limit=50, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not history:
        st.info("No AI intelligence generations recorded yet.")
        return

    hist_labels = {
        (
            f"{str(r.id)[:8]} · {r.status} · grounding={r.grounding_status} · "
            f"approval={r.approval_status}"
        ): r.id
        for r in history
    }
    active_id = st.session_state.get("mip_active_intelligence_id")
    default_idx = 0
    for idx, iid in enumerate(hist_labels.values()):
        if str(iid) == active_id:
            default_idx = idx
            break

    chosen_hist = st.selectbox(
        "Select an AI intelligence record",
        options=list(hist_labels.keys()),
        index=default_idx,
        key="intel_history_select",
    )
    try:
        detail = client.get_intelligence(hist_labels[chosen_hist])
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    source_synthetic_map = {r.report_id: r.is_synthetic for r in reports} if reports else {}
    _render_intelligence_viewer(
        client,
        session,
        detail,
        is_synthetic=source_synthetic_map.get(detail.source_report_id, False),
    )


def _render_niche_detail(cand: NicheCandidateResponse) -> None:
    st.subheader(f"Niche: {cand.title}")
    if cand.data_origin == "synthetic_only":
        st.info("Synthetic sample data: this niche is derived exclusively from synthetic data.")
    elif cand.data_origin == "mixed":
        st.warning("Mixed provenance: this niche combines synthetic and real-source observations.")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        "Niche Score",
        f"{cand.niche_score:.1f}/100" if cand.niche_score is not None else "Insufficient",
    )
    m2.metric("Confidence", cand.confidence)
    m3.metric("Breadth", f"{cand.breadth_count} topic(s)")
    m4.metric("Coverage", f"{cand.coverage_ratio:.0%}")

    st.caption(
        f"Series: `{cand.provider_code}` / `{cand.market_code}` / `{cand.metric_name}` "
        f"(`{cand.metric_scale}`, `{cand.granularity}`) · "
        f"Origin: `{cand.data_origin}` · Evidence IDs: {len(cand.evidence_observation_ids)}"
    )
    if cand.insufficient_data_reason:
        st.warning(f"Insufficient data: {cand.insufficient_data_reason}")
    if cand.missing_dimensions:
        st.warning(f"Missing dimensions: {', '.join(cand.missing_dimensions)}")
    if cand.overlapping_niche_slugs:
        st.info(f"Overlapping niches: {', '.join(cand.overlapping_niche_slugs)}")

    st.markdown("**Constituent Topics:**")
    for m in cand.members:
        col_t, col_btn = st.columns([4, 1])
        col_t.write(f"- **{m.topic_title}** (`{m.role}`, weight={m.weight:.2f})")
        col_btn.button(
            "Explore",
            key=f"btn_niche_explore_{cand.id}_{m.topic_id}",
            on_click=_select_explorer_topic,
            args=(m.topic_title,),
        )


def _render_niche_discovery_section(client: MIPApiClient, session: DashboardSession) -> None:
    st.header("Niche Discovery")
    c_mkt, c_win, c_btn, c_ref = st.columns([2, 1, 1, 1])
    market_input = c_mkt.text_input("Market (optional, e.g. US)", value="", key="niche_mkt").strip()
    window_code = c_win.selectbox("Window", options=list(_WINDOW_OPTIONS), index=4, key="niche_win")
    if c_btn.button("Discover Niches", key="btn_discover_niches"):
        try:
            res = client.discover_niches(
                DiscoverNichesRequest(
                    market_code=market_input.upper() if market_input else None,
                    window_code=window_code,
                )
            )
            st.session_state["mip_active_niche_run_id"] = str(res.run_id)
            st.session_state["niche_offset"] = 0
            st.success(f"Enqueued discovery run `{res.run_id}` (job `{res.background_job_id}`).")
        except DashboardApiError as exc:
            _handle_api_error(exc, session)

    if c_ref.button("Refresh", key="btn_refresh_niches"):
        st.rerun()

    try:
        runs = client.list_niche_runs(limit=20, offset=0)
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not runs:
        st.info("No Niche Discovery runs yet. Click Discover Niches to start one.")
        return

    run_labels = {
        (
            f"{str(r.id)[:8]} · {r.market_code or 'ALL'} · {r.window_code} · "
            f"{r.status} · candidates={r.candidate_count}"
        ): r
        for r in runs
    }
    active_run_id = st.session_state.get("mip_active_niche_run_id")
    default_idx = 0
    for idx, r in enumerate(run_labels.values()):
        if str(r.id) == active_run_id:
            default_idx = idx
            break

    chosen_run_label = st.selectbox(
        "Discovery Run",
        options=list(run_labels.keys()),
        index=default_idx,
        key="niche_run_select",
    )
    selected_run = run_labels[chosen_run_label]
    st.session_state["mip_active_niche_run_id"] = str(selected_run.id)

    if selected_run.status in ("pending", "running"):
        st.info(f"Discovery run `{selected_run.id}` is `{selected_run.status}`. Click Refresh.")
        return
    if selected_run.status == "failed":
        st.error(selected_run.error_message or "Discovery run failed.")
        return

    f1, f2, f3 = st.columns(3)
    cls_filter = f1.selectbox(
        "Classification",
        options=["All", "Emerging", "Rising", "Seasonal", "Evergreen", "Declining", "Unclassified"],
        key="niche_cls_filter",
    )
    origin_filter = f2.selectbox(
        "Data Origin",
        options=["All", "synthetic_only", "real_only", "mixed"],
        key="niche_origin_filter",
    )
    min_score = f3.number_input(
        "Min Score", min_value=0.0, max_value=100.0, value=0.0, step=5.0, key="niche_min_score"
    )

    offset = int(st.session_state.get("niche_offset", 0))
    try:
        candidates = client.list_niches(
            run_id=selected_run.id,
            classification=None if cls_filter == "All" else cls_filter,
            data_origin=None if origin_filter == "All" else origin_filter,
            min_score=min_score if min_score > 0.0 else None,
            limit=50,
            offset=offset,
        )
    except DashboardApiError as exc:
        _handle_api_error(exc, session)
        return

    if not candidates:
        st.info("No niche candidates matched the selected run and filters.")
        return

    rows = [
        {
            "Title": c.title,
            "Classification": c.dominant_classification,
            "Score": f"{c.niche_score:.1f}" if c.niche_score is not None else "Insufficient",
            "Confidence": c.confidence,
            "Topics": c.breadth_count,
            "Coverage": f"{c.coverage_ratio:.0%}",
            "Origin": c.data_origin,
            "Missing": ", ".join(c.missing_dimensions) or "none",
        }
        for c in candidates
    ]
    st.dataframe(rows, width="stretch", hide_index=True)

    cand_map = {f"{c.title} ({c.provider_code}/{c.market_code})": c for c in candidates}
    chosen_cand_label = st.selectbox(
        "Inspect Niche Candidate",
        options=list(cand_map.keys()),
        key=f"niche_cand_select_{selected_run.id}",
    )
    _render_niche_detail(cand_map[chosen_cand_label])


def render_dashboard(
    settings: DashboardSettings | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Render the Phase 4.1 MIP Dashboard (HTTP-decoupled from PostgreSQL)."""
    st.set_page_config(page_title="MIP — Market Intelligence Platform", layout="wide")
    cfg = settings or get_dashboard_settings()

    st.title("MIP — Market Intelligence Platform")
    st.caption(
        f"Phase 4.2 Market Intelligence Dashboard · Mode: `{cfg.MIP_DEPLOYMENT_MODE}` · "
        f"Auth: `{cfg.MIP_AUTH_MODE}`"
    )

    session = require_dashboard_session(cfg, transport=transport)
    if session is None:
        return

    top_left, top_right = st.columns([5, 1])
    top_left.caption(f"Signed in as `{session.actor}` · Backend `{cfg.MIP_API_BASE_URL}`")
    if session.auth_mode == "token" and top_right.button("Sign Out", key="btn_sign_out"):
        clear_token_session()
        st.rerun()

    client = MIPApiClient(
        cfg.MIP_API_BASE_URL,
        bearer_token=session.bearer_token,
        timeout=cfg.MIP_API_TIMEOUT_SECONDS,
        transport=transport,
    )

    niche_tab, comp_tab, ci_tab, sig_tab, explorer_tab, reports_tab, intel_tab, ops_tab = st.tabs(
        [
            "Niche Discovery",
            "Niche Comparisons",
            "Competitive Intelligence",
            "Early Signals",
            "Topic Explorer",
            "Reports",
            "AI Intelligence",
            "Operations",
        ]
    )
    with niche_tab:
        _render_niche_discovery_section(client, session)
    with comp_tab:
        _render_niche_comparisons_section(client, session)
    with ci_tab:
        _render_competitive_intelligence_section(client, session)
    with sig_tab:
        _render_early_signals_section(client, session)
    with explorer_tab:
        _render_topic_explorer_section(client, session)
    with reports_tab:
        _render_reports_section(client, session)
    with intel_tab:
        _render_intelligence_section(client, session)
    with ops_tab:
        _render_readiness_section(client, session)
        _render_providers_section(client, session)
        _render_actions_section(client, session)
        _render_job_monitor_section(client, session)


def _render_comparison_result_viewer(comp: NicheComparisonResponse) -> None:
    """Render an immutable persisted NicheComparisonResponse snapshot."""
    st.markdown(f"#### Comparison `{str(comp.id)[:8]}`")

    if comp.data_origin in ("synthetic_only", "mixed"):
        st.warning(
            f"Provenance: **{comp.data_origin}** — contains synthetic data. "
            "Do not treat relative indices or synthetic trends as real market demand."
        )
    else:
        st.info(
            "Provenance: **real_only** — relative trend interest is not absolute search volume "
            "and does not prove commercial demand."
        )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Compatibility", comp.compatibility_status)
    c2.metric("Confidence", comp.confidence)
    c3.metric("Winner", comp.winner_slug or "None")
    c4.metric("Version", comp.comparison_version)

    st.caption(
        f"Created: {comp.created_at.strftime('%Y-%m-%d %H:%M UTC')} · "
        f"Compared: {', '.join(comp.compared_slugs)}"
    )

    compat = comp.result.compatibility
    if compat.reasons:
        st.markdown("**Compatibility Notes**")
        for reason in compat.reasons:
            st.write(f"- {reason}")
    if compat.excluded_dimensions:
        st.caption(f"Excluded dimensions: {', '.join(compat.excluded_dimensions)}")
    if comp.result.missing_dimensions:
        st.caption(f"Missing dimensions: {', '.join(comp.result.missing_dimensions)}")

    st.markdown("**Dimension Comparison**")
    dim_rows = []
    for dim in comp.result.dimensions:
        row: dict[str, object] = {
            "dimension": dim.dimension,
            "comparable": dim.comparable,
            "winner": dim.winner_slug or "—",
            "note": dim.note or "",
        }
        for slug, val in dim.values_by_slug.items():
            row[slug] = "n/a" if val is None else val
        dim_rows.append(row)
    st.dataframe(dim_rows, width="stretch", hide_index=True)

    st.markdown("**Structural Topic Similarity (not commercial opportunity)**")
    if comp.result.similarities:
        sim_rows = [
            {
                "pair": f"{s.pair[0]} vs {s.pair[1]}",
                "topic_jaccard": s.topic_jaccard,
                "shared_topics": ", ".join(s.shared_topic_slugs) or "none",
                "same_classification": s.same_classification,
            }
            for s in comp.result.similarities
        ]
        st.dataframe(sim_rows, width="stretch", hide_index=True)
    else:
        st.caption("No pairwise similarity entries recorded.")

    with st.expander("Audit Metadata & Source Provenance"):
        st.write(f"**Source Discovery Runs:** `{[str(r) for r in comp.source_run_ids]}`")
        st.write(f"**Candidate Niche IDs:** `{[str(n) for n in comp.candidate_niche_ids]}`")
        st.write(f"**Scoring Versions:** `{comp.scoring_versions}`")


def _render_niche_comparisons_section(client: MIPApiClient, session: DashboardSession) -> None:
    """Render the Phase 6.2.3 Niche Comparisons tab."""
    st.subheader("Niche Comparisons")
    st.caption(
        "Compare two or more discovered niches deterministically. "
        "Comparisons are persisted as immutable snapshots."
    )

    try:
        candidates = client.list_niches(limit=200)
    except DashboardAuthError:
        clear_token_session()
        st.stop()
        return
    except DashboardApiError as exc:
        st.error(f"Could not load niche candidates: {exc}")
        candidates = []

    st.markdown("### Create Comparison")
    if len(candidates) < 2:
        st.info("At least two discovered niches are required to create a comparison.")
    else:
        cand_map = {
            f"{c.title} · {c.market_code} · run {str(c.run_id)[:8]} · {c.data_origin} "
            f"({str(c.id)[:8]})": c
            for c in candidates
        }
        selected_labels = st.multiselect(
            "Select discovered niches to compare (cross-run allowed)",
            options=list(cand_map.keys()),
            key="comparison_selected_niches",
        )
        if len(selected_labels) == 1:
            st.warning("Select at least two niches to compare.")
        submitting = bool(st.session_state.get("comparison_submitting", False))
        if st.button(
            "Compare Niches",
            key="compare_niches_btn",
            disabled=len(selected_labels) < 2 or submitting,
        ):
            st.session_state["comparison_submitting"] = True
            try:
                selected_ids = [cand_map[lbl].id for lbl in selected_labels]
                with st.spinner("Comparing niches and persisting snapshot..."):
                    created = client.create_niche_comparison(selected_ids)
                st.session_state["selected_comparison_id"] = str(created.id)
                st.success(f"Comparison `{str(created.id)[:8]}` saved.")
            except DashboardAuthError:
                clear_token_session()
                st.stop()
                return
            except DashboardApiError as exc:
                st.error(f"Comparison failed: {exc}")
            finally:
                st.session_state["comparison_submitting"] = False

    st.markdown("### Comparison History")
    f1, f2, f3 = st.columns([2, 2, 1])
    compat_filter = f1.selectbox(
        "Compatibility Filter",
        options=["All", "comparable", "partially_comparable", "not_comparable"],
        key="comparison_filter_compat",
    )
    origin_filter = f2.selectbox(
        "Provenance Filter",
        options=["All", "synthetic_only", "real_only", "mixed"],
        key="comparison_filter_origin",
    )
    if f3.button("Refresh", key="comparison_history_refresh"):
        st.rerun()

    filter_sig = (compat_filter, origin_filter)
    if st.session_state.get("comparison_filter_sig") != filter_sig:
        st.session_state["comparison_filter_sig"] = filter_sig
        st.session_state["comparison_history_offset"] = 0

    offset = int(st.session_state.get("comparison_history_offset", 0))
    page_size = 20
    try:
        fetched = client.list_niche_comparisons(
            compatibility_status=None if compat_filter == "All" else compat_filter,
            data_origin=None if origin_filter == "All" else origin_filter,
            limit=page_size + 1,
            offset=offset,
        )
    except DashboardAuthError:
        clear_token_session()
        st.stop()
        return
    except DashboardApiError as exc:
        st.error(f"Could not load comparison history: {exc}")
        return

    has_next = len(fetched) > page_size
    history = fetched[:page_size]

    if not history:
        st.info("No saved niche comparisons match the current filters.")
    else:
        hist_map = {
            f"{str(h.id)[:8]} · {h.compatibility_status} · {h.data_origin} · "
            f"{h.created_at.strftime('%Y-%m-%d %H:%M UTC')}": h
            for h in history
        }
        default_idx = 0
        active_id = st.session_state.get("selected_comparison_id")
        if active_id:
            for idx, h in enumerate(history):
                if str(h.id) == str(active_id):
                    default_idx = idx
                    break
        chosen_label = st.selectbox(
            "Select comparison snapshot",
            options=list(hist_map.keys()),
            index=default_idx,
            key="comparison_history_select",
        )
        selected_comp = hist_map[chosen_label]
        st.session_state["selected_comparison_id"] = str(selected_comp.id)

        p1, p2 = st.columns(2)
        if p1.button("Previous Page", key="comp_prev_page", disabled=offset == 0):
            st.session_state["comparison_history_offset"] = max(0, offset - page_size)
            st.rerun()
        if p2.button("Next Page", key="comp_next_page", disabled=not has_next):
            st.session_state["comparison_history_offset"] = offset + page_size
            st.rerun()

        try:
            detail = client.get_niche_comparison(selected_comp.id)
        except DashboardApiError:
            detail = selected_comp
        _render_comparison_result_viewer(detail)


def _render_landscape_snapshot_viewer(
    client: MIPApiClient, snap: LandscapeSnapshotResponse
) -> None:
    """Render an immutable persisted LandscapeSnapshotResponse."""
    st.markdown(f"#### Snapshot `{str(snap.id)[:8]}`")

    if snap.data_origin in ("synthetic_only", "mixed"):
        st.warning(
            f"Provenance: **{snap.data_origin}** — contains synthetic observations. "
            "Do not treat synthetic prices or listings as real-world market evidence."
        )
    else:
        st.info(
            "Provenance: **real_only** — asking prices are not transaction prices and "
            "observed catalogue counts do not represent market share."
        )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Confidence", snap.confidence)
    c2.metric("Competitors", snap.competitor_count)
    c3.metric("Observations", snap.observation_count)
    c4.metric("Version", snap.snapshot_version)

    st.caption(
        f"Created: {snap.created_at.strftime('%Y-%m-%d %H:%M UTC')} · "
        f"Platform: {snap.platform_code or 'all'} · Category: {snap.category or 'all'}"
    )

    st.markdown("**Overall Asking-Price Distributions (asking prices, not transaction prices)**")
    if snap.result.overall_price_distributions:
        dist_rows = [
            {
                "currency": d.currency,
                "price_type": d.price_type,
                "count": d.count,
                "min": "n/a" if d.minimum is None else d.minimum,
                "p25": "n/a" if d.p25 is None else d.p25,
                "median": "n/a" if d.median is None else d.median,
                "p75": "n/a" if d.p75 is None else d.p75,
                "max": "n/a" if d.maximum is None else d.maximum,
            }
            for d in snap.result.overall_price_distributions
        ]
        st.dataframe(dist_rows, width="stretch", hide_index=True)
    else:
        st.caption("No priced observations available in this snapshot.")

    st.markdown("**Competitor Summaries (observed sample only)**")
    if snap.result.competitors:
        comp_rows = [
            {
                "competitor": c.competitor_key,
                "observations": c.observation_count,
                "identified_listings": c.identified_listing_count,
                "unidentified": c.unidentified_observation_count,
                "provenance": c.provenance.data_origin,
                "confidence": c.confidence.level,
            }
            for c in snap.result.competitors
        ]
        st.dataframe(comp_rows, width="stretch", hide_index=True)
    else:
        st.caption("No competitors included in this snapshot.")

    if snap.result.limitations:
        st.markdown("**Limitations**")
        for lim in snap.result.limitations:
            st.write(f"- {lim}")

    short_id = str(snap.id)[:8]
    e1, e2 = st.columns(2)
    try:
        json_text = client.export_landscape_snapshot(snap.id, export_format="json")
        e1.download_button(
            "Download JSON",
            data=json_text,
            file_name=f"landscape-{short_id}.json",
            mime="application/json",
            key=f"dl_json_{snap.id}",
        )
    except DashboardApiError as exc:
        e1.caption(f"JSON export unavailable: {exc}")
    try:
        md_text = client.export_landscape_snapshot(snap.id, export_format="markdown")
        e2.download_button(
            "Download Markdown",
            data=md_text,
            file_name=f"landscape-{short_id}.md",
            mime="text/markdown",
            key=f"dl_md_{snap.id}",
        )
    except DashboardApiError as exc:
        e2.caption(f"Markdown export unavailable: {exc}")


def _render_competitive_intelligence_section(
    client: MIPApiClient, session: DashboardSession
) -> None:
    """Render the Phase 6.3.5 Competitive Intelligence tab."""
    st.subheader("Competitive Intelligence")
    st.caption(
        "Explore registered competitors, observed listings, and immutable landscape snapshots. "
        "Asking prices are not transaction prices."
    )

    st.markdown("### Competitor Explorer")
    cf1, cf2 = st.columns(2)
    plat_filter = cf1.text_input("Platform filter", value="", key="comp_explorer_platform").strip()
    conf_filter = cf2.selectbox(
        "Identity status",
        options=["All", "Confirmed", "Name candidate"],
        key="comp_explorer_confirmed",
    )
    confirmed_arg: bool | None = None
    if conf_filter == "Confirmed":
        confirmed_arg = True
    elif conf_filter == "Name candidate":
        confirmed_arg = False

    try:
        competitors = client.list_competitors(
            platform_code=plat_filter or None,
            confirmed_identity=confirmed_arg,
            limit=100,
        )
    except DashboardAuthError:
        clear_token_session()
        st.stop()
        return
    except DashboardApiError as exc:
        st.error(f"Could not load competitors: {exc}")
        competitors = []

    if not competitors:
        st.info("No competitors match the current filters.")
    else:
        comp_map = {
            f"{c.canonical_name} · {c.platform_code} ({str(c.id)[:8]})": c for c in competitors
        }
        chosen_comp_label = st.selectbox(
            "Select competitor",
            options=list(comp_map.keys()),
            key="comp_explorer_select",
        )
        selected_comp = comp_map[chosen_comp_label]
        if st.session_state.get("comp_obs_comp_id") != str(selected_comp.id):
            st.session_state["comp_obs_comp_id"] = str(selected_comp.id)
            st.session_state["comp_obs_offset"] = 0

        obs_offset = int(st.session_state.get("comp_obs_offset", 0))
        obs_page_size = 20
        try:
            obs_fetched = client.list_competitor_observations(
                selected_comp.id, limit=obs_page_size + 1, offset=obs_offset
            )
        except DashboardApiError as exc:
            st.error(f"Could not load observations: {exc}")
            obs_fetched = []

        obs_has_next = len(obs_fetched) > obs_page_size
        obs_page = obs_fetched[:obs_page_size]
        if obs_page:
            obs_rows = [
                {
                    "title": o.title,
                    "asking_price": "unknown" if o.asking_price is None else str(o.asking_price),
                    "currency": o.currency or "n/a",
                    "price_type": o.price_type,
                    "source_type": o.source_type,
                    "is_synthetic": o.is_synthetic,
                    "observed_at": o.observed_at.strftime("%Y-%m-%d %H:%M UTC"),
                }
                for o in obs_page
            ]
            st.dataframe(obs_rows, width="stretch", hide_index=True)
            op1, op2 = st.columns(2)
            if op1.button("Previous Observations", key="comp_obs_prev", disabled=obs_offset == 0):
                st.session_state["comp_obs_offset"] = max(0, obs_offset - obs_page_size)
                st.rerun()
            if op2.button("Next Observations", key="comp_obs_next", disabled=not obs_has_next):
                st.session_state["comp_obs_offset"] = obs_offset + obs_page_size
                st.rerun()
        else:
            st.caption("No listing observations recorded for this competitor.")

    st.markdown("### Create Landscape Snapshot")
    sf1, sf2 = st.columns(2)
    snap_plat = sf1.text_input("Platform (optional)", value="", key="comp_snap_platform").strip()
    snap_cat = sf2.text_input("Category (optional)", value="", key="comp_snap_category").strip()
    submitting = bool(st.session_state.get("comp_snapshot_submitting", False))
    if st.button("Create Snapshot", key="comp_create_snapshot_btn", disabled=submitting):
        st.session_state["comp_snapshot_submitting"] = True
        try:
            req = CreateLandscapeSnapshotRequest(
                platform_code=snap_plat or None,
                category=snap_cat or None,
            )
            with st.spinner("Building and persisting landscape snapshot..."):
                created = client.create_landscape_snapshot(req)
            st.session_state["comp_snapshot_id"] = str(created.id)
            st.success(f"Snapshot `{str(created.id)[:8]}` saved.")
        except DashboardAuthError:
            clear_token_session()
            st.stop()
            return
        except DashboardApiError as exc:
            st.error(f"Snapshot creation failed: {exc}")
        finally:
            st.session_state["comp_snapshot_submitting"] = False

    st.markdown("### Landscape Snapshot History")
    hf1, hf2, hf3 = st.columns([2, 2, 1])
    hist_origin = hf1.selectbox(
        "Provenance filter",
        options=["All", "synthetic_only", "real_only", "mixed"],
        key="comp_snap_filter_origin",
    )
    hist_conf = hf2.selectbox(
        "Confidence filter",
        options=["All", "HIGH", "MEDIUM", "LOW", "INSUFFICIENT"],
        key="comp_snap_filter_conf",
    )
    if hf3.button("Refresh", key="comp_snap_refresh"):
        st.rerun()

    sig = (hist_origin, hist_conf)
    if st.session_state.get("comp_snap_filter_sig") != sig:
        st.session_state["comp_snap_filter_sig"] = sig
        st.session_state["comp_snapshot_offset"] = 0

    snap_offset = int(st.session_state.get("comp_snapshot_offset", 0))
    snap_page_size = 20
    try:
        snaps_fetched = client.list_landscape_snapshots(
            data_origin=None if hist_origin == "All" else hist_origin,
            confidence=None if hist_conf == "All" else hist_conf,
            limit=snap_page_size + 1,
            offset=snap_offset,
        )
    except DashboardAuthError:
        clear_token_session()
        st.stop()
        return
    except DashboardApiError as exc:
        st.error(f"Could not load landscape snapshots: {exc}")
        return

    snap_has_next = len(snaps_fetched) > snap_page_size
    snaps = snaps_fetched[:snap_page_size]
    if not snaps:
        st.info("No landscape snapshots match the current filters.")
        return

    snap_map = {
        f"{str(s.id)[:8]} · {s.confidence} · {s.data_origin} · "
        f"{s.created_at.strftime('%Y-%m-%d %H:%M UTC')}": s
        for s in snaps
    }
    default_idx = 0
    active_snap_id = st.session_state.get("comp_snapshot_id")
    if active_snap_id:
        for idx, s in enumerate(snaps):
            if str(s.id) == str(active_snap_id):
                default_idx = idx
                break
    chosen_snap_label = st.selectbox(
        "Select snapshot",
        options=list(snap_map.keys()),
        index=default_idx,
        key="comp_snap_history_select",
    )
    selected_snap = snap_map[chosen_snap_label]
    st.session_state["comp_snapshot_id"] = str(selected_snap.id)

    sp1, sp2 = st.columns(2)
    if sp1.button("Previous Snapshots", key="comp_snap_prev", disabled=snap_offset == 0):
        st.session_state["comp_snapshot_offset"] = max(0, snap_offset - snap_page_size)
        st.rerun()
    if sp2.button("Next Snapshots", key="comp_snap_next", disabled=not snap_has_next):
        st.session_state["comp_snapshot_offset"] = snap_offset + snap_page_size
        st.rerun()

    _render_landscape_snapshot_viewer(client, selected_snap)


_SIGNAL_MANUAL_TARGETS: dict[str, tuple[SignalLifecycle, ...]] = {
    "new": ("active", "resolved", "expired"),
    "active": ("resolved", "expired"),
    "strengthening": ("active", "resolved", "expired"),
    "weakening": ("active", "resolved", "expired"),
    "resolved": (),
    "expired": (),
}


def _fmt_metric(val: float | None, suffix: str = "") -> str:
    return "n/a" if val is None else f"{val:.2f}{suffix}"


def _render_signal_detail_viewer(
    client: MIPApiClient, session: DashboardSession, sig: DetectedSignalResponse
) -> None:
    """Render a detected signal snapshot, audit history, and manual lifecycle controls."""
    st.markdown(f"#### Signal `{str(sig.id)[:8]}` · {sig.signal_type}")

    if sig.data_origin in ("synthetic_only", "mixed"):
        st.warning(
            f"Provenance: **{sig.data_origin}** — contains synthetic data. "
            "Do not treat relative search interest or synthetic signals as real market demand."
        )
    else:
        st.info(
            "Provenance: **real_only** — relative trend interest is not absolute search volume "
            "and does not prove commercial demand."
        )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Signal Type", sig.signal_type)
    c2.metric("Lifecycle", sig.lifecycle_state)
    c3.metric("Confidence", sig.confidence)
    c4.metric("Coverage", f"{sig.coverage_ratio:.0%}")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Short Growth", _fmt_metric(sig.short_growth_pct, "%"))
    m2.metric("Long Growth", _fmt_metric(sig.long_growth_pct, "%"))
    m3.metric("Robust Z-Score", _fmt_metric(sig.robust_z_score))
    m4.metric("Seasonal Strength", _fmt_metric(sig.seasonal_strength))

    st.caption(
        f"Series: `{sig.provider_code}` / `{sig.market_code}` / `{sig.metric_name}` / "
        f"`{sig.metric_scale}` / `{sig.granularity}` · "
        f"Window: `{sig.config_json.get('window_code', 'n/a')}` · "
        f"Version: `{sig.detection_version}` · Config: `{sig.config_hash[:12]}`"
    )

    if sig.reasons:
        st.markdown("**Classification Reasons**")
        for reason in sig.reasons:
            st.write(f"- {reason}")

    with st.expander("Evidence Observation IDs & Audit Metadata"):
        st.write(f"**Observation IDs ({len(sig.evidence_observation_ids)}):**")
        st.code(", ".join(sig.evidence_observation_ids) or "none")
        st.write(f"**Fingerprint:** `{sig.signal_fingerprint}`")
        st.write(f"**First Detected:** {sig.first_detected_at.strftime('%Y-%m-%d %H:%M UTC')}")
        st.write(f"**Created By:** `{sig.created_by or 'unknown'}`")

    st.markdown("**Lifecycle Audit Timeline**")
    if sig.lifecycle_events:
        ev_rows = [
            {
                "from": e.previous_state or "—",
                "to": e.new_state,
                "actor": e.actor,
                "origin": "automated" if e.actor.startswith("system:") else "manual",
                "reason": e.reason or "",
                "timestamp": e.created_at.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for e in sig.lifecycle_events
        ]
        st.dataframe(ev_rows, width="stretch", hide_index=True)
    else:
        st.caption("No lifecycle events recorded.")

    st.markdown("**Manual Lifecycle Transition**")
    allowed_targets = _SIGNAL_MANUAL_TARGETS.get(sig.lifecycle_state, ())
    if not allowed_targets:
        st.info(f"Signal is in terminal state **{sig.lifecycle_state}**; no transitions allowed.")
        return

    target = st.selectbox(
        "Target lifecycle state",
        options=list(allowed_targets),
        key=f"sig_target_state_{sig.id}",
    )
    reason_input = st.text_input(
        "Reason (optional)",
        value="",
        key=f"sig_transition_reason_{sig.id}",
    ).strip()
    confirmed = st.checkbox(
        f"Confirm transition from '{sig.lifecycle_state}' to '{target}'",
        key=f"sig_transition_confirm_{sig.id}",
    )
    if st.button(
        "Apply Transition",
        key=f"sig_apply_transition_{sig.id}",
        disabled=not confirmed,
    ):
        try:
            with st.spinner("Updating signal lifecycle..."):
                updated = client.transition_signal_lifecycle(
                    sig.id,
                    TransitionLifecycleRequest(
                        new_state=target,
                        reason=reason_input or None,
                    ),
                )
            st.success(f"Signal `{str(updated.id)[:8]}` moved to **{updated.lifecycle_state}**.")
            st.rerun()
        except DashboardAuthError:
            clear_token_session()
            st.stop()
            return
        except DashboardApiError as exc:
            st.error(f"Lifecycle transition failed: {exc}")


def _render_early_signals_section(client: MIPApiClient, session: DashboardSession) -> None:
    """Render the Phase 6.4.3b Early Signals tab."""
    st.subheader("Early Signals")
    st.caption(
        "Inspect persisted early market signals, evolution audit history, and provenance. "
        "Manual transitions to strengthening/weakening are disabled."
    )

    f1, f2, f3, f4, f5 = st.columns([2, 2, 2, 2, 1])
    sig_type = f1.selectbox(
        "Signal type",
        options=[
            "All",
            "emerging",
            "accelerating",
            "decelerating",
            "declining",
            "anomalous",
            "seasonal_context",
        ],
        key="signals_filter_type",
    )
    sig_state = f2.selectbox(
        "Lifecycle state",
        options=[
            "All",
            "new",
            "active",
            "strengthening",
            "weakening",
            "resolved",
            "expired",
        ],
        key="signals_filter_state",
    )
    sig_origin = f3.selectbox(
        "Provenance",
        options=["All", "synthetic_only", "real_only", "mixed"],
        key="signals_filter_origin",
    )
    sig_conf = f4.selectbox(
        "Confidence",
        options=["All", "HIGH", "MEDIUM", "LOW", "INSUFFICIENT"],
        key="signals_filter_conf",
    )
    if f5.button("Refresh", key="signals_refresh"):
        st.rerun()

    filter_sig = (sig_type, sig_state, sig_origin, sig_conf)
    if st.session_state.get("signals_filter_sig") != filter_sig:
        st.session_state["signals_filter_sig"] = filter_sig
        st.session_state["signals_offset"] = 0

    offset = int(st.session_state.get("signals_offset", 0))
    page_size = 20
    try:
        fetched = client.list_signals(
            signal_type=None if sig_type == "All" else sig_type,
            lifecycle_state=None if sig_state == "All" else sig_state,
            data_origin=None if sig_origin == "All" else sig_origin,
            confidence=None if sig_conf == "All" else sig_conf,
            limit=page_size + 1,
            offset=offset,
        )
    except DashboardAuthError:
        clear_token_session()
        st.stop()
        return
    except DashboardApiError as exc:
        st.error(f"Could not load signals: {exc}")
        return

    has_next = len(fetched) > page_size
    page = fetched[:page_size]
    if not page:
        st.info("No detected signals match the current filters.")
        return

    sig_map = {
        f"{str(s.id)[:8]} · {s.signal_type} · {s.lifecycle_state} · {s.confidence} · "
        f"{s.data_origin}": s
        for s in page
    }
    default_idx = 0
    active_id = st.session_state.get("selected_signal_id")
    if active_id:
        for idx, s in enumerate(page):
            if str(s.id) == str(active_id):
                default_idx = idx
                break
    chosen_label = st.selectbox(
        "Select signal",
        options=list(sig_map.keys()),
        index=default_idx,
        key="signals_history_select",
    )
    selected_sig = sig_map[chosen_label]
    st.session_state["selected_signal_id"] = str(selected_sig.id)

    p1, p2 = st.columns(2)
    if p1.button("Previous Signals", key="signals_prev_page", disabled=offset == 0):
        st.session_state["signals_offset"] = max(0, offset - page_size)
        st.rerun()
    if p2.button("Next Signals", key="signals_next_page", disabled=not has_next):
        st.session_state["signals_offset"] = offset + page_size
        st.rerun()

    try:
        detail = client.get_signal(selected_sig.id)
    except DashboardApiError:
        detail = selected_sig
    _render_signal_detail_viewer(client, session, detail)


def main() -> None:
    """Streamlit entrypoint."""
    render_dashboard()


if __name__ == "__main__":
    main()
