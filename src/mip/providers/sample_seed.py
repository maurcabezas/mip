"""Bundled synthetic POD/e-commerce sample dataset seeder (zero-cost offline)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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

_SAMPLE_PATH = Path(__file__).resolve().parent / "data" / "sample_dataset.json"


class SampleSeedProvider(BaseProvider):
    """Seeds curated synthetic POD/e-commerce sample observations."""

    code = "sample_seed"
    name = "Bundled Sample Dataset"
    capabilities = ProviderCapabilities(
        supports_historical=True,
        supports_geo=True,
        output_kind="numerical",
        metric_scale="relative_index",
        requires_auth=False,
        tier="manual_import",
        max_lookback_days=1825,
    )

    def validate_config(self, config: dict[str, Any]) -> ValidationResult:
        return ValidationResult(valid=_SAMPLE_PATH.is_file())

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(status="healthy" if _SAMPLE_PATH.is_file() else "unhealthy")

    async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        raw_bytes = _SAMPLE_PATH.read_bytes()
        payload = dict(json.loads(raw_bytes.decode("utf-8")))
        payload_hash = hashlib.sha256(raw_bytes).hexdigest()
        dataset_version = str(payload.get("dataset_version", "synthetic_sample_v2"))
        yield RawProviderRecord(
            external_key=f"sample_seed:{dataset_version}",
            raw_payload=payload,
            payload_hash=payload_hash,
            source_metadata={
                "dataset_version": dataset_version,
                "license": payload.get("license", "CC0-1.0"),
                "is_synthetic": bool(payload.get("is_synthetic", True)),
                "file_sha256": payload_hash,
            },
            collected_at=datetime.now(UTC),
        )

    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        results: list[NormalisedRecord] = []
        for series in raw.raw_payload.get("series", []):
            kw = str(series["keyword"])
            cc = str(series["country_code"])
            metric_name = str(series["metric_name"])
            metric_scale = series["metric_scale"]
            granularity = series["granularity"]
            for pt in series.get("points", []):
                obs_dt = datetime.fromisoformat(str(pt["observed_at"]).replace("Z", "+00:00"))
                results.append(
                    NormalisedObservationRecord(
                        keyword=kw,
                        language_code="en",
                        country_code=cc,
                        region_code="",
                        metric_name=metric_name,
                        metric_scale=metric_scale,
                        value=float(pt["value"]),
                        granularity=granularity,
                        observed_at=obs_dt,
                        collected_at=raw.collected_at,
                    )
                )
        return results
