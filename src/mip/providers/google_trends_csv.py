"""Google Trends Web UI CSV importer (strictly relative_index, <1 -> 0.5 imputation)."""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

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


def parse_google_trends_csv(
    csv_bytes: bytes,
    *,
    country_code: str = "GLOBAL",
    filename: str = "upload.csv",
) -> RawProviderRecord:
    """Parse Google Trends CSV bytes into a RawProviderRecord preserving metadata & SHA-256."""
    file_sha256 = hashlib.sha256(csv_bytes).hexdigest()
    text = csv_bytes.decode("utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip()]

    metadata_lines: list[str] = []
    header_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith(("Week,", "Month,", "Day,", "Date,")):
            header_idx = idx
            break
        metadata_lines.append(line)

    if header_idx is None:
        raise ValueError("Invalid Google Trends CSV: missing date/week/month header row.")

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    if reader.fieldnames is None or len(reader.fieldnames) < 2:
        raise ValueError("Invalid Google Trends CSV: expected date column and >=1 keyword column.")

    date_col = reader.fieldnames[0]
    keyword_cols = list(reader.fieldnames[1:])
    rows: list[dict[str, str]] = [dict(row) for row in reader]

    return RawProviderRecord(
        external_key=f"gt_csv:{filename}:{file_sha256[:16]}",
        raw_payload={"date_column": date_col, "keyword_columns": keyword_cols, "rows": rows},
        payload_hash=file_sha256,
        source_metadata={
            "file_sha256": file_sha256,
            "filename": filename,
            "country_code": country_code.upper(),
            "header_metadata": metadata_lines,
            "imputation_note": "Values '<1' are imputed as 0.5 (raw_below_one=true), not exact.",
        },
        collected_at=datetime.now(UTC),
    )


def _parse_gt_date(raw_date: str) -> tuple[datetime, Literal["daily", "weekly", "monthly"]]:
    s = raw_date.strip()
    if len(s) == 7:  # YYYY-MM
        return datetime.strptime(s, "%Y-%m").replace(tzinfo=UTC), "monthly"
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=UTC), "weekly"


class GoogleTrendsCSVProvider(BaseProvider):
    """Manual Google Trends CSV import provider (never treats 0-100 as absolute volume)."""

    code = "google_trends_csv"
    name = "Google Trends CSV Import"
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
        return ValidationResult(valid=True)

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(status="healthy")

    async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        csv_bytes = request.params.get("csv_bytes")
        if not isinstance(csv_bytes, (bytes, bytearray)):
            raise ValueError("CollectionRequest.params['csv_bytes'] must be bytes.")
        filename = str(request.params.get("filename", "upload.csv"))
        yield parse_google_trends_csv(
            bytes(csv_bytes), country_code=request.market_code, filename=filename
        )

    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        date_col = str(raw.raw_payload["date_column"])
        keyword_cols: list[str] = list(raw.raw_payload["keyword_columns"])
        country = str(raw.source_metadata.get("country_code", "GLOBAL"))
        results: list[NormalisedRecord] = []

        for row in raw.raw_payload.get("rows", []):
            observed_at, granularity = _parse_gt_date(str(row[date_col]))
            for col in keyword_cols:
                raw_val = str(row.get(col, "")).strip()
                if not raw_val:
                    continue
                # Approved Phase 2 imputation: '<1' -> 0.5 (never an exact measurement)
                val = 0.5 if raw_val == "<1" else float(raw_val)
                keyword_clean = col.split(":")[0].strip()
                results.append(
                    NormalisedObservationRecord(
                        keyword=keyword_clean,
                        language_code="en",
                        country_code=country,
                        region_code="",
                        metric_name="search_interest_index",
                        metric_scale="relative_index",
                        value=val,
                        granularity=granularity,
                        observed_at=observed_at,
                        collected_at=raw.collected_at,
                    )
                )
        return results
