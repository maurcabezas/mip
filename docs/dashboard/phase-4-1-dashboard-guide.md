# Phase 4.1: Decoupled Streamlit Dashboard Guide

- **Document ID:** `MIP-DASH-001`
- **Status:** Implemented (Phase 4.1 — First Visible Application)

---

## 1. Architecture & Isolation

The `dashboard` container ([Dockerfile.dashboard](../../Dockerfile.dashboard)) provides MIP's first web UI on port `8501` while preserving strict separation from backend internals ([ADR-004](../decisions/ADR-004-streamlit-dashboard.md)):

- **Separate Dependency Footprint:** `streamlit` lives solely in the `[project.optional-dependencies].dashboard` extra. Core `api`, `worker`, and `migrator` containers ([Dockerfile](../../Dockerfile)) do not install UI packages.
- **Network & Database Isolation:** `dashboard` attaches **only** to `mip_edge` (never `mip_internal`) and receives zero `POSTGRES_*` or `DATABASE_URL` environment variables. All reads and mutations flow over HTTP to `MIP_API_BASE_URL` (`http://api:8000` inside Compose).

---

## 2. Authentication Modes (`ADR-013`)

1. **`localhost` + `MIP_AUTH_MODE=none`:** Opens directly as `local-anonymous` when `MIP_DEPLOYMENT_MODE=localhost`, `MIP_BIND_HOST=127.0.0.1`, and `MIP_PUBLIC_URL` resolves to localhost.
2. **`lan` + `MIP_AUTH_MODE=token`:** Displays a Bearer token sign-in gate. Tokens are verified live against `GET /api/v1/auth/verify` and stored only in per-browser-tab `st.session_state` (ambient `MIP_API_AUTH_TOKEN` is never auto-injected into browser sessions).
3. **`lan` + `MIP_AUTH_MODE=reverse_proxy`:** Requires `MIP_API_AUTH_TOKEN` (for outbound Dashboard → API calls), `MIP_PROXY_SHARED_SECRET` (`>= 32` chars in `production`), and loopback `MIP_BIND_HOST` unless `MIP_ALLOW_NON_LOOPBACK_PROXY_BIND=true`. Incoming `MIP_TRUSTED_IDENTITY_HEADER` (default `Remote-User`) is rejected unless `X-MIP-Proxy-Secret` matches `MIP_PROXY_SHARED_SECRET` in constant time.

---

## 3. Phase 4.1 Capabilities

1. **System Readiness:** Queries `GET /health` and `GET /api/v1/system/readiness` (`database`, `pgvector`, `migrations`).
2. **Provider Health:** Queries `GET /api/v1/providers` to display registered providers and health snapshots.
3. **Sample Dataset Seeding & Job Submission:** Triggers `POST /api/v1/ingestion/seed` and enqueues `run_analytics` / `run_clustering` via `POST /api/v1/analytics/jobs`.
4. **Persistent Background-Job Monitor:** Queries `GET /api/v1/analytics/jobs` with bounded pagination (`limit <= 100`) and `job_type` / `status` filtering.
