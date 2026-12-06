# Prompt Management & Structured Outputs

- **Document ID:** `MIP-AI-004`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Versioned Prompt Registry

- Prompt templates live in Git under a dedicated prompts directory as versioned YAML/Jinja2 or Markdown templates (`prompt_key` + semantic version, e.g., `topic_explanation.v1`).
- At startup or workflow execution, active templates are synced to the `prompt_versions` table with a `sha256_hash` so every `ai_executions` and `research_reports` record knows the exact prompt text that produced it.

---

## 2. Strict Structured Output Contracts

- LLM calls request JSON/structured output validated immediately against **Pydantic v2** schemas (e.g., `TopicExplanationOutput`):
  - `executive_summary: str` (max length bounded)
  - `key_drivers: list[GroundedClaim]` (each claim requires `statement` + `cited_evidence_ids: list[str]`)
  - `product_opportunities: list[ProductAngle]`
  - `risks_and_unknowns: list[str]` (must explicitly acknowledge `"competition": "UNKNOWN"` if missing)
- **Validation Retry Loop:** If Pydantic parsing or citation verification fails, the deterministic guard feeds the exact validation error back to the LLM for up to `2` retries before falling back to deterministic report mode.
