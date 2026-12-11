# MIP Documentation Index

Welcome to the **MIP (Market Intelligence Platform)** architecture and engineering documentation.

## Requirements & Vision
- [Product Vision & Principles](requirements/product-vision.md)
- [Functional Requirements](requirements/functional-requirements.md)
- [Non-Functional Requirements](requirements/non-functional-requirements.md)
- [User Personas, Journeys & Stories](requirements/user-stories.md)

## System Architecture
- [System Overview](architecture/system-overview.md)
- [C4 System Context](architecture/c4-context.md)
- [C4 Containers](architecture/c4-containers.md)
- [Component Architecture](architecture/component-architecture.md)
- [Data Flow & Main Research Workflow](architecture/data-flow.md)
- [Deployment Architecture](architecture/deployment-architecture.md)

## Data, Providers & Semantic Intelligence
- [Data Architecture](data/data-architecture.md)
- [Logical Database Schema](data/database-schema.md)
- [Semantic Intelligence Architecture](data/semantic-model.md)
- [Data Provider & Plugin Contracts](data/provider-contracts.md)
- [Data Quality Framework](data/data-quality.md)
- [Data Lifecycle Management](data/data-lifecycle.md)

## Deterministic Analytics
- [Trend Analytics & Seasonal Intelligence](analytics/trend-analytics-methodology.md)
- [Opportunity Scoring Methodology](analytics/opportunity-scoring-methodology.md)
- [Phase 3 Analytics & Intelligence Guide](analytics/phase-3-analytics-guide.md)

## Dashboard & UI
- [Phase 4.1 Decoupled Streamlit Dashboard Guide](dashboard/phase-4-1-dashboard-guide.md)

## Generative AI & LangGraph
- [Generative AI Architecture](ai/ai-architecture.md)
- [LangGraph Stateful Research Workflows](ai/langgraph-workflows.md)
- [Model Strategy & Provider Abstraction](ai/model-strategy.md)
- [Prompt Management & Structured Outputs](ai/prompt-management.md)
- [AI Lifecycle Management](ai/ai-lifecycle.md)
- [AI Evaluation Strategy](ai/evaluation-strategy.md)

## Security & Governance
- [Security Threat Model](security/threat-model.md)
- [Security Architecture & Licence Governance](security/security-architecture.md)
- [Secrets Management](security/secrets-management.md)

## Deployment & Operations
- [Docker Compose Architecture](deployment/docker-architecture.md)
- [Local Installation Guide](deployment/local-installation.md)
- [Self-Hosted LAN & Server Deployment](deployment/server-deployment.md)

## Lifecycle & Project Management
- [Software Lifecycle & DevOps Standards](lifecycle/software-lifecycle.md)
- [Lifecycle Standards Mapping](lifecycle/lcm-standards-mapping.md)
- [Release Management & Versioning](lifecycle/release-management.md)
- [Implementation Roadmap](project/roadmap.md)
- [Implementation Backlog](project/implementation-backlog.md)
- [Risk Register](project/risk-register.md)
- [Assumptions, Constraints & Decision Log](project/assumptions.md)

## Architecture Decision Records (ADRs)
- [ADR-001: Modular Monolith Architecture](decisions/ADR-001-modular-monolith-architecture.md)
- [ADR-002: PostgreSQL 16 and pgvector](decisions/ADR-002-postgresql-and-pgvector.md)
- [ADR-003: FastAPI Backend](decisions/ADR-003-fastapi-backend.md)
- [ADR-004: Streamlit Dashboard](decisions/ADR-004-streamlit-dashboard.md)
- [ADR-005: LangGraph Research Workflows](decisions/ADR-005-langgraph-research-workflows.md)
- [ADR-006: Optional n8n Integration](decisions/ADR-006-optional-n8n-integration.md)
- [ADR-007: Provider Plugin Abstraction](decisions/ADR-007-provider-plugin-abstraction.md)
- [ADR-008: Semantic Relationship Storage](decisions/ADR-008-semantic-relationship-storage.md)
- [ADR-009: Docker Compose Deployment](decisions/ADR-009-docker-compose-deployment.md)
- [ADR-010: Model Provider Abstraction](decisions/ADR-010-model-provider-abstraction.md)
- [ADR-011: Apache License 2.0](decisions/ADR-011-open-source-license.md)
- [ADR-012: PostgreSQL FOR UPDATE SKIP LOCKED Job Queue](decisions/ADR-012-postgresql-job-queue.md)
- [ADR-013: Localhost-Only Default & Mandatory LAN Authentication](decisions/ADR-013-lan-authentication-model.md)
- [ADR-014: Separate Content Evidence Storage from Numerical Observations](decisions/ADR-014-content-evidence-separation.md)
