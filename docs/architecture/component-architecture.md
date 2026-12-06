# Component Architecture

- **Document ID:** `MIP-ARCH-004`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Internal Python Package Structure

```mermaid
flowchart TB
    subgraph api_layer["API & Presentation Boundary"]
        api_mod["api (FastAPI Routers, Auth, Schemas)"]
        dash_mod["dashboard (Streamlit Pages & API Client)"]
    end

    subgraph domain_core["Core Domain & Processing Modules"]
        prov_mod["providers (BaseProvider, Registry, Public/Optional/MCP)"]
        ingest_mod["ingestion (Job Runner, Rate Limiter, Circuit Breaker)"]
        norm_mod["normalisation (UTC Normaliser, Deduplication, Quality Gates)"]
        analytics_mod["analytics (Trend Classification, STL Seasonality, Forecasting)"]
        opp_mod["opportunity (Deterministic Scoring Engine & Explainability)"]
        sem_mod["semantic (Embeddings, pgvector Clustering, Relationships)"]
    end

    subgraph ai_layer["Generative AI & Reporting Modules"]
        ai_mod["ai_workflows (LangGraph 11-Node Research Graph)"]
        llm_mod["models_llm (BaseLLMClient, Gemini, OpenAI, Prompt Registry)"]
        rep_mod["reports (Markdown / JSON Report Builder)"]
    end

    subgraph infra_layer["Shared Infrastructure"]
        sched_mod["scheduler (Cron & Interval Job Dispatcher)"]
        store_mod["storage (SQLAlchemy Models, Repositories, Alembic)"]
        obs_mod["observability (Structured Logging, Redaction, Audit)"]
    end

    dash_mod --> api_mod
    api_mod --> store_mod
    api_mod --> opp_mod
    api_mod --> analytics_mod

    sched_mod --> ingest_mod
    ingest_mod --> prov_mod
    ingest_mod --> norm_mod
    norm_mod --> store_mod

    analytics_mod --> store_mod
    opp_mod --> analytics_mod
    opp_mod --> sem_mod
    sem_mod --> store_mod

    ai_mod --> analytics_mod
    ai_mod --> opp_mod
    ai_mod --> sem_mod
    ai_mod --> llm_mod
    ai_mod --> rep_mod
    rep_mod --> store_mod
```

---

## 2. Dependency Rules & Boundaries

1. **Acyclic Dependencies:** Lower layers (`storage`, `observability`) never import domain or API modules.
2. **UI Isolation:** `dashboard` imports **only** HTTP client wrappers targeting `api`; it never imports `storage`, `analytics`, or `providers`.
3. **Deterministic Core Independence:** `analytics`, `opportunity`, and `normalisation` have **zero dependency** on `ai_workflows` or `models_llm`. MIP remains 100% functional when AI modules are disabled.
4. **Provider Isolation:** `providers` adapters only depend on shared contracts and HTTP/rate-limit utilities; they never access `storage` directly (the `ingestion` pipeline persists their outputs).
