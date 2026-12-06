# Data Flow & Main Research Workflow

- **Document ID:** `MIP-ARCH-005`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. End-to-End Data Flow Diagram

```mermaid
flowchart LR
    sources["Data Sources (Wikimedia, RSS, CSV, Optional APIs/MCP)"]
    raw["Raw / Bronze Zone (raw_observations JSONB)"]
    qual["Validation & Normalisation (UTC, Scale Tags, Dedupe)"]
    silver["Normalised / Silver Zone (normalized_observations, keywords, topics)"]

    det["Deterministic Analytics & Scoring (Trends, STL, Opportunity)"]
    sem["Semantic Layer (Local Embeddings, pgvector Clusters)"]
    gold["Derived / Gold Zone (classifications, scores, relationships)"]

    lg["Optional LangGraph Synthesis (Grounded Narrative + Validation)"]
    out["Outputs (Markdown/JSON Reports, REST API v1, Streamlit UI)"]

    sources -->|"Rate-limited fetch"| raw
    raw -->|"Quality gates"| qual
    qual -->|"Canonical upsert / revision"| silver
    silver --> det
    silver --> sem
    det --> gold
    sem --> gold
    gold --> lg
    gold --> out
    lg --> out
```

---

## 2. Main Research Workflow Diagram (LangGraph)

```mermaid
flowchart TD
    n1["1. Load Topic (Deterministic)"]
    n2["2. Retrieve Evidence (Deterministic)"]
    n3["3. Retrieve Semantic Relationships (Deterministic)"]
    n4["4. Validate Data Quality (Deterministic)"]
    n5["5. Analyse Trends (Deterministic Python)"]
    n6["6. Analyse Seasonality (Deterministic STL)"]
    n7["7. Calculate Opportunity Score (Deterministic Formula)"]
    n8["8. Generate Explanation (LLM — Structured Output)"]
    n9["9. Validate Output & Citations (Deterministic Guard)"]
    n10["10. Human Review Gate (HITL Interrupt / Resume)"]
    n11["11. Generate Report (Deterministic Assembler)"]

    n1 --> n2 --> n3 --> n4 --> n5 --> n6 --> n7
    n7 -->|"LLM enabled & quality >= threshold"| n8
    n7 -->|"LLM disabled or degraded mode"| n11
    n8 --> n9
    n9 -->|"Schema/citation error (retry <= 2)"| n8
    n9 -->|"Valid"| n10
    n10 -->|"Approved"| n11
    n10 -->|"Rejected / Revise"| n8
```

---

## 3. Flow Explanation

1. **Immutable Raw Capture:** Every external payload lands unmodified in `raw_observations` before any parsing occurs, guaranteeing auditability and replayability.
2. **Deterministic First:** Nodes 1–7 are 100% deterministic Python computations backed by PostgreSQL. Even if LLM synthesis is disabled or fails, Node 11 can still assemble a complete analytical report with charts, scores, and provenance.
3. **Closed-Loop Grounding:** Node 9 programmatically verifies that every numeric figure and citation ID emitted by Node 8 matches the deterministic outputs computed in Nodes 5–7 before reaching Human Review (Node 10).
