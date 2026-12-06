# Model Strategy & Provider Abstraction

- **Document ID:** `MIP-AI-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Provider-Agnostic Abstraction

MIP defines `BaseLLMClient` and `BaseEmbeddingClient` interfaces in `models_llm` so model providers can be swapped via configuration without altering LangGraph workflows or semantic pipelines (see [ADR-010](../decisions/ADR-010-model-provider-abstraction.md)).

```python
# Conceptual Phase 0 Contract (not production code)
# BaseLLMClient.generate_structured(prompt, schema: type[T], config) -> LLMResponse[T]
```

---

## 2. Supported & Planned Providers

| Provider | Role | Pricing & Limits | Privacy & Operational Caveats |
| :--- | :--- | :--- | :--- |
| **Google Gemini API** | **Preferred initial cloud LLM** (and optional cloud embeddings) | Free tier (`$0`, e.g., `gemini-embedding-001`: ~100 RPM, 30k TPM, 1k RPD per project) or Paid Tier 1+ | **Critical Privacy Caveat:** On the Free Tier, Google may use inputs/outputs to train and improve products. Operators handling proprietary research must enable Paid Tier 1+. |
| **OpenAI API** | **Optional alternative LLM & embeddings** | Pay-as-you-go (`text-embedding-3-small`: `$0.02 / 1M` input tokens, 1,536 dims) | Commercial API non-training policy by default. |
| **Local `sentence-transformers` (`intfloat/multilingual-e5-small`)** | **Optional default offline embedding provider** | `$0` (runs on CPU inside `mip-worker`; disable with `none`) | Zero external network calls; 100% private; MIT-licensed; ~90–100 languages. |
| **Future Local LLM (Ollama / vLLM)** | **Planned extension** | `$0` (hardware-bound) | Pluggable via `BaseLLMClient` for air-gapped deployments. |

### 2.1 Gemini Subscriptions vs. Gemini Developer API Access

> [!IMPORTANT]
> **No API key is mandatory.** All core ingestion, deterministic analytics, opportunity scoring, dashboard views, and deterministic reports work completely locally without cloud AI.

When operators choose to enable cloud AI with Gemini, **consumer subscriptions and developer API access are completely separate products**:
- **Consumer Subscriptions (Google One AI Pro / Gemini Advanced / Google Workspace):** Cover the Gemini web/mobile chat apps and Workspace integrations only. They **do NOT include Gemini Developer API keys or API token quotas**.
- **Gemini Developer API (Google AI Studio / Google Cloud Billing):** Requires generating a separate API key in Google AI Studio. Supports a **Free Tier** (`$0`, rate-limited, where Google may use inputs/outputs for product improvement) and a **Paid Tier 1+** (pay-as-you-go per-token billing via a linked Google Cloud Billing account, higher rate limits, and non-training data privacy).

---

## 3. Token Tracking, Versioning & Cost Governance

- Every LLM invocation writes a row to `ai_executions` recording `model_config_id`, `prompt_version_id`, `input_tokens`, `output_tokens`, `estimated_cost_usd`, and `latency_ms`.
- **Budget Guardrails:** Configurable `MIP_LLM_MAX_TOKENS_PER_RUN` and `MIP_LLM_DAILY_BUDGET_USD` prevent runaway loops. When a budget cap is reached, workflows degrade gracefully to deterministic-only reports.
