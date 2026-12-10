"""Wikimedia Pageviews REST API v1 provider (CC0 1.0)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from mip.providers.base import (
    BaseProvider,
    CollectionRequest,
    NormalisedObservationRecord,
    NormalisedRecord,
    ProviderCapabilities,
    ProviderHealth,
    RawProviderRecord,
    ValidationResult,
)
from mip.providers.resilience import AsyncTokenBucket, CircuitBreaker, compute_backoff_seconds

_BASE_URL = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"


class WikimediaPageviewsProvider(BaseProvider):
    """Collects daily/monthly Wikipedia pageviews with compliant User-Agent & <= 3 concurrency."""

    code = "wikimedia_pageviews"
    name = "Wikimedia Pageviews REST API v1"
    capabilities = ProviderCapabilities(
        supports_historical=True,
        supports_geo=False,
        output_kind="numerical",
        metric_scale="absolute_count",
        requires_auth=False,
        tier="core_public",
        max_lookback_days=3650,
    )

    def __init__(
        self,
        *,
        user_agent: str = "MIP/0.1 (https://github.com/maurcabezas/mip)",
        rate_limit_rpm: int = 120,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.user_agent = user_agent
        self._semaphore = asyncio.Semaphore(3)
        self._limiter = AsyncTokenBucket(rate_per_minute=rate_limit_rpm, capacity=3)
        self._breaker = CircuitBreaker()
        self._transport = transport

    def validate_config(self, config: dict[str, Any]) -> ValidationResult:
        ua = str(config.get("user_agent", self.user_agent)).strip()
        if not ua:
            return ValidationResult(valid=False, errors=["Wikimedia requires a User-Agent."])
        return ValidationResult(valid=True)

    async def health_check(self) -> ProviderHealth:
        try:
            self._breaker.ensure_closed()
            return ProviderHealth(
                status="healthy",
                consecutive_failures=self._breaker.consecutive_failures,
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderHealth(
                status="unhealthy",
                consecutive_failures=self._breaker.consecutive_failures,
                diagnostic_message=str(exc),
            )

    async def _fetch_article(
        self,
        client: httpx.AsyncClient,
        *,
        project: str,
        access: str,
        agent: str,
        article: str,
        granularity: str,
        start: str,
        end: str,
    ) -> dict[str, Any]:
        self._breaker.ensure_closed()
        encoded_article = quote(article.replace(" ", "_"), safe="")
        path = f"{project}/{access}/{agent}/{encoded_article}/{granularity}/{start}/{end}"
        url = f"{_BASE_URL}/{path}"
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}

        for attempt in range(3):
            await self._limiter.acquire()
            async with self._semaphore:
                resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                self._breaker.record_success()
                return dict(resp.json())
            if resp.status_code in (429, 503) and attempt < 2:
                delay = compute_backoff_seconds(
                    attempt, retry_after_header=resp.headers.get("retry-after")
                )
                await asyncio.sleep(delay)
                continue
            self._breaker.record_failure()
            resp.raise_for_status()
        raise RuntimeError("Unreachable retry loop exit")

    async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        end_dt = request.end_date or datetime.now(UTC)
        start_dt = request.start_date or (end_dt - timedelta(days=30))
        start_str = start_dt.strftime("%Y%m%d")
        end_str = end_dt.strftime("%Y%m%d")
        project = str(request.params.get("project", "en.wikipedia.org"))
        access = str(request.params.get("access", "all-access"))
        agent = str(request.params.get("agent", "user"))
        granularity = "monthly" if request.granularity == "monthly" else "daily"

        timeout = httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            for kw in request.keywords:
                payload = await self._fetch_article(
                    client,
                    project=project,
                    access=access,
                    agent=agent,
                    article=kw,
                    granularity=granularity,
                    start=start_str,
                    end=end_str,
                )
                canonical_json = json.dumps(payload, sort_keys=True)
                payload_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
                yield RawProviderRecord(
                    external_key=f"{project}:{kw}:{granularity}:{start_str}:{end_str}",
                    raw_payload=payload,
                    payload_hash=payload_hash,
                    source_metadata={
                        "license": "CC0-1.0",
                        "project": project,
                        "article": kw,
                        "access": access,
                        "agent": agent,
                        "granularity": granularity,
                        "start_date": start_str,
                        "end_date": end_str,
                    },
                    collected_at=datetime.now(UTC),
                )

    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        items = raw.raw_payload.get("items", [])
        results: list[NormalisedRecord] = []
        for entry in items:
            ts_str = str(entry.get("timestamp", ""))[:8]
            observed_at = datetime.strptime(ts_str, "%Y%m%d").replace(tzinfo=UTC)
            granularity = "monthly" if entry.get("granularity") == "monthly" else "daily"
            article = str(entry.get("article", raw.source_metadata.get("article", ""))).replace(
                "_", " "
            )
            results.append(
                NormalisedObservationRecord(
                    keyword=article,
                    language_code="en",
                    country_code="GLOBAL",
                    region_code="",
                    metric_name="wikipedia_pageviews",
                    metric_scale="absolute_count",
                    value=float(entry["views"]),
                    granularity=granularity,
                    observed_at=observed_at,
                    collected_at=raw.collected_at,
                )
            )
        return results
