# ADR-011: Apache License 2.0 for MIP

- **Status:** Approved — Subject to Dependency Licence Review

## Context
MIP is a public, open-source portfolio project (`https://github.com/maurcabezas/mip`) intended for wide adoption, commercial or non-commercial self-hosting, and integration with external tools like Podlisto.

## Problem
Which OSI-approved open-source licence should govern MIP's codebase?

## Options Considered
1. **GPL-3.0:** Strong copyleft; discourages commercial/closed downstream integrations.
2. **MIT:** Permissive and simple, but lacks explicit patent grant and contributor patent retaliation clauses.
3. **Apache License 2.0:** Permissive, OSI-approved, includes explicit patent grant and `NOTICE` attribution mechanics.

## Decision
Adopt **Apache License 2.0** for MIP's codebase (matching the `LICENSE` file already present in the repository root), while strictly isolating non-OSI optional tools (`n8n` under SUL) and documenting LGPL-3.0-only dynamic dependencies (`psycopg` v3).

## Rationale
Apache-2.0 is industry-standard for enterprise-grade open-source data/AI platforms, maximizing adoption while providing clear patent protection.

## Consequences
- **Positive:** Broad compatibility for individual, academic, and commercial users.
- **Negative:** Requires maintaining clear licence boundary documentation for optional/transitive dependencies.
