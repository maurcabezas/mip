# Implementation Backlog

- **Document ID:** `MIP-PRJ-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## Phase 1 — Engineering Foundation
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-101` | Initialize `pyproject.toml`, `src/mip/` package layout, `ruff`, `mypy`, `pytest` config | `NFR-005`, `NFR-009` | Must | Phase 0 | `ruff` and `mypy` pass on skeleton package |
| `MIP-102` | Create multi-stage `Dockerfile` and `docker-compose.yml` (`postgres` on `mip_internal`, `worker` on `mip_internal` + `mip_egress`, `api`, `dashboard`) | `NFR-006` | Must | `MIP-101` | `docker compose config` valid; non-root user; `postgres` isolated |
| `MIP-103` | Implement Pydantic Settings config loader + `.env.example` (`MIP_DEPLOYMENT_MODE`, `MIP_AUTH_MODE` fail-fast guard) | `NFR-004` | Must | `MIP-101` | Zero hardcoded IPs; refuses `MIP_AUTH_MODE=none` on LAN |
| `MIP-104` | Implement structured JSON logging with secret redaction & correlation IDs | `NFR-008` | Must | `MIP-101` | Sensitive keys (`*_KEY`, `*_TOKEN`, `*_PASSWORD`) masked in logs |
| `MIP-105` | Set up SQLAlchemy async engine (`asyncpg`), Alembic, and initial core tables | `FR-004`, `NFR-013` | Must | `MIP-102` | `alembic upgrade head` and `downgrade` succeed on `pgvector:pg16` |
| `MIP-106` | Create FastAPI app skeleton with `/health`, `/ready`, `/api/v1/auth/verify`, Bearer auth middleware, LAN `/docs` gating | `FR-016`, `NFR-003` | Must | `MIP-105` | `/health` returns 200; `/api/v1/*` enforces Bearer auth in LAN mode |
| `MIP-107` | Configure GitHub Actions CI (`ruff`, `mypy`, `pytest`, `gitleaks`, `pip-audit`, Docker build) | `NFR-005`, `NFR-009` | Must | `MIP-101` | All CI jobs green on PR |

## Phase 2 — Data Ingestion Foundation
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-201` | Implement `BaseProvider`, `ProviderCapabilities`, `ProviderHealth`, and entry-point registry | `FR-001` | Must | `MIP-105` | Providers discoverable and toggleable via DB/API |
| `MIP-202` | Implement token-bucket rate limiter, `Retry-After` backoff, and circuit breaker | `FR-002`, `NFR-002` | Must | `MIP-201` | Fault-injection tests prove `0%` worker crash on `429`/`503` |
| `MIP-203` | Implement Bronze/Silver ingestion pipeline (`raw_observations` -> `normalized_observations`) | `FR-002`, `FR-003` | Must | `MIP-201` | UTC timestamps, `metric_scale`, and revision deduplication verified |
| `MIP-204` | Implement ingestion quality gates & `data_quality_records` persistence | `NFR-011` | Must | `MIP-203` | Invalid rows quarantined with quality record; valid rows committed |
| `MIP-205` | Build Google Trends CSV importer & curated POD/e-commerce sample dataset seeder | `FR-020`, `NFR-012` | Must | `MIP-203` | Zero-key startup seeds sample topics & accepts GT CSV uploads |
| `MIP-206` | Implement PostgreSQL `FOR UPDATE SKIP LOCKED` `background_jobs` queue, stale-lease reaper, & worker scheduler | `FR-017`, `FR-018` | Must | `MIP-203` | Scheduled/queued jobs run without Redis or n8n; provider health exposed |

## Phase 3 — Initial Public Data Providers
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-301` | Implement Wikimedia Pageviews REST API v1 provider (compliant `User-Agent`, CC0 provenance) | `FR-002`, `FR-005` | Must | `MIP-202` | Daily/monthly series ingested; `<= 3` concurrent requests enforced |
| `MIP-302` | Implement Public RSS/Atom provider with SSRF egress guard and `defusedxml` | `FR-002`, `NFR-004` | Must | `MIP-202` | Private/loopback URLs blocked; `ETag`/`Last-Modified` honored |
| `MIP-303` | Implement Google Trends Official Alpha provider stub (enabled only when Alpha key present) | `FR-001`, `FR-019` | Should | `MIP-202` | Gracefully reports `unconfigured` without Alpha credentials |

## Phase 4 — Trend Analytics & Seasonal Intelligence
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-401` | Implement multi-window metrics (`30d`..`5y`: SMA, EMA, YoY, slope, momentum, CV) | `FR-008`, `FR-010`, `FR-011` | Must | `MIP-203` | Bit-for-bit reproducible outputs (`NFR-010`) |
| `MIP-402` | Implement STL seasonal decomposition, peak/lead-in detection, & 24m cycle guardrail | `FR-009` | Must | `MIP-401` | `< 24m` series never classified `Seasonal` |
| `MIP-403` | Implement CUSUM/MAD anomaly detection & Seasonal Naive / ETS forecasting | `FR-008` | Should | `MIP-402` | Forecasts include 80%/95% prediction intervals |
| `MIP-404` | Implement deterministic Opportunity Scoring engine (`0–100`, `UNKNOWN` competition rule) | `FR-012` | Must | `MIP-401` | Missing competition stays `null`, caps confidence at `MEDIUM` |
| `MIP-405` | Expose `/api/v1/topics/{id}/analytics` and `/score` endpoints | `FR-016` | Must | `MIP-404` | Responses `< 300 ms` p95 with full explainability JSON |

## Phase 5 — Semantic Intelligence
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-501` | Implement optional `BaseEmbeddingClient` (`intfloat/multilingual-e5-small` with `"query: "`/`"passage: "` prefixes + `none` mode) & `pgvector` HNSW | `FR-007`, `NFR-012` | Must | `MIP-105` | Offline `$0` multilingual embeddings; top-20 query `< 100 ms`; `none` mode works |
| `MIP-502` | Implement HDBSCAN/agglomerative semantic clustering & hybrid matching pipeline | `FR-006`, `FR-007` | Must | `MIP-501` | Botanical wall-art test phrases cluster coherently |
| `MIP-503` | Implement entity extraction & `semantic_relationships` builder with evidence/confidence | `FR-007` | Should | `MIP-502` | All edges store `confidence` and `evidence_json` |

## Phase 6 — Generative AI & LangGraph
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-601` | Implement `BaseLLMClient`, Gemini adapter, OpenAI optional adapter, & `ai_executions` cost logger | `FR-013`, `NFR-012` | Should | `MIP-105` | Budget caps enforced; `$0` mocked CI tests pass |
| `MIP-602` | Implement versioned prompt registry (`prompt_versions`) & Pydantic v2 output schemas | `FR-013` | Should | `MIP-601` | Prompt hashes synced to DB |
| `MIP-603` | Implement 11-node LangGraph workflow with `PostgresSaver`, citation/numeric guard, & HITL gate | `FR-013`, `FR-014` | Should | `MIP-405`, `MIP-503`, `MIP-602` | Resumes after worker restart; rejects fabricated citations |
| `MIP-604` | Implement deterministic Markdown/JSON report assembler (works with AI on or off) | `FR-014`, `NFR-015` | Must | `MIP-405` | Valid report generated even with no LLM key |

## Phase 7 — Dashboard & Automation
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-701` | Build Streamlit Dashboard shell, FastAPI HTTP client, & LAN session login gate (`MIP_AUTH_MODE=token`) | `FR-015`, `NFR-004` | Must | `MIP-405` | Zero direct DB imports; unauthenticated LAN sessions blocked |
| `MIP-702` | Build Topic Explorer, Trend/Seasonal Charts, Score Breakdown, & Cluster Views | `FR-015` | Must | `MIP-701`, `MIP-502` | Displays `UNKNOWN` competition badges clearly |
| `MIP-703` | Build CSV Upload, Provider Health, & HITL Report Review pages | `FR-015`, `FR-020` | Must | `MIP-701`, `MIP-603` | Approve/reject actions resume LangGraph thread |
| `MIP-704` | Document & validate LAN reverse proxy + `SECURITY.md` + backup scripts | `NFR-004` | Must | `MIP-701` | LAN smoke test passes with `postgres` unexposed |

## Phase 8 — Optional Integrations
| ID | Task | FR / NFR | Priority | Dependencies | Acceptance Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MIP-801` | Implement optional Pinterest API v5 provider | `FR-019` | Could | `MIP-202` | Disabled by default; respects Trial/Standard limits |
| `MIP-802` | Implement optional Etsy Open API v3 provider (competition signals) | `FR-019` | Could | `MIP-202` | Sliding 24h QPS/QPD headers tracked; never mandatory |
| `MIP-803` | Implement optional Reddit Data API & Amazon Creators API providers | `FR-019` | Could | `MIP-202` | Non-commercial / 10-sales eligibility warnings documented |
| `MIP-804` | Implement optional Streamable HTTP MCP client (EverBee MCP & generic MCP) | `FR-019` | Could | `MIP-202` | Isolated behind feature flag; untrusted input sanitized |
| `MIP-805` | Add optional Docker Compose `--profile automation` (`n8n`) & example webhook templates | `FR-017`, `FR-019` | Could | `MIP-106` | Core stack runs cleanly without `--profile automation` |
