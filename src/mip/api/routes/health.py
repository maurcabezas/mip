"""Public liveness (/health) and opaque readiness (/ready) endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import text

from mip.api.schemas.common import DetailedReadinessResponse, HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


async def check_readiness(request: Request) -> DetailedReadinessResponse:
    """Evaluate database, pgvector extension, and Alembic migration readiness."""
    db_status: Literal["ok", "unavailable"] = "unavailable"
    pgvector_status: Literal["ok", "unavailable"] = "unavailable"
    migrations_status: Literal["ok", "pending", "unavailable"] = "unavailable"

    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is not None:
        try:
            async with session_factory() as session:
                await session.execute(text("SELECT 1"))
                db_status = "ok"

                vec_res = await session.execute(
                    text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                )
                if vec_res.scalar_one_or_none() == 1:
                    pgvector_status = "ok"

                mig_res = await session.execute(
                    text(
                        "SELECT EXISTS ("
                        "SELECT 1 FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_name = 'alembic_version'"
                        ")"
                    )
                )
                if mig_res.scalar_one_or_none():
                    ver_res = await session.execute(text("SELECT version_num FROM alembic_version"))
                    migrations_status = "ok" if ver_res.scalar_one_or_none() else "pending"
                else:
                    migrations_status = "pending"
        except Exception:  # noqa: BLE001
            db_status = "unavailable"

    overall: Literal["ready", "unavailable"] = (
        "ready"
        if db_status == "ok" and pgvector_status == "ok" and migrations_status == "ok"
        else "unavailable"
    )
    return DetailedReadinessResponse(
        status=overall,
        database=db_status,
        pgvector=pgvector_status,
        migrations=migrations_status,
    )


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Minimal unauthenticated liveness probe."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse)
async def ready(request: Request, response: Response) -> ReadinessResponse:
    """Opaque public readiness probe (exposes no internal infrastructure details)."""
    details = await check_readiness(request)
    if details.status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status=details.status)
