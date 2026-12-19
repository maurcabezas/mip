"""Pure CSV parser and validator for Phase 6.3.3 Competitor Listing imports."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field

from mip.competitors.validation import (
    normalize_domain,
    normalize_platform_code,
    validate_bounded_metadata,
    validate_iso_currency,
    validate_url,
)

MAX_CSV_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_CSV_ROWS = 2000

_REQUIRED_COLUMNS = frozenset({"observation_key", "platform_code", "title", "observed_at"})
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class CsvRowError(BaseModel):
    """Actionable row-level validation error."""

    row_number: int
    observation_key: str | None = None
    reason: str
    kind: str = "validation_error"


class ParsedCsvRow(BaseModel):
    """Validated CSV row ready for competitor resolution and persistence."""

    row_number: int
    observation_key: str
    competitor_id: uuid.UUID | None = None
    competitor_external_id: str | None = None
    competitor_domain: str | None = None
    platform_code: str
    external_listing_id: str | None = None
    title: str
    listing_url: str | None = None
    category: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    asking_price: str | None = None  # exact Decimal string
    currency: str | None = None
    price_type: str = "asking"
    availability_status: str | None = None
    observed_at: str  # ISO-8601 tz-aware
    collected_at: str  # ISO-8601 tz-aware
    source_ref: str | None = None
    is_synthetic: bool = False


class CsvParseResult(BaseModel):
    """Result of pure CSV parsing (no database writes)."""

    filename_sanitised: str
    file_checksum_sha256: str
    total_rows: int
    accepted_rows: list[ParsedCsvRow] = Field(default_factory=list)
    errors: list[CsvRowError] = Field(default_factory=list)
    duplicate_in_file_count: int = 0
    contains_synthetic_data: bool = False


def sanitise_filename(filename: str) -> str:
    """Strip path components and unsafe characters from an uploaded filename."""
    base = filename.replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    return (cleaned or "import.csv")[:255]


def _parse_iso_tz(value: str, field_name: str) -> datetime:
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware.")
    return dt.astimezone(UTC)


def _parse_bool(value: str) -> bool:
    low = value.strip().lower()
    if low in ("", "false", "0", "no"):
        return False
    if low in ("true", "1", "yes"):
        return True
    raise ValueError(f"Invalid boolean value: {value!r}")


def parse_competitor_csv(
    raw_bytes: bytes,
    *,
    filename: str = "import.csv",
    default_collected_at: datetime | None = None,
) -> CsvParseResult:
    """Strictly parse and validate UTF-8 CSV bytes into structured rows and errors."""
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise ValueError(f"CSV file exceeds maximum size of {MAX_CSV_BYTES} bytes.")

    checksum = hashlib.sha256(raw_bytes).hexdigest()
    safe_name = sanitise_filename(filename)

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be valid UTF-8.") from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file is missing a header row.")

    headers = {h.strip() for h in reader.fieldnames if h is not None}
    missing = sorted(_REQUIRED_COLUMNS - headers)
    if missing:
        raise ValueError(f"CSV file is missing required columns: {', '.join(missing)}.")

    collected_default = (default_collected_at or datetime.now(UTC)).astimezone(UTC)
    accepted: list[ParsedCsvRow] = []
    errors: list[CsvRowError] = []
    seen_keys: set[str] = set()
    dup_count = 0
    total_rows = 0
    has_synth = False

    for row_num, raw_row in enumerate(reader, start=2):
        total_rows += 1
        if total_rows > MAX_CSV_ROWS:
            raise ValueError(f"CSV file exceeds maximum of {MAX_CSV_ROWS} rows.")

        row = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        obs_key = row.get("observation_key", "") or None

        try:
            if not obs_key:
                raise ValueError("observation_key is required.")
            if obs_key in seen_keys:
                dup_count += 1
                errors.append(
                    CsvRowError(
                        row_number=row_num,
                        observation_key=obs_key,
                        reason=f"Duplicate observation_key within CSV: {obs_key!r}.",
                        kind="duplicate_in_file",
                    )
                )
                continue
            seen_keys.add(obs_key)

            platform_code = normalize_platform_code(row.get("platform_code", ""))
            title = row.get("title", "")
            if not title:
                raise ValueError("title is required.")
            if len(title) > 512:
                raise ValueError("title exceeds 512 characters.")

            observed_at_raw = row.get("observed_at", "")
            if not observed_at_raw:
                raise ValueError("observed_at is required.")
            observed_at = _parse_iso_tz(observed_at_raw, "observed_at")

            collected_raw = row.get("collected_at", "")
            collected_at = (
                _parse_iso_tz(collected_raw, "collected_at") if collected_raw else collected_default
            )

            comp_id_raw = row.get("competitor_id", "")
            comp_id = uuid.UUID(comp_id_raw) if comp_id_raw else None
            comp_ext = row.get("competitor_external_id", "") or None
            comp_dom = normalize_domain(row.get("competitor_domain", "") or None)

            if comp_id is None and comp_ext is None and comp_dom is None:
                raise ValueError(
                    "Provide at least one of competitor_id, competitor_external_id, "
                    "or competitor_domain."
                )

            price_type = (row.get("price_type", "") or "asking").lower()
            if price_type not in ("asking", "unknown"):
                raise ValueError(f"Invalid price_type: {price_type!r}.")

            price_raw = row.get("asking_price", "")
            asking_price: str | None = None
            if price_raw:
                try:
                    dec = Decimal(price_raw)
                except InvalidOperation as exc:
                    raise ValueError(f"Invalid asking_price decimal: {price_raw!r}.") from exc
                if not dec.is_finite() or dec < Decimal("0"):
                    raise ValueError(
                        f"asking_price must be finite and non-negative: {price_raw!r}."
                    )
                if price_type == "unknown":
                    raise ValueError("asking_price must be empty when price_type is 'unknown'.")
                asking_price = str(dec)

            currency = validate_iso_currency(row.get("currency", "") or None)
            if asking_price is not None and currency is None:
                raise ValueError("currency is required when asking_price is provided.")

            listing_url = validate_url(row.get("listing_url", "") or None)

            attrs_raw = row.get("attributes_json", "")
            attrs: dict[str, Any] = {}
            if attrs_raw:
                parsed_attrs = json.loads(attrs_raw)
                if not isinstance(parsed_attrs, dict):
                    raise ValueError("attributes_json must be a JSON object.")
                attrs = validate_bounded_metadata(parsed_attrs, field_name="attributes_json")

            is_synth = _parse_bool(row.get("is_synthetic", ""))
            if is_synth:
                has_synth = True

            accepted.append(
                ParsedCsvRow(
                    row_number=row_num,
                    observation_key=obs_key,
                    competitor_id=comp_id,
                    competitor_external_id=comp_ext,
                    competitor_domain=comp_dom,
                    platform_code=platform_code,
                    external_listing_id=row.get("external_listing_id", "") or None,
                    title=title,
                    listing_url=listing_url,
                    category=row.get("category", "") or None,
                    attributes=attrs,
                    asking_price=asking_price,
                    currency=currency,
                    price_type=price_type,
                    availability_status=row.get("availability_status", "") or None,
                    observed_at=observed_at.isoformat(),
                    collected_at=collected_at.isoformat(),
                    source_ref=row.get("source_ref", "") or None,
                    is_synthetic=is_synth,
                )
            )
        except Exception as exc:
            errors.append(
                CsvRowError(
                    row_number=row_num,
                    observation_key=obs_key,
                    reason=str(exc),
                    kind="validation_error",
                )
            )

    return CsvParseResult(
        filename_sanitised=safe_name,
        file_checksum_sha256=checksum,
        total_rows=total_rows,
        accepted_rows=accepted,
        errors=errors,
        duplicate_in_file_count=dup_count,
        contains_synthetic_data=has_synth,
    )
