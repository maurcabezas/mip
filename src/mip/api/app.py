"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from mip import __version__
from mip.api.middleware import RequestContextMiddleware
from mip.api.routes import (
    analytics,
    auth,
    competitors,
    evidence,
    health,
    ingestion,
    intelligence,
    niches,
    observations,
    opportunities,
    providers,
    reports,
    signals,
    system,
)
from mip.api.schemas.common import ErrorResponse
from mip.config.settings import Settings, get_settings
from mip.observability.errors import MIPError
from mip.observability.logging import configure_logging, get_logger, request_id_ctx
from mip.storage.session import create_engine, create_session_factory

logger = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(log_level=cfg.LOG_LEVEL, log_format=cfg.LOG_FORMAT)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(cfg)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        logger.info(
            "api_startup",
            deployment_mode=cfg.MIP_DEPLOYMENT_MODE,
            auth_mode=cfg.MIP_AUTH_MODE,
        )
        try:
            yield
        finally:
            await engine.dispose()
            logger.info("api_shutdown")

    docs_url = "/docs" if cfg.MIP_ENABLE_DOCS else None
    redoc_url = "/redoc" if cfg.MIP_ENABLE_DOCS else None
    openapi_url = "/openapi.json" if cfg.MIP_ENABLE_DOCS else None

    app = FastAPI(
        title="MIP — Market Intelligence Platform",
        version=__version__,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    app.state.settings = cfg

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.MIP_CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.exception_handler(MIPError)
    async def mip_error_handler(_request: Request, exc: MIPError) -> JSONResponse:
        payload = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            request_id=request_id_ctx.get(),
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_exception", exc_type=type(exc).__name__)
        payload = ErrorResponse(
            error_code="internal_error",
            message="An internal error occurred.",
            request_id=request_id_ctx.get(),
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(system.router)
    app.include_router(providers.router)
    app.include_router(ingestion.router)
    app.include_router(observations.router)
    app.include_router(evidence.router)
    app.include_router(analytics.router)
    app.include_router(reports.router)
    app.include_router(intelligence.router)
    app.include_router(niches.router)
    app.include_router(competitors.router)
    app.include_router(signals.router)
    app.include_router(opportunities.router)
    return app
