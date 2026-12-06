# Risk Register

- **Document ID:** `MIP-PRJ-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

| Risk ID | Risk Description | Prob. | Impact | Rating | Mitigation & Fallback Strategy |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **RISK-001** | **Google Trends Official API Availability:** API is in restricted, application-only Alpha; MIP users may not receive approval. | High | High | **Critical** | Never depend on Alpha approval; treat **Manual Google Trends CSV Import** + Wikimedia Pageviews as guaranteed Phase 2–3 core workflows. |
| **RISK-002** | **Unofficial Provider Fragility:** Unofficial Google Trends libraries (`pytrends` archived) break due to anti-bot challenges. | High | Medium | **High** | Do not rely on unofficial scraping; prohibit anti-bot bypasses; use official APIs or user-exported CSVs. |
| **RISK-003** | **API Rate Limits:** Upstream `429` throttling on Wikimedia, Etsy, Pinterest, or Gemini Free Tier. | High | Medium | **High** | Token-bucket rate limiter, `Retry-After` exponential backoff, response-header quota tracking, and circuit breakers. |
| **RISK-004** | **Provider Licence Restrictions:** Reddit Free Tier prohibits commercial use; Wikimedia text vs CC0 metrics distinction. | Medium | High | **High** | Explicitly tag provider ToS/licence metadata; restrict Reddit to optional opt-in with commercial-use warning. |
| **RISK-005** | **Etsy Access Restrictions:** OAuth/PKCE approval or Etsy Marketplace Insights restrictions. | Medium | Medium | **Medium** | Etsy is strictly optional (Phase 8); competition remains `UNKNOWN` without it. |
| **RISK-006** | **Pinterest API Access:** Production Standard tier requires video review; Trial tier capped at 1,000 req/day. | Medium | Medium | **Medium** | Optional Phase 8 provider; support Trial tier gracefully with low-volume budgets. |
| **RISK-007** | **Amazon API Eligibility:** Creators API requires approved Associates + rolling `>= 10` sales/30 days. | High | Low | **Medium** | Deprioritized to Phase 8 low-priority optional; zero impact on core platform. |
| **RISK-008** | **Reddit Access Requirements:** Responsible Builder Policy restricts new free-tier OAuth approvals. | High | Low | **Medium** | Optional Phase 8; Public RSS feeds cover community/news signals at `$0`. |
| **RISK-009** | **LLM Costs, Free-Tier Privacy & Subscription Confusion:** Unbounded retries, free-tier Gemini data logging, or users expecting Gemini Advanced subscriptions to grant API access. | Medium | Medium | **Medium** | Hard per-run/daily token & USD caps, deterministic fallback mode, explicit docs distinguishing consumer subscriptions from Gemini Developer API keys & Tier 1+ privacy. |
| **RISK-010** | **Historical Data Availability:** Newly tracked topics lack 24+ months of data for seasonal analysis. | High | Medium | **High** | Enforce `< 24m` guardrail (forbid reliable `Seasonal` label), support 5y CSV/Wikimedia backfills, surface `INSUFFICIENT`/`LOW` confidence. |
| **RISK-011** | **Search-Index Misinterpretation:** Users mistaking 0–100 Google Trends scores for absolute search volume. | Medium | High | **High** | Tag `metric_scale = 'relative_index'` in DB, API, and UI disclaimers; forbid cross-query raw averaging. |
| **RISK-012** | **Forecast Uncertainty:** Over-reliance on point forecasts in volatile markets. | Medium | Medium | **Medium** | Always emit 80%/95% prediction intervals and separate statistical forecasts from historical observations. |
| **RISK-013** | **Data Quality & Upstream Revisions:** Gaps, outliers, or silent historical corrections by providers. | Medium | High | **High** | Pre-analytics quality gates, `data_quality_records`, and explicit `revision_seq` / `supersedes_id` tracking. |
| **RISK-014** | **Semantic False Positives:** Embedding similarity merging unrelated homonyms (e.g., `botanical gin` vs `botanical poster`). | Medium | Medium | **Medium** | Hybrid matching (entity/category guardrails + cosine threshold `>= 0.78` + HDBSCAN outlier rejection). |
| **RISK-015** | **AI Hallucinations & Prompt Injection:** LLM inventing numbers/citations or obeying adversarial RSS text. | Medium | High | **High** | `<untrusted_evidence>` delimiters, zero LLM tools, deterministic numeric/citation guard, HITL review gate. |
| **RISK-016** | **Local Server Resources:** RAM exhaustion on 4–8 GB hosts running Postgres + `pgvector` + `intfloat/multilingual-e5-small` (~500–700 MB RAM). | Medium | Medium | **Medium** | Embeddings are optional (`MIP_EMBEDDING_PROVIDER=none`); support quantized ONNX INT8/FP16 or lighter English-only `bge-small-en-v1.5` (~250–350 MB RAM) and bounded batch sizes. |
| **RISK-017** | **Third-Party Licence Compatibility:** Mixing Apache-2.0 with n8n SUL or `psycopg` LGPL-3.0-only. | Low | High | **Medium** | Isolate n8n in `--profile automation`; document `psycopg` dynamic LGPL boundary; run `pip-licenses` in CI. |
| **RISK-018** | **SSRF via User-Configured URLs:** Malicious RSS/MCP URLs probing internal LAN services. | Low | High | **Medium** | DNS-resolved IP blocklist for RFC 1918, loopback, and link-local ranges before outbound HTTP. |
