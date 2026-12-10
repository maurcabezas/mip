# Assumptions, Constraints & Open Decisions

- **Document ID:** `MIP-PRJ-004`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Assumptions Register

| ID | Assumption | Impact if Invalid |
| :--- | :--- | :--- |
| **ASM-001** | Target self-hosted/local machines have Docker Compose v2 and `>= 4–8 GB` RAM available. | Would require disabling local `sentence-transformers` in favor of cloud embeddings. |
| **ASM-002** | Initial user concurrency is low (`1–10` users), making a modular monolith + single PostgreSQL node sufficient. | Higher concurrency would require read replicas or dedicated task brokers (Redis). |
| **ASM-003** | Wikimedia Pageviews REST API remains public under CC0 1.0 with compliant `User-Agent` headers. | Would shift default online demo signal to Public RSS + bundled sample datasets. |
| **ASM-004** | Users without paid APIs are willing to export Google Trends CSVs manually when Alpha API access is unavailable. | Limits automated Google Trends ingestion until Alpha access is granted. |

---

## 2. Architectural Constraints

- **CON-001:** MIP must operate 100% locally with `$0` external API spend.
- **CON-002:** Etsy, EverBee, and MCP integrations must remain strictly optional.
- **CON-003:** Private LAN IP addresses (e.g., `<LAN_IP>`) must never be hardcoded in source or Compose defaults.
- **CON-004:** Missing competition data must remain `UNKNOWN` (`null`), never treated as low competition.
- **CON-005:** No reliable `Seasonal` classification may be assigned with `< 24 months` of data.

---

## 3. Phase 0 Review Decision Log

| ID | Original Question | Decision | Status | Rationale & Consequences |
| :--- | :--- | :--- | :--- | :--- |
| **OPEN-001** | **Default Local Embedding Model:** Which local model should serve as default when embeddings are enabled? | Approved **`intfloat/multilingual-e5-small`** (384d, MIT, ~90–100 languages) with `"query: "`/`"passage: "` prefixes as default, keeping embeddings **optional** (`MIP_EMBEDDING_PROVIDER=none` / lexical-only mode supported) and `BAAI/bge-small-en-v1.5` / `all-MiniLM-L6-v2` as 384d English-only alternatives. | **Closed — Approved (Phase 0)** ([ADR-010](../decisions/ADR-010-model-provider-abstraction.md)) | Supports MIP's multi-market/multilingual vision without breaking 384d schema compatibility; ~500–700 MB CPU RAM when enabled, `$0` RAM when disabled. |
| **OPEN-002** | **Background Job Queue (Phase 2):** PostgreSQL `FOR UPDATE SKIP LOCKED` vs adding Redis? | Use **PostgreSQL `FOR UPDATE SKIP LOCKED`** (`background_jobs` table). Do **not** introduce Redis unless a documented technical requirement justifies it. | **Approved (Phase 0 Review)** ([ADR-012](../decisions/ADR-012-postgresql-job-queue.md)) | Eliminates a 5th core container, preserves ACID enqueueing with domain data, and handles single-node concurrency cleanly. |
| **OPEN-003** | **LAN Authentication:** How should localhost vs LAN authentication work consistently? | **Localhost-only by default** (`MIP_DEPLOYMENT_MODE=localhost`, `MIP_AUTH_MODE=none`); any LAN exposure requires auth (`token` or `reverse_proxy`) enforced consistently across FastAPI (`Bearer`) and Streamlit (session login or proxy auth). | **Approved (Phase 0 Review)** ([ADR-013](../decisions/ADR-013-lan-authentication-model.md)) | Fail-fast startup guard prevents accidental unauthenticated LAN exposure even behind a host reverse proxy. |
| **OPEN-004** | **Architecture & Licensing:** Approve ADRs and Apache-2.0 licence? | **Apache-2.0** approved for MIP (subject to documented third-party dependency licence notices); **n8n** kept strictly optional under `--profile automation` (SUL); `ADR-001`..`ADR-013` approved. | **Closed — Approved (Phase 0)** ([ADR-011](../decisions/ADR-011-open-source-license.md)) | Preserves OSI-compliant permissive core while isolating `n8n` (SUL) and documenting `psycopg` v3 (LGPL-3.0-only). |
| **OPEN-005** | **Gemini API & Cloud AI:** Mandatory keys & subscription distinction? | Gemini is the preferred optional cloud LLM; **no API key is mandatory**; local deterministic functionality remains 100% available without cloud AI; document that consumer Gemini subscriptions do **not** include Gemini Developer API access. | **Approved (Phase 0 Review)** ([ADR-010](../decisions/ADR-010-model-provider-abstraction.md)) | Prevents user confusion between Google One AI Pro / Gemini Advanced and Google AI Studio API keys / Cloud Billing. |

---

## 4. Phase 0 Exit Verification

1. **All Phase 0 Decisions Approved:** `OPEN-001` through `OPEN-005` and `ADR-001` through `ADR-013` are approved (with `ADR-011` subject to the documented third-party dependency licence notices).
2. **Server-Side Git Parity — Closed / Verified:** Confirmed that the Linux deployment host checkout and the local development workstation mount point to the same repository (`https://github.com/maurcabezas/mip`), branch (`docs/phase-0-architecture`), and HEAD (`eb03870ca252e147891da7e27fff98debdcfe2f915c45f455f91a6b181699b40`).
3. **Preserved Assumptions & Constraints:** `ASM-001`..`ASM-004` and `CON-001`..`CON-005` remain active engineering assumptions and constraints entering Phase 1.
