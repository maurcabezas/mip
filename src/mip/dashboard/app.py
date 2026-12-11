"""Phase 4.1 Streamlit application: readiness, providers, seeding, and job monitoring."""

from __future__ import annotations

from typing import Literal, cast

import httpx
import streamlit as st

from mip.api.schemas.analytics import AnalyticsJobRequest
from mip.dashboard.api_client import DashboardApiError, DashboardAuthError, MIPApiClient
from mip.dashboard.auth import (
    DashboardSession,
    clear_token_session,
    require_dashboard_session,
)
from mip.dashboard.config import DashboardSettings, get_dashboard_settings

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
        f"Phase 4.1 Operations Dashboard · Mode: `{cfg.MIP_DEPLOYMENT_MODE}` · "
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

    _render_readiness_section(client, session)
    _render_providers_section(client, session)
    _render_actions_section(client, session)
    _render_job_monitor_section(client, session)


def main() -> None:
    """Streamlit entrypoint."""
    render_dashboard()


if __name__ == "__main__":
    main()
