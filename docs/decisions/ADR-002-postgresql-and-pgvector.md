# ADR-002: PostgreSQL 16 and pgvector as Unified Data Store

- **Status:** Approved (Phase 0)

## Context
MIP requires relational storage for provenance and time-series observations, JSONB for raw provider payloads, vector similarity search for semantic clustering, and durable checkpointing for LangGraph.

## Problem
Should MIP deploy separate specialized databases (e.g., PostgreSQL + Qdrant/Milvus + TimescaleDB) or a unified store?

## Options Considered
1. **PostgreSQL + external Vector DB (Qdrant/Chroma):** Separate vector synchronization and backup pipelines.
2. **SQLite + local vector extension:** Lacks concurrent multi-container write safety for `api` + `worker`.
3. **PostgreSQL 16 + `pgvector`:** Unified ACID relational, JSONB, time-series, and HNSW vector store.

## Decision
Use **PostgreSQL 16 with `pgvector`** as the single database engine for Phases 0–8.

## Rationale
Eliminates cross-database consistency bugs, simplifies backups (`pg_dump`), runs in one container, supports the `FOR UPDATE SKIP LOCKED` background job queue ([ADR-012](./ADR-012-postgresql-job-queue.md)), and integrates natively with `langgraph-checkpoint-postgres`.

## Consequences
- **Positive:** Zero sync lag between metadata and embeddings; minimal RAM footprint on local/LAN hosts.
- **Negative:** Vector scale beyond ~1M+ high-dimensional embeddings would eventually require dedicated vector infrastructure or partitioning.
