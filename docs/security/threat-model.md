# Security Threat Model

- **Document ID:** `MIP-SEC-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Threat Analysis Matrix (STRIDE-Aligned)

| Threat Domain | Threat & Attack Vector | Likelihood | Impact | Concrete Engineering Mitigation |
| :--- | :--- | :---: | :---: | :--- |
| **API Credentials** | Leakage of Gemini, OpenAI, Etsy, Pinterest, or Reddit keys via Git, logs, or UI. | Medium | High | `.env` gitignored; `gitleaks` in CI; log redaction filter; secrets never returned by `/api/v1/providers`. |
| **Database Access** | Unauthorised LAN/external access to PostgreSQL (`5432`) and `pgvector` data. | Medium | Critical | `postgres` runs on `mip_internal` (`internal: true`) with **no host port binding** by default; least-privilege DB role. |
| **Authentication** | Unauthenticated mutation of jobs, CSVs, or reports on a LAN deployment. | High (LAN) | High | Localhost-only default (`MIP_DEPLOYMENT_MODE=localhost`); fail-fast guard enforces `MIP_AUTH_MODE=token` or `reverse_proxy` on LAN, aligning FastAPI `Bearer` auth with Streamlit session login/proxy auth. |
| **LAN Exposure** | Plaintext HTTP traffic or accidental exposure of internal debug endpoints on LAN. | Medium | High | Reverse proxy with TLS on LAN; `/docs` configurable; strict CORS allowlist (`MIP_CORS_ORIGINS`). |
| **SSRF** | User-configured RSS feed or MCP URL targeting internal LAN/metadata IPs (`169.254.169.254`, `10.0.0.0/8`, `127.0.0.1`). | Medium | High | URL scheme allowlist (`https://`, optional `http://`), DNS resolution check blocking private/loopback/link-local CIDRs before request, redirects disabled or re-validated. |
| **SQL Injection** | Malicious keyword/CSV strings injected into SQL queries or `pgvector` filters. | Low | Critical | 100% SQLAlchemy ORM / parameterized queries; zero f-string SQL; strict Pydantic input validation. |
| **Prompt Injection** | Adversarial directives embedded in RSS titles, Reddit posts, or CSV text hijacking LLM report output. | Medium | Medium | `<untrusted_evidence>` delimiters, zero LLM tool-calling permissions, Pydantic schema + citation/numeric guard, HITL review gate. |
| **Malicious External Content** | Oversized XML/RSS bombs (XXE/billion laughs), malformed CSVs, or XSS in Markdown reports. | Medium | Medium | `defusedxml` for RSS/Atom parsing, streaming payload size caps (`<= 10 MB`), sanitized Markdown rendering in Streamlit. |
| **Dependency Vulnerabilities** | CVEs in Python packages or base Docker images. | High | Medium | Dependabot, `pip-audit`, Trivy image scan in CI, pinned lockfiles (`uv.lock` / `requirements.lock`). |
| **Docker Security** | Container breakout or root-owned host volume files. | Low | High | Non-root `USER` in Dockerfiles, minimal `python:3.12-slim` bases, `no-new-privileges: true`, dropped Linux capabilities. |
| **Logging Sensitive Info** | Authorization headers, OAuth tokens, or full DB DSNs printed in stack traces. | Medium | High | Centralised `observability` redaction processor masking `Authorization`, `x-api-key`, `token`, `password`, `dsn` keys. |
| **Backup Security** | Unencrypted `pg_dump` backups containing optional provider tokens or proprietary research. | Low | Medium | `provider_configs` secrets stored in `.env`/Docker secrets (not DB) wherever possible; backup volume permissions `0700` + optional `age`/GPG encryption. |
