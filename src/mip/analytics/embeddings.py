"""Optional local embedding client abstraction (ADR-010, MIP-DATA-003)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from mip.config.settings import Settings


class BaseEmbeddingClient(ABC):
    """Provider-agnostic embedding interface."""

    provider_name: str
    model_name: str
    model_version: str
    dimensions: int

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return normalised embedding vectors for each input text."""


class NullEmbeddingClient(BaseEmbeddingClient):
    """No-op client used when embeddings are disabled (lexical-only mode)."""

    provider_name = "none"
    model_name = "none"
    model_version = "v1"
    dimensions = 0

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return []


class LocalSentenceTransformerEmbeddingClient(BaseEmbeddingClient):
    """Optional offline sentence-transformers client (defaults to multilingual-e5-small)."""

    provider_name = "local"

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-small",
        *,
        model_version: str = "v1",
        dimensions: int = 384,
    ) -> None:
        self.model_name = model_name
        self.model_version = model_version
        self.dimensions = dimensions
        self._model: Any = None

    def _get_model(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        prefixed = [f"query: {t}" if "e5" in self.model_name.lower() else t for t in texts]
        model = self._get_model()
        vectors = model.encode(prefixed, normalize_embeddings=True)
        return [[float(x) for x in vec] for vec in vectors]


def build_embedding_client(settings: Settings) -> BaseEmbeddingClient:
    """Build the configured embedding client, defaulting to NullEmbeddingClient."""
    if not settings.MIP_EMBEDDINGS_ENABLED or settings.MIP_EMBEDDING_PROVIDER == "none":
        return NullEmbeddingClient()
    return LocalSentenceTransformerEmbeddingClient(model_name=settings.MIP_EMBEDDING_MODEL)
