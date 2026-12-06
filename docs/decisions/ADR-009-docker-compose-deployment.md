# ADR-009: Portable Docker Compose Deployment

- **Status:** Approved (Phase 0)

## Context
MIP must run identically on a developer's macOS/Linux laptop (`localhost`) and on a self-hosted LAN server using parameterized configuration.

## Problem
What container orchestration mechanism should MIP standardize on for Phases 0–8?

## Options Considered
1. **Bare-metal Python venv + local Postgres:** Fragile `pgvector` native extension setup across OSes.
2. **Kubernetes / Helm:** Over-engineered for single-node local-first and LAN deployments.
3. **Docker Compose v2:** Ubiquitous, declarative, supports network isolation (`internal: true`) and optional profiles (`--profile automation`).

## Decision
Standardize on **Docker Compose v2** with parameterized `.env` configuration and zero hardcoded IPs.

## Rationale
Provides reproducible `pgvector` environments, clean network segmentation between `mip_edge` and `mip_internal`, and one-command onboarding (`docker compose up -d`).

## Consequences
- **Positive:** Portable across macOS, Linux, and LAN servers.
- **Negative:** Single-host deployment limit (multi-node scaling is out of scope for Phases 0–8).
