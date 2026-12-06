# ADR-008: Relational + pgvector Storage for Semantic Relationships

- **Status:** Approved (Phase 0)

## Context
MIP models typed semantic relationships (`RELATED_TO`, `BELONGS_TO`, `POPULAR_IN`, `TRENDING_DURING`, `SUITABLE_FOR`, `DERIVED_FROM`) with confidence and evidence pointers.

## Problem
Should MIP introduce a dedicated graph database (e.g., Neo4j) or store semantic relationships in PostgreSQL?

## Options Considered
1. **Dedicated Graph DB (Neo4j):** Optimized for deep 5+ hop traversals, but adds a heavy JVM container, separate query language, and dual-write synchronization.
2. **PostgreSQL adjacency table (`semantic_relationships`) + `pgvector`:** Relational edges with indexed `source_id`/`target_id` and JSONB evidence pointers.

## Decision
Store semantic relationships in **PostgreSQL** (`semantic_relationships` + `pgvector`), without introducing a graph database.

## Rationale
MIP's semantic queries are 1–2 hop neighbourhood lookups, cluster memberships, and vector similarity joins—all handled efficiently by PostgreSQL B-tree/GIN/HNSW indexes and recursive CTEs.

## Consequences
- **Positive:** Single database to back up, secure, and transact against.
- **Negative:** If future phases ever require deep multi-hop graph algorithms at massive scale, a graph engine can be evaluated later.
