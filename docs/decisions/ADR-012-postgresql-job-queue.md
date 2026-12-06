# ADR-012: PostgreSQL FOR UPDATE SKIP LOCKED Job Queue

- **Status:** Approved (Phase 0 Review)

## Context
MIP's `api` and `scheduler` enqueue asynchronous background tasks (provider ingestion, normalisation, analytics refreshes, semantic clustering, and LangGraph research workflows) executed by `mip-worker`.

## Problem
Should MIP introduce Redis (with Celery/RQ/ARQ) as a dedicated message broker, or use PostgreSQL as its initial background job queue?

## Options Considered
1. **Redis + Celery/ARQ:** Adds a 5th core container, separate persistence/backup configuration, and dual-system failure modes.
2. **PostgreSQL `background_jobs` table with `FOR UPDATE SKIP LOCKED`:** Transactional job enqueueing and leasing inside the existing PostgreSQL 16 database.

## Decision
Approve **PostgreSQL `FOR UPDATE SKIP LOCKED`** for the initial implementation. **Do not introduce Redis** unless a documented technical requirement (e.g., high-throughput sub-second pub/sub or multi-node worker fan-out exceeding PostgreSQL polling limits) justifies it.

## Rationale
MIP targets single-node local and small LAN deployments (`<= 10` concurrent users). PostgreSQL `FOR UPDATE SKIP LOCKED` provides atomic job claiming, lease expiration recovery, priority ordering, idempotency keys, and ACID consistency with domain tables at zero additional infrastructure cost.

## Consequences
- **Positive:** Simpler Docker Compose stack, atomic enqueue-with-DB-write transactions, unified backup.
- **Negative:** Requires implementing a lightweight polling loop (`1–2s` interval) and stale-lease reaper in `mip-worker`; not suited for ultra-high-frequency sub-100ms event streaming.
