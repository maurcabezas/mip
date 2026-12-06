# Security Architecture & Licence Governance

- **Document ID:** `MIP-SEC-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Defense-in-Depth Architecture

1. **Network Segmentation:** `mip_internal` (`internal: true`) isolates `postgres` with zero internet egress and zero host port bindings. `worker` attaches to `mip_internal` and `mip_egress` (outbound-only bridge, zero published host ports). Only `api` (`8000`) and `dashboard` (`8501`) attach to `mip_edge`.
2. **Consistent Authentication Modes ([ADR-013](../decisions/ADR-013-lan-authentication-model.md)):**
   - *Localhost (`MIP_DEPLOYMENT_MODE=localhost`, `MIP_BIND_HOST=127.0.0.1`, `MIP_AUTH_MODE=none`):* Permitted only when all local bindings and `MIP_PUBLIC_URL` resolve to localhost.
   - *LAN / Server (`MIP_DEPLOYMENT_MODE=lan` or non-localhost URL/bind):* Fail-fast startup guard refuses `MIP_AUTH_MODE=none`. Requires either `token` (FastAPI `Bearer` auth + Streamlit session login gate via `/api/v1/auth/verify`) or `reverse_proxy` (TLS proxy auth for browser + `Bearer` token for API). `/docs` and `/openapi.json` are auth-gated or disabled in `lan` mode.
3. **SSRF Egress Guard:** All user-supplied URLs (RSS feeds, optional MCP endpoints) pass through a DNS-resolving IP filter blocking loopback, link-local, and RFC 1918 private ranges unless explicitly allowlisted by the operator.
4. **Security Documentation Plan:** Repository root will include `SECURITY.md` (responsible disclosure contact, supported versions, LAN hardening checklist) prior to the first public release (`v0.1.0`).

---

## 2. Third-Party Dependency Licence Review

MIP's own source code is proposed under the **Apache License 2.0** (OSI-approved permissive; see [ADR-011](../decisions/ADR-011-open-source-license.md)). MIP clearly separates its licence from third-party dependencies:

| Component / Package | Licence | OSI-Approved? | Compatibility & Boundary Notes |
| :--- | :--- | :---: | :--- |
| **MIP Core Codebase** | **Apache-2.0** | Yes | Permissive; existing `LICENSE` in repository root. |
| **PostgreSQL 16 & `pgvector`** | PostgreSQL License | Yes | BSD/MIT-like permissive; run as separate DB container. |
| **FastAPI, Pydantic, SQLAlchemy, Alembic, `intfloat/multilingual-e5-small`, `BAAI/bge-small-en-v1.5`** | MIT | Yes | Fully compatible with Apache-2.0. |
| **Streamlit, `sentence-transformers`, `asyncpg`** | Apache-2.0 | Yes | Fully compatible with Apache-2.0. |
| **`langgraph` & `langgraph-checkpoint-postgres`** | MIT | Yes | Core OSS libraries are MIT. (**Do NOT use `langgraph-api` / LangGraph Platform**, which is Elastic License 2.0). |
| **`psycopg` (v3)** | **LGPL-3.0-only** | Yes (weak copyleft) | Transitive/runtime dependency of `langgraph-checkpoint-postgres`. Dynamically imported Python library (unmodified) — compatible with Apache-2.0 application code; core `api`/`worker` I/O uses `asyncpg` (Apache-2.0). |
| **Optional `n8n`** | **Sustainable Use License (SUL)** | **No** (Source-Available) | **Not OSI-approved.** Cannot be bundled into a commercial hosted SaaS offering. Strictly isolated in an optional Docker Compose profile (`--profile automation`) and never imported by MIP. |
| **Wikimedia Pageviews Data** | **CC0 1.0** | Public Domain | Numerical metrics are Public Domain; Wikipedia text (if ever fetched) is CC BY-SA 4.0. |
