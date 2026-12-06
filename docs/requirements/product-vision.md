# Product Vision & Principles

- **Document ID:** `MIP-REQ-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Mission Statement

**MIP (Market Intelligence Platform)** is an open-source, local-first, automated market intelligence platform designed to collect, normalise, and synthesise multi-source market signals into reproducible, evidence-backed intelligence.

Users must be able to clone the repository, start the platform locally via Docker Compose, and immediately generate meaningful trend, seasonal, semantic, and opportunity analyses using bundled example datasets and free public data sources—without purchasing paid APIs, maintaining proprietary marketplace accounts, or relying on external SaaS platforms.

---

## 2. Product Vision & Core Capabilities

Modern market research for independent creators, e-commerce operators, and analysts is fragmented across incompatible tools, opaque relative-index dashboards, and paid walled gardens. MIP unifies these signals into a single transparent analytical workspace.

MIP automatically discovers and quantifies:

| Capability | Description |
| :--- | :--- |
| **Emerging Trends** | Early detection of accelerating demand signals before mainstream saturation. |
| **Evergreen Topics** | Identification of stable, year-round baseline demand with low seasonal variance. |
| **Seasonal Trends** | Multi-cycle detection of recurring annual peaks, lead-in windows, and trough periods. |
| **Declining Trends** | Detection of sustained downward trajectories and fading consumer interest. |
| **Related Topics** | Semantic clustering and relationship mapping across synonymous or adjacent phrases. |
| **Market Opportunities** | Transparent, deterministic multi-factor scoring of commercial attractiveness. |
| **Product Opportunities** | Mapping demand topics to product formats, niches, and suitability attributes. |
| **Geographic Differences** | Cross-market demand comparison by country/region and currency/locale context. |
| **Historical Demand Patterns** | Long-horizon longitudinal storage (30 days to 5+ years) preserving original observations and revisions. |
| **Potential Commercial Niches** | Discovery of underserved or high-momentum sub-clusters with documented evidence quality. |

---

## 3. Domain Scope & Independence

### 3.1 Initial Use Case: Print-on-Demand (POD) & E-Commerce Research
MIP's initial reference domain, sample datasets, and taxonomy seeds focus on Print-on-Demand (POD) and independent e-commerce research (e.g., wall art, apparel, mugs, stickers, home decor niches).

### 3.2 Domain-Independent Extensibility
The core platform **must remain domain-independent**. Domain-specific concepts (product categories, seasonal retail calendars, commercial relevance heuristics) are modeled as configurable taxonomies and scoring weight profiles rather than hardcoded business logic. MIP is designed to extend cleanly to:
- Fashion and apparel
- Home decor and interior goods
- Consumer packaged goods
- Digital products and templates
- B2B or content publishing niches

### 3.3 Independence from Podlisto
MIP is a **standalone, independent open-source project**. It has zero runtime, schema, or authentication dependencies on Podlisto. Podlisto (or any other external application) may optionally consume MIP's intelligence outputs solely through MIP's documented versioned REST API (`v1`).

---

## 4. Architectural & Product Principles

All engineering, data, AI, and operational decisions in MIP are governed by the following 17 principles:

1. **Local-First Deployment:** Core functionality runs on a developer's laptop (`localhost`) or self-hosted LAN server with zero cloud lock-in.
2. **Public GitHub Repository:** Developed openly at `https://github.com/maurcabezas/mip` with transparent documentation, ADRs, and issue tracking.
3. **OSI-Approved Open-Source Licence:** MIP is proposed under the **Apache License 2.0** (see [ADR-011](../decisions/ADR-011-open-source-license.md)), clearly separated from optional third-party components with different licences.
4. **No Mandatory Paid APIs:** All core workflows operate using free public data sources, local embeddings, and bundled sample datasets.
5. **No Mandatory Etsy Account:** Etsy Open API v3 is strictly optional; Etsy Marketplace Insights is never a mandatory user workflow.
6. **No Mandatory EverBee Account:** EverBee Research MCP is strictly an optional integration for users who already hold an eligible EverBee subscription.
7. **No Mandatory MCP Integrations:** External Model Context Protocol (MCP) servers are optional enrichment plugins, never prerequisites.
8. **Graceful Degradation:** When optional providers, external APIs, or LLM keys are unavailable or rate-limited, core ingestion, deterministic analytics, and dashboard views continue operating cleanly.
9. **Modular Data Providers:** All data sources implement a unified provider contract with capability declaration, rate limiting, and provenance tracking (see [Provider Contracts](../data/provider-contracts.md)).
10. **Evidence-Based AI Recommendations:** Generative AI explains and synthesises deterministic findings; every claim must trace back to stored observation, cluster, or score IDs.
11. **Reproducible Analytical Calculations:** Trend classifications, seasonal decompositions, and opportunity scores are computed deterministically by versioned Python algorithms—never invented by an LLM.
12. **Complete Data Provenance:** Every normalised observation, semantic relationship, and score records its source provider, collection timestamp, original observation timestamp, and transformation/formula version.
13. **Secure Configuration & Secrets Management:** Secrets live outside version control, are never logged or exposed in reports, and LAN deployments enforce explicit authentication and network boundaries.
14. **Automated Testing:** Unit, integration, contract, and AI-output validation suites run automatically in CI on every pull request.
15. **Lifecycle Management:** Software, data, and AI artifacts follow explicit lifecycle stages from creation through deprecation and retirement (see [Software Lifecycle](../lifecycle/software-lifecycle.md)).
16. **Maintainable Architecture:** A clean modular monolith avoids premature distributed-systems complexity while enforcing strict internal module boundaries.
17. **Portable Docker Deployment:** A single `docker compose up` command brings up the core stack reliably across macOS, Linux, and self-hosted LAN servers.

---

## 5. Related Documents

- [Functional Requirements](./functional-requirements.md)
- [Non-Functional Requirements](./non-functional-requirements.md)
- [User Personas, Journeys & Stories](./user-stories.md)
- [System Overview](../architecture/system-overview.md)
