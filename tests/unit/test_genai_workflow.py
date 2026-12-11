"""Unit tests for Phase 5.3 bounded LangGraph intelligence workflow."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import BaseModel

from mip.genai.grounding import IntelligenceClaim
from mip.genai.providers import (
    BaseLLMProvider,
    LLMConfigurationError,
    LLMResponse,
    LLMUnavailableError,
    NullLLMProvider,
)
from mip.genai.workflow import AIIntelligencePayload, WorkflowInput, run_intelligence_workflow
from tests.unit.test_grounding import _sample_report


class _ScriptedProvider(BaseLLMProvider):
    provider_name = "mock"

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[Any]:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(
            output=item,
            provider=self.provider_name,
            model_name="mock-model",
            prompt_version=prompt_version,
            input_tokens=10,
            output_tokens=5,
            latency_ms=12.5,
        )


def _valid_payload() -> AIIntelligencePayload:
    return AIIntelligencePayload(
        executive_summary="Rising trend with score 68.5.",
        key_findings=["Score is 68.5."],
        claims=[
            IntelligenceClaim(
                claim_text="Opportunity score is 68.5.",
                claim_type="opportunity",
                evidence_ids=["sec:opportunity:metric:total_score"],
                section_key="opportunity",
                claimed_value=68.5,
            )
        ],
    )


def _bad_payload() -> AIIntelligencePayload:
    return AIIntelligencePayload(
        executive_summary="Bad claim.",
        claims=[
            IntelligenceClaim(
                claim_text="Unknown ID.",
                claim_type="trend",
                evidence_ids=["obs:9999"],
                section_key="overview",
            )
        ],
    )


@pytest.mark.asyncio
async def test_workflow_disabled_and_unavailable_and_config_error() -> None:
    _, report = _sample_report(title="botanical wall art")
    rid = uuid.uuid4()
    inp = WorkflowInput(report=report, source_report_id=rid)

    res_disabled = await run_intelligence_workflow(inp, provider=NullLLMProvider())
    assert res_disabled.status == "provider_disabled"
    assert res_disabled.retry_count == 0

    p_unavail = _ScriptedProvider([LLMUnavailableError("Ollama timed out.")])
    res_unavail = await run_intelligence_workflow(inp, provider=p_unavail)
    assert res_unavail.status == "provider_unavailable"
    assert p_unavail.calls == 1

    p_cfg = _ScriptedProvider([LLMConfigurationError("Invalid config.")])
    res_cfg = await run_intelligence_workflow(inp, provider=p_cfg)
    assert res_cfg.status == "failed"
    assert p_cfg.calls == 1


@pytest.mark.asyncio
async def test_workflow_success_and_single_corrective_retry() -> None:
    _, report = _sample_report(title="botanical wall art")
    rid = uuid.uuid4()
    inp = WorkflowInput(report=report, source_report_id=rid)

    # 1. Immediate success
    p_ok = _ScriptedProvider([_valid_payload()])
    res_ok = await run_intelligence_workflow(inp, provider=p_ok)
    assert res_ok.status == "succeeded"
    assert res_ok.retry_count == 0
    assert res_ok.source_report_id == rid
    assert len(res_ok.attempts) == 1

    # 2. Failed grounding -> 1 corrective retry -> succeeds
    p_retry_ok = _ScriptedProvider([_bad_payload(), _valid_payload()])
    res_retry_ok = await run_intelligence_workflow(inp, provider=p_retry_ok)
    assert res_retry_ok.status == "succeeded"
    assert res_retry_ok.retry_count == 1
    assert p_retry_ok.calls == 2
    assert len(res_retry_ok.attempts) == 2

    # 3. Failed grounding -> 1 corrective retry -> still fails -> needs_review (never > 1 retry)
    p_exhaust = _ScriptedProvider([_bad_payload(), _bad_payload(), _valid_payload()])
    res_exhaust = await run_intelligence_workflow(inp, provider=p_exhaust)
    assert res_exhaust.status == "needs_review"
    assert res_exhaust.retry_count == 1
    assert p_exhaust.calls == 2
