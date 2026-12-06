# Release Management & Versioning

- **Document ID:** `MIP-LCM-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Semantic Versioning (SemVer 2.0.0)

MIP follows `MAJOR.MINOR.PATCH` (`v0.x.y` during pre-1.0 Phase 1–8 development):
- **`MAJOR`:** Breaking REST API (`/api/v1` -> `/api/v2`), breaking provider contract, or incompatible schema change.
- **`MINOR`:** New providers, new analytics/scoring capabilities, backward-compatible API endpoints, new Alembic migrations.
- **`PATCH`:** Bug fixes, documentation updates, dependency security patches.

---

## 2. Release Artifacts & Compatibility

- **Changelog:** Maintained in `CHANGELOG.md` following *Keep a Changelog* format, grouped by `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, `Security`.
- **Git Tags & Releases:** Annotated tags (`git tag -s v0.x.0`) trigger GitHub Release notes and versioned Docker image tags.
- **Database Migrations:** Every schema change ships as a reversible Alembic migration (`upgrade` and `downgrade` tested in CI).
- **Analytical & Prompt Versioning:** `analytics_version`, `formula_version`, and `prompt_versions.version` ensure historical scores and reports remain interpretable across upgrades.
- **Deprecation & Retirement:** Deprecated providers, API fields, or prompt versions are marked `deprecated` for at least one `MINOR` release with migration notes before removal.
