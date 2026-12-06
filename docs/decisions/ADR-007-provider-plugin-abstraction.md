# ADR-007: Common Data Provider Plugin Abstraction

- **Status:** Approved (Phase 0)

## Context
MIP must ingest from public APIs (Wikimedia, RSS), manual CSVs, and optional authenticated/MCP sources (Etsy v3, Pinterest v5, Reddit, EverBee MCP) without vendor lock-in.

## Problem
How should MIP decouple ingestion, normalisation, and analytics from individual data providers?

## Options Considered
1. **Per-provider custom pipelines:** Fast initially, but leads to duplicated retry/rate-limit logic and tight Etsy/EverBee coupling.
2. **Unified `BaseProvider` contract + entry-point registry:** Standardised capabilities, health checks, rate limiting, raw capture, and canonical normalisation.

## Decision
Adopt a **unified `BaseProvider` plugin abstraction** with explicit capability declarations and four provider tiers (`core_public`, `optional_api`, `optional_mcp`, `manual_import`).

## Rationale
Guarantees graceful degradation when optional providers are disabled or rate-limited and enables community contributors to add new providers cleanly.

## Consequences
- **Positive:** Zero mandatory dependency on Etsy, EverBee, or any single API; consistent provenance.
- **Negative:** Slight upfront interface design discipline required in Phase 2.
