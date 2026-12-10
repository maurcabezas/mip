"""Provider registry supporting built-in providers and optional entry points."""

from __future__ import annotations

from importlib.metadata import entry_points

from mip.observability.logging import get_logger
from mip.providers.base import BaseProvider

logger = get_logger(__name__)


class ProviderRegistry:
    """Explicit registry of BaseProvider instances."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseProvider] = {}

    def register(self, provider: BaseProvider) -> None:
        """Register a provider instance by its unique code."""
        self._providers[provider.code] = provider

    def get(self, code: str) -> BaseProvider | None:
        """Return a registered provider by code, or None if not found."""
        return self._providers.get(code)

    def list_all(self) -> list[BaseProvider]:
        """Return all registered providers sorted by code."""
        return [self._providers[k] for k in sorted(self._providers)]

    def load_entry_points(self, group: str = "mip.providers") -> int:
        """Optionally discover third-party providers via importlib.metadata."""
        loaded = 0
        for ep in entry_points(group=group):
            try:
                factory = ep.load()
                instance = factory() if callable(factory) else factory
                if isinstance(instance, BaseProvider):
                    self.register(instance)
                    loaded += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("provider_plugin_load_failed", entry_point=ep.name, error=str(exc))
        return loaded
