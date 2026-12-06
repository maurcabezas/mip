# ADR-006: Optional n8n Integration Profile

- **Status:** Approved (Phase 0 Review)

## Context
Some self-hosted users want visual external workflow automation (e.g., Slack/email digests, custom webhook chains), while core MIP users want a pure Apache-2.0 local stack.

## Problem
Should n8n be a required core service, and how should its Sustainable Use License (SUL) be handled?

## Options Considered
1. **Mandatory n8n scheduler:** Forces every user to run n8n and entangles MIP's core with n8n's non-OSI SUL licence.
2. **No n8n support:** Forces external automators to build custom scripts.
3. **Optional Docker Compose `--profile automation`:** Core scheduling lives in `mip-worker`; n8n is strictly optional and interacts only via REST API.

## Decision
Make **n8n strictly optional** via Docker Compose `--profile automation`, communicating solely over MIP's REST API.

## Rationale
n8n's Sustainable Use License is source-available, **not** OSI-approved open source, and restricts commercial SaaS hosting. Isolating it preserves MIP's Apache-2.0 purity and zero-dependency local-first guarantee.

## Consequences
- **Positive:** Core MIP runs 100% scheduled jobs without n8n; clean legal/licensing boundary.
- **Negative:** Core `mip-worker` must implement its own lightweight internal scheduler.
