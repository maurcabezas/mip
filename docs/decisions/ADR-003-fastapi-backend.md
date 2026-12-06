# ADR-003: FastAPI for REST API Backend

- **Status:** Approved (Phase 0)

## Context
MIP needs a versioned REST API (`/api/v1`) for the Streamlit dashboard, optional n8n automation, and future external consumers such as Podlisto.

## Problem
Which Python web framework should power MIP's API layer?

## Options Considered
1. **Django / DRF:** Heavy ORM/admin coupling; less ergonomic for async + Pydantic v2 contracts.
2. **Flask:** Lacks native async, automatic OpenAPI generation, and built-in Pydantic validation.
3. **FastAPI:** Async-native, Pydantic v2 validation, automatic OpenAPI/Swagger (`/docs`), MIT-licensed.

## Decision
Select **FastAPI** for the MIP REST API.

## Rationale
Seamless alignment with Pydantic v2 schemas shared across providers, analytics, and LangGraph outputs, plus first-class OpenAPI documentation for Podlisto and external integrators.

## Consequences
- **Positive:** Strong typing, fast request validation, auto-generated `/docs`.
- **Negative:** Long-running tasks must be explicitly offloaded to `mip-worker` rather than executed in request handlers.
