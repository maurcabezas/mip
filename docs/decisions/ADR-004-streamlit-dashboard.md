# ADR-004: Streamlit for Interactive Dashboard

- **Status:** Approved (Phase 0)

## Context
MIP requires an interactive local/LAN web UI for exploring trends, viewing opportunity score breakdowns, uploading Google Trends CSVs, and approving AI reports.

## Problem
Should MIP build a separate TypeScript/React frontend or a Python-native data UI?

## Options Considered
1. **React / Next.js SPA:** Rich customization, but requires Node.js toolchain, separate build pipeline, and frontend maintenance.
2. **Streamlit:** Pure Python, Apache-2.0 licensed, rapid data/chart iteration, communicates with FastAPI via HTTP.

## Decision
Select **Streamlit** (Apache-2.0) as the Phase 0–8 dashboard, strictly decoupled from the database by consuming only FastAPI `/api/v1` endpoints and enforcing consistent LAN authentication ([ADR-013](./ADR-013-lan-authentication-model.md)).

## Rationale
Allows Python data/AI engineers to deliver rich interactive analytics and HITL review queues rapidly while keeping the API boundary clean enough to support a future SPA if desired.

## Consequences
- **Positive:** Zero JS/TS build complexity; fast delivery in Phase 7.
- **Negative:** Less fine-grained UI layout control than a custom React frontend; requires HTTP client discipline so UI never imports DB models.
