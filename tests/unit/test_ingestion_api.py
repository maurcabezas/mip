"""Unit tests for Phase 2 API endpoints, ADR-013 auth, and streaming CSV size cap."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from mip.api.app import create_app
from mip.config.settings import Settings


@pytest.mark.asyncio
async def test_phase2_endpoints_require_auth_and_enforce_streaming_csv_limit() -> None:
    settings = Settings(
        _env_file=None,
        MIP_DEPLOYMENT_MODE="lan",
        MIP_AUTH_MODE="token",
        MIP_API_AUTH_TOKEN="t" * 32,
        MIP_CSV_MAX_UPLOAD_BYTES=1024,
    )
    app = create_app(settings)
    headers = {"Authorization": f"Bearer {'t' * 32}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/providers")).status_code == 401
        assert (await client.get("/api/v1/observations")).status_code == 401
        assert (await client.get("/api/v1/evidence")).status_code == 401

        providers = await client.get("/api/v1/providers", headers=headers)
        assert providers.status_code == 200
        codes = {p["code"] for p in providers.json()}
        assert {"wikimedia_pageviews", "public_rss", "google_trends_csv", "sample_seed"} <= codes

        oversized = await client.post(
            "/api/v1/ingestion/csv/google-trends",
            headers=headers,
            files={"file": ("big.csv", b"x" * 2048, "text/csv")},
        )
        assert oversized.status_code == 413
