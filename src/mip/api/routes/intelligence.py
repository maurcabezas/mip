"""Authenticated Phase 5.4 AI Intelligence endpoints."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_app_settings, get_db_session
from mip.api.schemas.intelligence import (
    AIIntelligenceResponse,
    GenerateIntelligenceRequest,
    GenerateIntelligenceResponse,
)
from mip.api.security import AuthContext, require_auth
from mip.config.settings import Settings
from mip.storage.intelligence_repo import (
    ApprovalTransitionError,
    create_ai_intelligence_report,
    get_ai_intelligence_report_by_id,
    list_ai_intelligence_reports,
    set_ai_intelligence_approval,
)
from mip.storage.jobs_repo import enqueue_job
from mip.storage.models.intelligence import AIIntelligenceReportRecord
from mip.storage.reports_repo import get_market_report_by_id

router = APIRouter(
    prefix="/api/v1/intelligence",
    tags=["intelligence"],
    dependencies=[Depends(require_auth)],
)


def _to_response(rec: AIIntelligenceReportRecord) -> AIIntelligenceResponse:
    return AIIntelligenceResponse(
        id=rec.id,
        source_report_id=rec.source_report_id,
        background_job_id=rec.background_job_id,
        provider=rec.provider,
        model_name=rec.model_name,
        prompt_version=rec.prompt_version,
        status=cast(
            Literal[
                "pending",
                "running",
                "succeeded",
                "needs_review",
                "provider_disabled",
                "provider_unavailable",
                "failed",
            ],
            rec.status,
        ),
        grounding_status=cast(Literal["passed", "failed", "not_run"], rec.grounding_status),
        grounding_passed=rec.grounding_passed,
        grounding_issues=list(rec.grounding_issues_json),
        verification_history=list(rec.verification_history_json),
        intelligence=rec.intelligence_json,
        token_usage=rec.token_usage_json,
        latency_ms=rec.latency_ms,
        error_message=rec.error_message,
        approval_status=cast(Literal["pending", "approved", "rejected"], rec.approval_status),
        approved_by=rec.approved_by,
        approved_at=rec.approved_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


@router.post("", response_model=GenerateIntelligenceResponse, status_code=status.HTTP_202_ACCEPTED)
async def request_intelligence_endpoint(
    body: GenerateIntelligenceRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> GenerateIntelligenceResponse:
    """Validate source report, create pending AI intelligence record, and enqueue worker job."""
    report_rec = await get_market_report_by_id(session, body.source_report_id)
    if report_rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source market report not found."
        )
    if settings.MIP_LLM_PROVIDER == "none":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI intelligence is disabled (MIP_LLM_PROVIDER='none').",
        )

    rec = await create_ai_intelligence_report(
        session,
        source_report_id=body.source_report_id,
        background_job_id=None,
        provider=settings.MIP_LLM_PROVIDER,
        prompt_version=body.prompt_version,
    )
    job = await enqueue_job(
        session,
        job_type="run_ai_intelligence",
        payload={"intelligence_id": str(rec.id)},
    )
    if job is not None:
        rec.background_job_id = job.id
    await session.commit()
    return GenerateIntelligenceResponse(
        intelligence_id=rec.id,
        background_job_id=job.id if job else None,
        status=rec.status,
    )


@router.get("", response_model=list[AIIntelligenceResponse])
async def list_intelligence_endpoint(
    source_report_id: uuid.UUID | None = Query(default=None),
    exec_status: str | None = Query(default=None, alias="status"),
    approval_status: Literal["pending", "approved", "rejected"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[AIIntelligenceResponse]:
    """List AI intelligence reports newest first."""
    rows = await list_ai_intelligence_reports(
        session,
        source_report_id=source_report_id,
        status=exec_status,
        approval_status=approval_status,
        limit=limit,
        offset=offset,
    )
    return [_to_response(r) for r in rows]


@router.get("/{intelligence_id}", response_model=AIIntelligenceResponse)
async def get_intelligence_endpoint(
    intelligence_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> AIIntelligenceResponse:
    """Retrieve a single AI intelligence report."""
    rec = await get_ai_intelligence_report_by_id(session, intelligence_id)
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="AI intelligence report not found."
        )
    return _to_response(rec)


@router.post("/{intelligence_id}/approve", response_model=AIIntelligenceResponse)
async def approve_intelligence_endpoint(
    intelligence_id: uuid.UUID,
    auth: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> AIIntelligenceResponse:
    """Approve an eligible AI intelligence report that passed grounding."""
    try:
        rec = await set_ai_intelligence_approval(
            session, intelligence_id=intelligence_id, decision="approved", actor=auth.actor
        )
    except ApprovalTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="AI intelligence report not found."
        )
    await session.commit()
    return _to_response(rec)


@router.post("/{intelligence_id}/reject", response_model=AIIntelligenceResponse)
async def reject_intelligence_endpoint(
    intelligence_id: uuid.UUID,
    auth: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> AIIntelligenceResponse:
    """Reject an eligible AI intelligence report."""
    try:
        rec = await set_ai_intelligence_approval(
            session, intelligence_id=intelligence_id, decision="rejected", actor=auth.actor
        )
    except ApprovalTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="AI intelligence report not found."
        )
    await session.commit()
    return _to_response(rec)
