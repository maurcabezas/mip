"""Unit tests for Phase 5.1 LLM provider abstraction, factory, and settings."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from mip.config.settings import Settings
from mip.genai import (
    GeminiProvider,
    LLMProviderError,
    LLMUnavailableError,
    NullLLMProvider,
    OllamaProvider,
    OpenAIProvider,
    build_llm_provider,
)


class _SampleOut(BaseModel):
    summary: str
    confidence: str


def test_default_settings_disable_llm_and_enforce_cloud_opt_in() -> None:
    s = Settings(_env_file=None)
    assert s.MIP_LLM_PROVIDER == "none"
    assert s.MIP_ALLOW_CLOUD_LLM is False
    assert isinstance(build_llm_provider(s), NullLLMProvider)

    with pytest.raises(ValueError, match="MIP_ALLOW_CLOUD_LLM=True"):
        Settings(_env_file=None, MIP_LLM_PROVIDER="gemini", MIP_GEMINI_API_KEY="secret-key")

    with pytest.raises(ValueError, match="MIP_GEMINI_API_KEY is required"):
        Settings(_env_file=None, MIP_LLM_PROVIDER="gemini", MIP_ALLOW_CLOUD_LLM=True)

    with pytest.raises(ValueError, match="MIP_OPENAI_API_KEY is required"):
        Settings(_env_file=None, MIP_LLM_PROVIDER="openai", MIP_ALLOW_CLOUD_LLM=True)


@pytest.mark.asyncio
async def test_null_provider_raises_unavailable_without_network() -> None:
    provider = NullLLMProvider()
    with pytest.raises(LLMUnavailableError, match="disabled"):
        await provider.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_SampleOut
        )


@pytest.mark.asyncio
async def test_ollama_provider_success_timeout_unavailable_and_invalid_json() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(
            200,
            json={
                "message": {"content": json.dumps({"summary": "Rising", "confidence": "HIGH"})},
                "prompt_eval_count": 42,
                "eval_count": 18,
            },
        )

    s = Settings(_env_file=None, MIP_LLM_PROVIDER="ollama")
    provider = build_llm_provider(s, transport=httpx.MockTransport(ok_handler))
    assert isinstance(provider, OllamaProvider)
    res = await provider.generate_structured(
        system_prompt="sys", user_prompt="usr", response_model=_SampleOut, prompt_version="v1.1"
    )
    assert res.output.summary == "Rising"
    assert res.provider == "ollama"
    assert res.prompt_version == "v1.1"
    assert res.input_tokens == 42
    assert res.output_tokens == 18

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    p_timeout = OllamaProvider(transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(LLMUnavailableError, match="timed out"):
        await p_timeout.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_SampleOut
        )

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "not-json"}})

    p_bad = OllamaProvider(transport=httpx.MockTransport(bad_json_handler))
    with pytest.raises(LLMProviderError, match="invalid structured output"):
        await p_bad.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_SampleOut
        )


@pytest.mark.asyncio
async def test_gemini_and_openai_adapters_and_secret_redaction() -> None:
    secret_gemini = "AIza-super-secret-gemini-key"
    secret_openai = "sk-super-secret-openai-key"

    def gemini_ok(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == secret_gemini
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": json.dumps({"summary": "Seasonal", "confidence": "HIGH"})}
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            },
        )

    s_gem = Settings(
        _env_file=None,
        MIP_LLM_PROVIDER="gemini",
        MIP_ALLOW_CLOUD_LLM=True,
        MIP_GEMINI_API_KEY=secret_gemini,
    )
    p_gem = build_llm_provider(s_gem, transport=httpx.MockTransport(gemini_ok))
    assert isinstance(p_gem, GeminiProvider)
    res_gem = await p_gem.generate_structured(
        system_prompt="sys", user_prompt="usr", response_model=_SampleOut
    )
    assert res_gem.output.summary == "Seasonal"
    assert res_gem.input_tokens == 10

    def openai_401(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {secret_openai}"
        return httpx.Response(401, json={"error": {"message": "Invalid key"}})

    s_oai = Settings(
        _env_file=None,
        MIP_LLM_PROVIDER="openai",
        MIP_ALLOW_CLOUD_LLM=True,
        MIP_OPENAI_API_KEY=secret_openai,
    )
    p_oai = build_llm_provider(s_oai, transport=httpx.MockTransport(openai_401))
    assert isinstance(p_oai, OpenAIProvider)
    with pytest.raises(LLMProviderError) as exc_info:
        await p_oai.generate_structured(
            system_prompt="sys", user_prompt="usr", response_model=_SampleOut
        )
    assert secret_openai not in str(exc_info.value)
