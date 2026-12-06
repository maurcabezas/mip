# Data Provider & Plugin Contracts

- **Document ID:** `MIP-DATA-004`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Common Provider Abstraction

All data sources implement a shared Python interface (`BaseProvider`) so MIP never couples core analytics to Etsy, EverBee, or any single vendor (see [ADR-007](../decisions/ADR-007-provider-plugin-abstraction.md)).

### 1.1 Interface Contract
- **`ProviderCapabilities`:** Declares `supports_historical`, `supports_geo`, `metric_scale` (`relative_index` | `absolute_count` | `catalog_count`), `requires_auth`, `tier` (`core_public` | `optional_api` | `optional_mcp` | `manual_import`), and `max_lookback_days`.
- **`ProviderHealth`:** Reports `status` (`healthy`, `degraded`, `unhealthy`, `unconfigured`), `last_success_at`, `consecutive_failures`, `rate_limit_remaining`, and `diagnostic_message`.
- **Core Methods:**
  - `validate_config(config) -> ValidationResult`
  - `health_check() -> ProviderHealth`
  - `collect(request: CollectionRequest) -> AsyncIterator[RawObservationRecord]`
  - `normalise(raw: RawObservationRecord) -> list[NormalisedObservationRecord]`
- **Discovery & Registration:** Built-in providers register via an explicit registry; third-party plugins register via `importlib.metadata` entry points (`mip.providers`).
- **Rate Limiting, Retries & Circuit Breaking:** Shared token-bucket limiter + adaptive header inspection (`Retry-After`, `x-ratelimit-remaining`, `x-remaining-today`), exponential backoff with jitter on `429`/`503`, and automatic circuit breaker tripping after configurable consecutive failures.

---

## 2. Provider Tiers

1. **Tier 1 — Core Public-Data Providers:** Zero-cost, no mandatory paid accounts (Wikimedia Pageviews, Public RSS/Atom, Google Trends CSV Import, Bundled Sample Datasets).
2. **Tier 2 — Optional API Integrations:** Disabled by default; require user-supplied credentials/eligibility (Google Trends Official Alpha, Pinterest API v5, Etsy Open API v3, Reddit Data API, Amazon Creators API, Gemini/OpenAI).
3. **Tier 3 — Optional External MCP Integrations:** Disabled by default; connect via Streamable HTTP MCP (e.g., EverBee Research MCP).
4. **Tier 4 — Manual Data Import:** Validated CSV/JSON uploads with file SHA-256 provenance.

---

## 3. Verified Provider Evaluation Matrix

| Provider | Official Access Method | Availability & Auth | Pricing / Free Tier | Historical Depth | Rate Limits (Documented) | Usage Restrictions | Priority | Fallback Strategy |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Trends (Official Alpha)** | Google Trends API (Alpha) | Restricted application-only Alpha (Google Search Central) | Free in Alpha (approval required) | Rolling 5 years (1,800 days), consistent scaling | Alpha quota per approved project | Application-gated; no self-serve key | **Optional / High if approved** | **Manual Google Trends CSV Import** (guaranteed) |
| **Google Trends (Unofficial / CSV)** | Unofficial libs (`pytrends` archived) OR Web UI CSV export | No auth (unofficial) / Manual download (CSV) | Free | Up to 5y (0–100 relative per-query) | Unofficial scraping heavily rate-limited/blocked | Anti-bot blocks; **no prohibited scraping** | **CSV: Must (P1)**; Unofficial: **Not relied upon** | Manual CSV + Wikimedia Pageviews |
| **Wikimedia Pageviews** | REST API v1 (`/metrics/pageviews/...`) | Public, **requires descriptive `User-Agent`** (403 without) | Free, **CC0 1.0** data license | Daily/monthly since July 2015 | ~200 req/min with compliant UA; `<= 3` concurrent | Must honor `429`/`503` + `Retry-After` | **Core Must (P1)** | Local cache + sample dataset |
| **Public RSS / Atom Feeds** | Standard HTTP/HTTPS GET | Public, no auth | Free | Current feed window (accumulates in MIP) | Self-throttled (`ETag`/`Last-Modified`) | Respect publisher ToS; SSRF URL validation | **Core Must (P1)** | Skip failing feed; continue others |
| **Pinterest API v5** | REST API v5 (`/v5/trends/...`, `/v5/pins`) | Verified Business acct + OAuth 2.0 | Free API | Limited to API endpoints | Trial: 1,000 req/day app-wide; Standard (video review): `trends_read` 60 req/min | Trial pins are sandbox-only | **Optional (P3)** | Wikimedia + Google Trends CSV |
| **Etsy Open API v3** | REST API v3 | `x-api-key` + OAuth 2.0 PKCE (private/write) | Free developer key | Current listings/shop state | Sliding 24h window: ~10 QPS / 10,000 QPD default | **Never mandatory**; Etsy Insights not required | **Optional (P3)** | Competition remains `UNKNOWN` |
| **Amazon Creators API** | Creators API (replaces deprecated PA-API 5.0) | OAuth 2.0 (`Credential ID` + `Secret`) | Free if eligible | Current catalog | ~1 req/s, 8,640 req/day baseline | **Strict:** Approved Associates + **>=10 qualifying sales / 30 days** | **Optional Low (P4)** | Competition remains `UNKNOWN` |
| **Reddit Data API** | OAuth 2.0 Data API | OAuth client credentials | Free tier (non-commercial) / Paid contract (`~$0.24/1k`) | Recent posts/comments | 100 QPM per client ID | **Free tier strictly non-commercial** (Responsible Builder Policy) | **Optional (P3)** | Public RSS feeds / Wikimedia |
| **Google Gemini API** | Gemini REST / SDK | API Key (Google AI Studio; **separate from consumer Gemini Advanced subscription**) | Free tier (`$0`, e.g., `gemini-embedding-001`: 100 RPM, 30k TPM, 1k RPD) / Paid Tier 1+ (Cloud Billing) | N/A (Inference) | Dynamic per project | **No API key mandatory**; Free tier inputs may be used for Google training; Tier 1+ private | **Preferred Cloud LLM (P2, Optional)** | Deterministic reports without AI; OpenAI |
| **OpenAI API** | OpenAI REST / SDK | API Key | Pay-as-you-go (`text-embedding-3-small`: `$0.02/1M` tokens) | N/A (Inference) | Tier-based RPM/TPM | Commercial API non-training policy | **Optional LLM (P3)** | Gemini or Deterministic-only mode |
| **EverBee Research MCP** | Streamable HTTP (`https://research-mcp.everbee.com/mcp`) | Paid EverBee Growth/Business account + MCP auth | Paid subscription | EverBee platform data | Plan-dependent | **Strictly optional**; never mandatory | **Optional MCP (P4)** | Core public providers + `UNKNOWN` competition |
| **Generic MCP Servers** | Streamable HTTP / stdio MCP | Server-dependent | Varies | Varies | Server-dependent | Untrusted external input sanitization | **Optional MCP (P4)** | Core public providers |
