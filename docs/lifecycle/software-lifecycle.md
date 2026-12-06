# Software Lifecycle & DevOps Standards

- **Document ID:** `MIP-LCM-001`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Software Lifecycle Stages

MIP follows an explicit 10-stage software lifecycle:

`Requirements` -> `Architecture` -> `Development` -> `Testing` -> `Release` -> `Deployment` -> `Operations` -> `Maintenance` -> `Deprecation` -> `Retirement`

Each phase transition requires documented exit criteria (e.g., Phase 0 Architecture Review before Phase 1 coding begins).

---

## 2. Git Workflow & Branching Strategy

- **Protected Main Branch:** `main` is always releasable. Direct pushes are discouraged/blocked via branch protection rules.
- **Working Branch Prefixes:**
  - `feature/<short-name>` — New capabilities
  - `fix/<short-name>` — Bug fixes
  - `docs/<short-name>` — Architecture & documentation
  - `refactor/<short-name>` — Structural improvements without behaviour change
  - `test/<short-name>` — Test suite additions
- **Conventional Commits:** Mandatory format `type(scope): summary` (e.g., `feat(analytics): add STL seasonal decomposition`, `docs(adr): propose pgvector storage`).
- **Pull Request & Code Review Checklist:**
  1. Linked issue/backlog item and updated documentation/ADRs if architectural.
  2. `ruff`, `mypy`, and `pytest` pass locally and in CI.
  3. No hardcoded IPs, secrets, or unvalidated external URLs.
  4. Deterministic analytics and missing-data rules preserved.

---

## 3. GitHub Actions CI/CD Pipelines

| Workflow | Trigger | Checks Executed |
| :--- | :--- | :--- |
| **CI Quality & Unit** | PR & push to `main` | `ruff check`, `ruff format --check`, `mypy`, `pytest tests/unit` (mocked providers/LLMs, `>= 80%` coverage target) |
| **Integration Suite** | PR & push to `main` | Ephemeral `pgvector/pgvector:pg16` service container, Alembic upgrade/downgrade test, `pytest tests/integration` |
| **Docker Build Validation** | PR & push to `main` | Multi-stage `docker build` for `api`, `worker`, `dashboard` + `docker compose config` validation |
| **Security & Dependencies** | PR, weekly cron | `pip-audit` / Trivy container scan, `gitleaks` secret scan, GitHub **CodeQL** SAST, **Dependabot** PRs |

---

## 4. Test Strategy (Test Pyramid)

1. **Unit Tests (Fast, Offline):** Pure deterministic analytics, scoring formulas, Pydantic schemas, normalisers, and mocked LLM citation guards.
2. **Contract Tests:** Provider fixtures verifying `BaseProvider.normalise()` and error handling against recorded HTTP responses.
3. **Integration Tests:** Real PostgreSQL + `pgvector` container testing migrations, HNSW queries, revision deduplication, and LangGraph checkpoint resume.
4. **Smoke / E2E Tests:** Docker Compose boot with sample dataset verifying `/health`, `/api/v1` responses, and report assembly.
