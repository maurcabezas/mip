# ADR-013: Localhost-Only Default & Mandatory LAN Authentication

- **Status:** Approved (Phase 0 Review)

## Context
MIP supports both single-user `localhost` execution and shared self-hosted LAN deployment (e.g., behind a reverse proxy or on a private subnet). Exposing unauthenticated API or Streamlit mutation endpoints on a LAN creates unacceptable risk.

## Problem
How should MIP enforce authentication consistently across both the FastAPI REST API and the Streamlit Dashboard without breaking zero-friction `localhost` onboarding?

## Options Considered
1. **Bind-address-only check (`MIP_BIND_HOST != 127.0.0.1`):** Easily bypassed if a reverse proxy on the host forwards LAN traffic to `127.0.0.1:8501`.
2. **Explicit `MIP_DEPLOYMENT_MODE` + `MIP_AUTH_MODE` fail-fast guard with aligned API + Dashboard auth:** Separates `localhost` convenience from mandatory LAN authentication.

## Decision
Approve **localhost-only (`MIP_DEPLOYMENT_MODE=localhost`, `MIP_BIND_HOST=127.0.0.1`, `MIP_AUTH_MODE=none`) by default**, and mandate authentication whenever MIP is exposed to a LAN (`MIP_DEPLOYMENT_MODE=lan` or non-localhost `MIP_PUBLIC_URL`/`MIP_BIND_HOST`):
- **FastAPI (`/api/v1/*`):** Enforces constant-time `Authorization: Bearer <MIP_API_AUTH_TOKEN>` in `token` and `reverse_proxy` modes; `/docs` and `/openapi.json` are disabled or auth-gated in LAN mode.
- **Streamlit Dashboard (`:8501`):** In `token` mode, enforces a session login gate verifying the token against `/api/v1/auth/verify`; in `reverse_proxy` mode, relies on upstream TLS proxy auth (BasicAuth/OIDC/Authelia) for browser users while authenticating Dashboard -> FastAPI calls with `MIP_API_AUTH_TOKEN`.

## Rationale
Prevents accidental unauthenticated LAN exposure—including behind a local reverse proxy—while keeping `localhost` startup frictionless.

## Consequences
- **Positive:** Consistent security boundary across both UI and REST API; fail-fast misconfiguration protection.
- **Negative:** LAN operators must configure `MIP_API_AUTH_TOKEN` (and optionally reverse-proxy auth) in `.env`.
