# ADR-005: LangGraph for Stateful AI Research Workflows

- **Status:** Approved (Phase 0)

## Context
MIP's AI-assisted research pipeline requires multi-step deterministic preparation, LLM synthesis, validation retries, and a Human-in-the-Loop (HITL) review gate.

## Problem
How should MIP orchestrate stateful AI research workflows with crash recovery and human approval?

## Options Considered
1. **Ad-hoc Python scripts:** Fragile retry/state handling and no built-in HITL pause/resume.
2. **LangGraph API Server (`langgraph-api`):** Source-available Elastic License 2.0; incompatible with pure permissive self-hosting.
3. **Embedded `langgraph` + `langgraph-checkpoint-postgres` (MIT):** Runs inside `mip-worker` backed by MIP's PostgreSQL instance.

## Decision
Use **MIT-licensed `langgraph` and `langgraph-checkpoint-postgres`** embedded inside `mip-worker`, explicitly avoiding `langgraph-api`.

## Rationale
Provides durable PostgreSQL checkpointing, typed state graphs, and native `interrupt()`/resume for human review under a permissive MIT licence.

## Consequences
- **Positive:** Resumable workflows, clean separation of deterministic vs LLM nodes, permissive MIT core.
- **Negative:** `langgraph-checkpoint-postgres` depends on `psycopg` v3 (LGPL-3.0-only dynamic dependency), requiring clear licence documentation.
