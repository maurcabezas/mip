# ADR-010: Model Provider Abstraction for LLMs & Embeddings

- **Status:** Approved (Phase 0)

## Context
MIP prefers Google Gemini initially for optional cloud LLM synthesis (with no mandatory API key, and noting that consumer Gemini Advanced subscriptions are separate from Gemini Developer API keys), supports OpenAI as an optional alternative, uses optional local `sentence-transformers` (`intfloat/multilingual-e5-small` as the approved default, or `none` for lexical-only mode) for `$0` offline embeddings, and may support local LLMs (Ollama/vLLM) later.

## Problem
How should MIP prevent vendor lock-in to a single LLM or embedding SDK?

## Options Considered
1. **Direct Gemini SDK calls inside LangGraph nodes:** Fast to prototype, but couples workflows to one vendor's schema and rate-limit errors.
2. **Provider-agnostic `BaseLLMClient` & `BaseEmbeddingClient` interfaces:** Isolates vendor SDKs behind typed adapters with unified token/cost tracking.

## Decision
Implement **`BaseLLMClient` and `BaseEmbeddingClient` abstractions** in `models_llm`, with Gemini Developer API as the initial preferred optional cloud LLM adapter, OpenAI as an optional adapter, and local `sentence-transformers` (`intfloat/multilingual-e5-small` as the approved default, with `none` retained for lexical-only mode) as the optional offline embedding adapter.

## Rationale
Allows seamless switching between cloud providers, paid vs free tiers (critical for Gemini Free Tier data-privacy trade-offs), and future local LLMs without rewriting workflows.

## Consequences
- **Positive:** Clean testability via mocked clients in CI (`$0` cost); future-proof model portability.
- **Negative:** Small adapter maintenance surface per supported vendor.
