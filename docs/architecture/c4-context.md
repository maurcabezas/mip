# C4 Level 1 — System Context Diagram

- **Document ID:** `MIP-ARCH-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. System Context Diagram

```mermaid
flowchart TB
    user["Market Researcher / Local User"]
    operator["Self-Hosted Operator"]
    podlisto["External Consumer (e.g., Podlisto)"]

    mip["MIP — Market Intelligence Platform"]

    public_sources["Core Public Data Sources (Wikimedia, RSS, Google Trends CSV / Alpha API)"]
    optional_apis["Optional Marketplace & Social APIs (Etsy v3, Pinterest v5, Reddit, Amazon Creators)"]
    optional_mcp["Optional External MCP Servers (e.g., EverBee Research MCP)"]
    llm_providers["Optional LLM Providers (Google Gemini API, OpenAI API)"]
    n8n_ext["Optional Automation (n8n Profile)"]

    user -->|"Explores trends, uploads CSVs, reviews reports (HTTP)"| mip
    operator -->|"Configures providers, schedules, and backups"| mip
    podlisto -->|"Queries intelligence & scores (REST API v1)"| mip

    mip -->|"Fetches public signals (HTTPS)"| public_sources
    mip -.->|"Optional authenticated polling (HTTPS)"| optional_apis
    mip -.->|"Optional Streamable HTTP MCP"| optional_mcp
    mip -.->|"Optional grounded synthesis (HTTPS)"| llm_providers
    n8n_ext -.->|"Optional webhook / REST triggers"| mip
```

---

## 2. Architectural Explanation

- **System Boundary:** MIP is a self-contained platform. All dashed lines (`-.->`) represent **strictly optional** external integrations. A user can run MIP with zero optional APIs, zero MCP servers, zero LLM keys, and zero n8n containers.
- **Primary Users:**
  - *Market Researcher / Local User* interacts via the Streamlit Dashboard or REST API to inspect trends, upload manual Google Trends CSVs, and approve research reports.
  - *Self-Hosted Operator* manages `.env` configuration, Docker Compose profiles, and PostgreSQL backups.
- **Downstream Consumers:** External systems such as Podlisto consume MIP outputs solely through versioned REST API endpoints (`/api/v1`), preserving complete architectural independence.
- **External Data & AI Boundary:** All outbound calls to public sources, optional APIs, MCP servers, and LLMs originate from the backend Worker, subject to rate limiting, circuit breakers, and SSRF validation.
