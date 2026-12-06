# AI Lifecycle Management

- **Document ID:** `MIP-AI-005`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. AI Lifecycle Stages

```mermaid
flowchart LR
    s1["1. Model Selection"]
    s2["2. Prompt Development"]
    s3["3. Offline Evaluation"]
    s4["4. Human Approval"]
    s5["5. Deployment"]
    s6["6. Monitoring"]
    s7["7. Periodic Review"]
    s8["8. Retirement"]

    s1 --> s2 --> s3 --> s4 --> s5 --> s6 --> s7
    s7 -->|"Retire / Replace"| s8
    s7 -->|"Iterate"| s2
```

---

## 2. Stage Gates & Controls

1. **Model Selection:** Evaluate latency, structured-output reliability, cost per 1M tokens, and data-privacy terms (`model_configs`).
2. **Prompt Development:** Author prompt template in Git with explicit untrusted-data delimiters and Pydantic output schema.
3. **Evaluation:** Run deterministic citation/numeric checks and golden-set groundedness tests before merging (`evaluation-strategy.md`).
4. **Approval:** PR review + maintainer sign-off promotes `prompt_versions.is_active = TRUE`.
5. **Deployment & Monitoring:** Track validation failure rate, retry rate, token cost, and human-review rejection rate via `ai_executions` and `research_reports.status`.
6. **Review & Retirement:** Prompts or deprecated external models showing rising rejection rates or upstream deprecation are marked inactive and archived.
