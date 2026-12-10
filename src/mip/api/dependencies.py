"""FastAPI dependencies for settings and async database sessions."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from mip.config.settings import Settings


def get_app_settings(request: Request) -> Settings:
    """Return Settings attached to app.state."""
    return request.app.state.settings  # type: ignore[no-any-return]


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async SQLAlchemy session per request."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session
