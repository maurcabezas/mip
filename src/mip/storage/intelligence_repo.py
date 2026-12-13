"""Repository for AI Intelligence Report persistence and approval transitions."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.base import utc_now
from mip.storage.models.intelligence import AIIntelligenceReportRecord


class ApprovalTransitionError(ValueError):
    """Raised when an approval/rejection transition is invalid."""


async def create_ai_intelligence_report(
    session: AsyncSession,
    *,
    source_report_id: uuid.UUID,
    background_job_id: uuid.UUID | None,
    provider: str,
    prompt_version: str = "v1.0",
) -> AIIntelligenceReportRecord:
    """Create a pending AIIntelligenceReportRecord."""
    now = utc_now()
    rec = AIIntelligenceReportRecord(
        id=uuid.uuid4(),
        source_report_id=source_report_id,
        background_job_id=background_job_id,
        provider=provider,
        prompt_version=prompt_version,
        status="pending",
        grounding_status="not_run",
        grounding_passed=False,
        approval_status="pending",
        created_at=now,
        updated_at=now,
    )
    session.add(rec)
    await session.flush()
    return rec


async def get_ai_intelligence_report_by_id(
    session: AsyncSession,
    intelligence_id: uuid.UUID,
) -> AIIntelligenceReportRecord | None:
    """Fetch a single AIIntelligenceReportRecord by ID."""
    stmt = select(AIIntelligenceReportRecord).where(
        AIIntelligenceReportRecord.id == intelligence_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_ai_intelligence_reports(
    session: AsyncSession,
    *,
    source_report_id: uuid.UUID | None = None,
    status: str | None = None,
    approval_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AIIntelligenceReportRecord]:
    """List AI intelligence reports newest first with optional filters."""
    stmt = select(AIIntelligenceReportRecord).order_by(
        AIIntelligenceReportRecord.created_at.desc(),
        AIIntelligenceReportRecord.id.desc(),
    )
    if source_report_id is not None:
        stmt = stmt.where(AIIntelligenceReportRecord.source_report_id == source_report_id)
    if status is not None:
        stmt = stmt.where(AIIntelligenceReportRecord.status == status)
    if approval_status is not None:
        stmt = stmt.where(AIIntelligenceReportRecord.approval_status == approval_status)
    stmt = stmt.limit(limit).offset(offset)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def update_ai_intelligence_execution(
    session: AsyncSession,
    *,
    intelligence_id: uuid.UUID,
    status: str,
    model_name: str | None = None,
    grounding_status: str | None = None,
    grounding_passed: bool | None = None,
    grounding_issues_json: list[str] | None = None,
    verification_history_json: list[dict[str, Any]] | None = None,
    intelligence_json: dict[str, Any] | None = None,
    token_usage_json: dict[str, Any] | None = None,
    latency_ms: float | None = None,
    error_message: str | None = None,
) -> AIIntelligenceReportRecord | None:
    """Update execution fields on an AIIntelligenceReportRecord."""
    rec = await get_ai_intelligence_report_by_id(session, intelligence_id)
    if rec is None:
        return None
    rec.status = status
    if model_name is not None:
        rec.model_name = model_name
    if grounding_status is not None:
        rec.grounding_status = grounding_status
    if grounding_passed is not None:
        rec.grounding_passed = grounding_passed
    if grounding_issues_json is not None:
        rec.grounding_issues_json = grounding_issues_json
    if verification_history_json is not None:
        rec.verification_history_json = verification_history_json
    if intelligence_json is not None:
        rec.intelligence_json = intelligence_json
    if token_usage_json is not None:
        rec.token_usage_json = token_usage_json
    if latency_ms is not None:
        rec.latency_ms = latency_ms
    rec.error_message = error_message
    rec.updated_at = utc_now()
    await session.flush()
    return rec


async def set_ai_intelligence_approval(
    session: AsyncSession,
    *,
    intelligence_id: uuid.UUID,
    decision: Literal["approved", "rejected"],
    actor: str,
) -> AIIntelligenceReportRecord | None:
    """Transition approval_status for an eligible completed AI intelligence report."""
    rec = await get_ai_intelligence_report_by_id(session, intelligence_id)
    if rec is None:
        return None
    if rec.approval_status != "pending":
        raise ApprovalTransitionError(
            f"Report is already '{rec.approval_status}' and cannot be transitioned again."
        )
    if rec.status not in ("succeeded", "needs_review"):
        raise ApprovalTransitionError(
            f"Cannot {decision} report with execution status '{rec.status}'."
        )
    if decision == "approved" and not rec.grounding_passed:
        raise ApprovalTransitionError(
            "Cannot approve an AI intelligence report that did not pass grounding."
        )
    rec.approval_status = decision
    rec.approved_by = actor
    rec.approved_at = utc_now()
    rec.updated_at = utc_now()
    await session.flush()
    return rec
