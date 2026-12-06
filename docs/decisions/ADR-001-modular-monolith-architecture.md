# ADR-001: Modular Monolith Architecture

- **Status:** Approved (Phase 0)

## Context
MIP is an open-source, local-first market intelligence platform targeting solo researchers and small self-hosted LAN deployments (`<= 10` concurrent users).

## Problem
How should MIP structure its backend services to balance maintainability and clean domain boundaries against operational simplicity?

## Options Considered
1. **Microservices:** Separate services and databases for ingestion, analytics, semantic clustering, AI workflows, and reporting.
2. **Unstructured Monolith:** Single flat Python package mixing HTTP handlers, SQL, and analytics.
3. **Modular Monolith:** Single codebase with strict internal domain package boundaries, deployed as `api`, `worker`, and `dashboard` containers sharing PostgreSQL.

## Decision
Adopt a **Modular Monolith** with strict internal module boundaries and three runtime containers (`api`, `worker`, `dashboard`).

## Rationale
Avoids distributed-systems overhead (network serialization, distributed transactions, service discovery) while preserving clean interfaces that allow future extraction if scale ever demands it.

## Consequences
- **Positive:** Fast local development, single-command Docker Compose deployment, simple ACID transactions.
- **Negative:** Requires discipline (enforced via PR reviews and import rules) to prevent cross-module coupling.
