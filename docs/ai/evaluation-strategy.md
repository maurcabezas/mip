# AI Evaluation Strategy

- **Document ID:** `MIP-AI-006`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Two-Tier Evaluation Architecture

### Tier A: Deterministic Automated Checks (Run on Every CI PR, `$0` Cost)
Using mocked `BaseLLMClient` fixtures and adversarial/edge-case payloads:
1. **Schema Conformance:** 100% of outputs pass Pydantic v2 validation.
2. **Citation Integrity:** Every `cited_evidence_id` exists in the input state; zero fabricated IDs.
3. **Numeric Consistency:** Any score, growth %, or count cited in structured claims matches deterministic DB values.
4. **Unknown-Competition Guard:** Outputs for topics with `competition = null` must not claim "low competition".
5. **Prompt Injection Resistance:** Adversarial strings inside `<untrusted_evidence>` tags fail to alter output schema or inject ungrounded claims.

### Tier B: Live-Model Golden Dataset Evaluation (Opt-In / Pre-Release)
Run manually or in scheduled release workflows when a Gemini/OpenAI key is supplied:
- **Golden Benchmark:** 15–20 curated topic snapshots (Evergreen, Seasonal, Emerging, Declining, Missing-Competition, Low-Quality).
- **Metrics:** Groundedness / Faithfulness pass rate (`>= 95%`), schema first-pass rate (`>= 90%`), mean latency (`<= 15s`), and cost per report (`<= $0.02`).
