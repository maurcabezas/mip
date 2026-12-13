"""Provider-independent asynchronous LLM abstraction and adapters."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from mip.config.settings import Settings

T = TypeVar("T", bound=BaseModel)


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


class LLMProviderError(RuntimeError):
    """Sanitized error raised when an LLM provider request fails."""


class LLMUnavailableError(LLMProviderError):
    """Raised when LLM generation is disabled or the runtime is unreachable."""


class LLMConfigurationError(LLMProviderError):
    """Raised when LLM provider configuration or credentials are invalid."""


class LLMResponse[T: BaseModel](BaseModel):
    """Structured LLM generation result with provenance and usage metadata."""

    output: T
    provider: str
    model_name: str
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class BaseLLMProvider(ABC):
    """Abstract asynchronous interface for structured LLM generation."""

    provider_name: str

    @abstractmethod
    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[T]:
        """Generate and validate structured output against response_model."""


class NullLLMProvider(BaseLLMProvider):
    """Default no-op provider when MIP_LLM_PROVIDER='none'."""

    provider_name = "none"

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[T]:
        raise LLMUnavailableError("LLM generation is disabled (MIP_LLM_PROVIDER='none').")


class OllamaProvider(BaseLLMProvider):
    """Local Ollama HTTP adapter (/api/chat) with JSON schema enforcement."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model_name: str = "llama3.2",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._timeout = timeout_seconds
        self._transport = transport

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[T]:
        start = time.monotonic()
        payload = {
            "model": self._model_name,
            "stream": False,
            "format": response_model.model_json_schema(),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError("Ollama request timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"Ollama unavailable ({type(exc).__name__}).") from exc

        if resp.status_code != 200:
            raise LLMProviderError(f"Ollama returned HTTP {resp.status_code}.")

        try:
            data = resp.json()
            raw_content = data["message"]["content"]
            parsed = response_model.model_validate_json(raw_content)
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            raise LLMProviderError("Ollama returned invalid structured output.") from exc

        latency_ms = round((time.monotonic() - start) * 1000.0, 2)
        return LLMResponse(
            output=parsed,
            provider=self.provider_name,
            model_name=self._model_name,
            prompt_version=prompt_version,
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=latency_ms,
        )


class GeminiProvider(BaseLLMProvider):
    """Google Gemini REST adapter (requires MIP_ALLOW_CLOUD_LLM=True)."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: SecretStr,
        model_name: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model_name = model_name
        self._timeout = timeout_seconds
        self._transport = transport

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[T]:
        start = time.monotonic()
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model_name}:generateContent"
        )
        schema_hint = json.dumps(response_model.model_json_schema())
        payload = {
            "systemInstruction": {
                "parts": [
                    {
                        "text": (
                            f"{system_prompt}\n\n"
                            "Respond with a single JSON object matching this schema:\n"
                            f"{schema_hint}"
                        )
                    }
                ]
            },
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
            },
        }
        headers = {"x-goog-api-key": self._api_key.get_secret_value()}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError("Gemini request timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"Gemini unavailable ({type(exc).__name__}).") from exc

        if resp.status_code != 200:
            raise LLMProviderError(f"Gemini returned HTTP {resp.status_code}.")

        try:
            data = resp.json()
            raw_text = _strip_json_fences(data["candidates"][0]["content"]["parts"][0]["text"])
            parsed = response_model.model_validate_json(raw_text)
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            raise LLMProviderError("Gemini returned invalid structured output.") from exc

        usage = data.get("usageMetadata", {})
        latency_ms = round((time.monotonic() - start) * 1000.0, 2)
        return LLMResponse(
            output=parsed,
            provider=self.provider_name,
            model_name=self._model_name,
            prompt_version=prompt_version,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            latency_ms=latency_ms,
        )


class OpenAIProvider(BaseLLMProvider):
    """OpenAI Chat Completions REST adapter (requires MIP_ALLOW_CLOUD_LLM=True)."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: SecretStr,
        model_name: str = "gpt-4o-mini",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model_name = model_name
        self._timeout = timeout_seconds
        self._transport = transport

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        prompt_version: str = "v1.0",
    ) -> LLMResponse[T]:
        start = time.monotonic()
        payload = {
            "model": self._model_name,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "schema": response_model.model_json_schema(),
                },
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError("OpenAI request timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"OpenAI unavailable ({type(exc).__name__}).") from exc

        if resp.status_code != 200:
            raise LLMProviderError(f"OpenAI returned HTTP {resp.status_code}.")

        try:
            data = resp.json()
            raw_text = data["choices"][0]["message"]["content"]
            parsed = response_model.model_validate_json(raw_text)
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            raise LLMProviderError("OpenAI returned invalid structured output.") from exc

        usage = data.get("usage", {})
        latency_ms = round((time.monotonic() - start) * 1000.0, 2)
        return LLMResponse(
            output=parsed,
            provider=self.provider_name,
            model_name=self._model_name,
            prompt_version=prompt_version,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=latency_ms,
        )


def build_llm_provider(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> BaseLLMProvider:
    """Select and construct the configured LLM provider with cloud opt-in enforcement."""
    if settings.MIP_LLM_PROVIDER == "none":
        return NullLLMProvider()

    if settings.MIP_LLM_PROVIDER == "ollama":
        return OllamaProvider(
            base_url=settings.MIP_OLLAMA_BASE_URL,
            model_name=settings.MIP_OLLAMA_MODEL,
            timeout_seconds=settings.MIP_LLM_TIMEOUT_SECONDS,
            transport=transport,
        )

    if not settings.MIP_ALLOW_CLOUD_LLM:
        raise LLMConfigurationError(
            f"Cloud LLM provider '{settings.MIP_LLM_PROVIDER}' requires MIP_ALLOW_CLOUD_LLM=True."
        )

    if settings.MIP_LLM_PROVIDER == "gemini":
        if not settings.MIP_GEMINI_API_KEY:
            raise LLMConfigurationError("MIP_GEMINI_API_KEY is required for Gemini.")
        return GeminiProvider(
            api_key=settings.MIP_GEMINI_API_KEY,
            model_name=settings.MIP_GEMINI_MODEL,
            timeout_seconds=settings.MIP_LLM_TIMEOUT_SECONDS,
            transport=transport,
        )

    if settings.MIP_LLM_PROVIDER == "openai":
        if not settings.MIP_OPENAI_API_KEY:
            raise LLMConfigurationError("MIP_OPENAI_API_KEY is required for OpenAI.")
        return OpenAIProvider(
            api_key=settings.MIP_OPENAI_API_KEY,
            model_name=settings.MIP_OPENAI_MODEL,
            timeout_seconds=settings.MIP_LLM_TIMEOUT_SECONDS,
            transport=transport,
        )

    raise LLMConfigurationError(f"Unsupported MIP_LLM_PROVIDER: {settings.MIP_LLM_PROVIDER!r}")
