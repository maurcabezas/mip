"""Integration tests for Phase 5.4 AI Intelligence persistence, worker, and API."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.analytics.service import run_topic_analytics
from mip.api.app import create_app
from mip.config.settings import Settings
from mip.genai.grounding import IntelligenceClaim
from mip.genai.providers import BaseLLMProvider, LLMResponse
from mip.genai.workflow import AIIntelligencePayload
from mip.ingestion.service import build_provider_registry, run_provider_collection
from mip.providers.base import CollectionRequest
from mip.providers.sample_seed import SampleSeedProvider
from mip.worker.main import process_one_job


class _FakeOllamaProvider(BaseLLMProvider):
    provider_name = "ollama"

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[Any]:
        payload = AIIntelligencePayload(
            executive_summary="Synthetic report summary.",
            key_findings=["Verified finding."],
            claims=[
                IntelligenceClaim(
                    claim_text="Topic classification is computed.",
                    claim_type="trend",
                    evidence_ids=["sec:overview:insight:0"],
                    section_key="overview",
                )
            ],
        )
        return LLMResponse(
            output=payload,
            provider="ollama",
            model_name="llama3.2",
            prompt_version=prompt_version,
            input_tokens=20,
            output_tokens=10,
            latency_ms=15.0,
        )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase5_4_migration_worker_and_approval_lifecycle(
    session_factory: async_sessionmaker[AsyncSession],
    migrated_db_url: str,
) -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", migrated_db_url)
    await asyncio.to_thread(command.downgrade, cfg, "0004_market_reports")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    settings = Settings(_env_file=None, MIP_AUTH_MODE="none", MIP_LLM_PROVIDER="ollama")
    registry = build_provider_registry(settings)

    async with session_factory() as session:
        await run_provider_collection(
            session, provider=SampleSeedProvider(), request=CollectionRequest()
        )
        await run_topic_analytics(session, settings=settings, window_code="24m")
        await session.commit()

    app = create_app(settings)
    app.state.session_factory = session_factory

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        topics = (await client.get("/api/v1/analytics/topics")).json()
        tid = topics[0]["id"]
        rep = (
            await client.post("/api/v1/reports", json={"topic_id": tid, "window_code": "24m"})
        ).json()
        srid = rep["report_id"]

        enq = await client.post("/api/v1/intelligence", json={"source_report_id": srid})
        assert enq.status_code == 202
        iid = enq.json()["intelligence_id"]

        with patch("mip.worker.main.build_llm_provider", return_value=_FakeOllamaProvider()):
            processed = await process_one_job(
                session_factory, registry, worker_id="w-ai", settings=settings
            )
            assert processed is True

        detail = (await client.get(f"/api/v1/intelligence/{iid}")).json()
        assert detail["status"] == "succeeded"
        assert detail["grounding_passed"] is True
        assert detail["approval_status"] == "pending"

        approved = await client.post(f"/api/v1/intelligence/{iid}/approve")
        assert approved.status_code == 200
        assert approved.json()["approval_status"] == "approved"
        assert approved.json()["approved_by"] == "local-anonymous"

        # Contradictory transition must be rejected with 409
        re_reject = await client.post(f"/api/v1/intelligence/{iid}/reject")
        assert re_reject.status_code == 409
