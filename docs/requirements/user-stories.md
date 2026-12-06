# User Personas, Journeys & Stories

- **Document ID:** `MIP-REQ-004`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. User Personas

### Persona 1: Individual Local User ("Alex — Independent POD & Niche Researcher")
- **Profile:** Solo creator or e-commerce seller running MIP on a laptop (`localhost`) via Docker Desktop.
- **Goals:** Discover evergreen and seasonal niches, validate whether a trend is emerging or a temporary spike, and export evidence-backed reports without paying monthly SaaS subscriptions.
- **Constraints:** No paid API keys initially; wants a fast `git clone` -> `docker compose up` experience with sample data and public sources (Wikimedia, RSS, manual Google Trends CSVs).

### Persona 2: Self-Hosted Operator ("Elena — Home-Lab / Small Team Operator")
- **Profile:** Technical user deploying MIP on a dedicated LAN server (e.g., an Ubuntu/Debian Docker host on a private subnet) for continuous scheduled collection and team dashboard access.
- **Goals:** Automated daily/weekly data ingestion, reliable backups, optional Gemini API synthesis with strict budget caps, and secure LAN access without exposing PostgreSQL to the network.
- **Constraints:** Limited server RAM/CPU (e.g., 8–16 GB RAM), requires health checks, clear `.env` configuration, and optional n8n webhook notifications.

### Persona 3: Developer Extending MIP ("Marcus — Open-Source Contributor / Data Engineer")
- **Profile:** Python developer extending MIP with new public data providers, custom domain taxonomies (e.g., fashion or digital products), or new deterministic scoring profiles.
- **Goals:** Clean, well-typed modular codebase, clear `BaseProvider` contracts, reproducible local test suite without live API keys, and thorough ADRs explaining architectural boundaries.
- **Constraints:** Needs fast `pytest` feedback loops, `ruff`/`mypy` compliance, and clear extension points.

### Persona 4: Optional Integration Provider Developer ("Priya — Commercial / MCP Integrator")
- **Profile:** Developer connecting an optional paid or authenticated data source (Etsy Open API v3, Pinterest API v5, EverBee Research MCP) or integrating an external downstream consumer like Podlisto via MIP's REST API.
- **Goals:** Plug in OAuth/API credentials safely via environment/secrets configuration, map external metrics into MIP's normalised schema with full provenance, and query MIP's `/api/v1` endpoints reliably.
- **Constraints:** Must respect upstream rate limits, terms of service, and graceful degradation when quotas are exhausted.

---

## 2. End-to-End User Journeys

### Journey 1: Clone Repository to Automated Market Intelligence Report (Local-First)
1. **Clone & Configure:** User clones `https://github.com/maurcabezas/mip`, copies `.env.example` to `.env`, and leaves optional paid API keys blank.
2. **Bootstrap Stack:** User runs `docker compose up -d`. PostgreSQL + `pgvector` initializes, Alembic runs migrations, and the worker seeds the bundled POD/e-commerce sample dataset.
3. **Public & Manual Ingestion:** User opens the Streamlit dashboard (`http://localhost:8501`), enables Wikimedia Pageviews and public RSS feeds, and optionally uploads a Google Trends CSV export.
4. **Deterministic Analysis:** Worker normalises observations in UTC, runs semantic clustering (using local `sentence-transformers`), classifies trends (`Evergreen`, `Seasonal`, `Emerging`, etc.), and computes deterministic Opportunity Scores (marking missing competition as `UNKNOWN`).
5. **Report Generation:** User clicks "Generate Research Report" for a topic cluster (e.g., *Botanical Wall Art*). If a Gemini API key is configured, LangGraph synthesises a grounded narrative and pauses at the Human Review gate; otherwise, MIP produces a complete deterministic Markdown/JSON report with full charts, tables, and provenance.

### Journey 2: Self-Hosted LAN Deployment with Scheduled Automation
1. Operator provisions a Linux server on the LAN, configures `.env` with `MIP_BIND_HOST` / `MIP_PUBLIC_URL` (e.g., parameterized LAN address) and `MIP_API_AUTH_TOKEN`, and places a TLS reverse proxy in front of the API and Dashboard.
2. Operator enables scheduled collection in the worker and optionally starts `--profile automation` to connect n8n to MIP's REST API webhooks for weekly digest notifications.

### Journey 3: Adding a New Data Provider Plugin
1. Contributor implements a new class inheriting `BaseProvider`, declares `ProviderCapabilities`, rate limits, and `normalise()` mapping, and registers it via entry points.
2. Contributor writes contract and unit tests using recorded HTTP fixtures and runs `pytest`, `ruff`, and `mypy` locally before opening a PR.

---

## 3. Core User Stories

| Story ID | Persona | User Story | Mapped FRs |
| :--- | :--- | :--- | :--- |
| **US-001** | Local User | As a local user, I want to run MIP with Docker Compose and bundled sample data so I can evaluate trend analytics without paid APIs. | `FR-015`, `FR-020` |
| **US-002** | Local User | As a local user, I want to upload Google Trends CSV exports so I can analyse search interest without unofficial scraping. | `FR-003`, `FR-020` |
| **US-003** | Local User | As a researcher, I want semantically similar keywords grouped automatically so I don't analyse fragmented synonyms separately. | `FR-006`, `FR-007` |
| **US-004** | Local User | As a researcher, I want seasonal topics distinguished from one-off spikes so I don't invest in false seasonality. | `FR-008`, `FR-009` |
| **US-005** | Local User | As a researcher, I want missing competition data shown as `UNKNOWN` so I am never misled into thinking an unmeasured niche has low competition. | `FR-012` |
| **US-006** | Self-Hosted Operator | As an operator, I want scheduled background collection with health monitoring so my intelligence stays current without manual runs. | `FR-002`, `FR-017`, `FR-018` |
| **US-007** | Self-Hosted Operator | As an operator, I want PostgreSQL isolated from the LAN and API endpoints protected by auth so my data stays secure. | `FR-016`, `NFR-004` |
| **US-008** | Contributor | As a developer, I want a clean `BaseProvider` interface so I can add a new public data source in a single modular package. | `FR-001`, `FR-019` |
| **US-009** | Integrator | As a Podlisto/external consumer, I want a versioned REST API returning opportunity scores and evidence IDs so I can integrate MIP cleanly. | `FR-016` |
| **US-010** | Local User | As a researcher, I want to review and approve AI-generated report sections before export so hallucinations or weak claims are caught. | `FR-013`, `FR-014` |
