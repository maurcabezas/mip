# LangGraph Stateful Research Workflows

- **Document ID:** `MIP-AI-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Runtime & Licensing Model

- MIP uses **`langgraph`** and **`langgraph-checkpoint-postgres`** (both **MIT-licensed**) embedded directly inside the `mip-worker` container (see [ADR-005](../decisions/ADR-005-langgraph-research-workflows.md)).
- MIP explicitly **does not** use the source-available `langgraph-api` / LangGraph Platform server (Elastic License 2.0).

---

## 2. Eleven-Node Research Workflow Graph

```mermaid
flowchart TD
    n1["1. Load Topic (Deterministic)"]
    n2["2. Retrieve Evidence (Deterministic)"]
    n3["3. Retrieve Semantic Relationships (Deterministic)"]
    n4["4. Validate Data Quality (Deterministic)"]
    n5["5. Analyse Trends (Deterministic Python)"]
    n6["6. Analyse Seasonality (Deterministic STL)"]
    n7["7. Calculate Opportunity Score (Deterministic Formula)"]
    n8["8. Generate Explanation (LLM Node)"]
    n9["9. Validate Output & Citations (Deterministic Guard)"]
    n10["10. Human Review Gate (HITL Interrupt)"]
    n11["11. Generate Report (Deterministic Assembler)"]

    n1 --> n2 --> n3 --> n4 --> n5 --> n6 --> n7
    n7 -->|"AI enabled & quality OK"| n8
    n7 -->|"AI disabled / degraded"| n11
    n8 --> n9
    n9 -->|"Invalid (retry <= 2)"| n8
    n9 -->|"Valid"| n10
    n10 -->|"Approved"| n11
    n10 -->|"Revision requested"| n8
```

---

## 3. Node Specifications, State & Checkpointing

- **Typed State (`ResearchGraphState`):** `TypedDict` / Pydantic state holding `topic_id`, `market_id`, `evidence_ids`, `semantic_edges`, `quality_report`, `trend_result`, `seasonal_result`, `opportunity_score`, `llm_explanation`, `validation_errors`, `retry_count`, `human_decision`, and `report_id`.
- **Checkpointing:** Every node transition persists state to PostgreSQL via `PostgresSaver` keyed by `thread_id` (`workflow_executions.thread_id`), enabling crash recovery and asynchronous HITL `interrupt()` / `Command(resume=...)` across worker restarts.
- **Retry & Timeout Policies:** LLM Node 8 enforces a `30s` request timeout, max `2` schema/citation validation retries, and falls back gracefully to deterministic-only report assembly (Node 11) if the LLM provider is unreachable or budget-exhausted.
