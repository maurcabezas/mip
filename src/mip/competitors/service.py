"""Orchestration service for Phase 6.3.2 Competitive Intelligence persistence."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mip.competitors.csv_import import CsvRowError, ParsedCsvRow, parse_competitor_csv
from mip.competitors.landscape import LandscapeScope, build_landscape_snapshot
from mip.competitors.metrics import compute_identity_key
from mip.competitors.models import CompetitorIdentity, ListingObservation, PriceType
from mip.competitors.validation import slugify_name, validate_bounded_metadata
from mip.storage.base import utc_now
from mip.storage.competitors_repo import (
    create_competitor,
    create_csv_import,
    create_landscape_snapshot,
    create_observation,
    find_competitors_by_identity_key,
    find_existing_observation_keys,
    get_competitor,
    get_csv_import_for_update,
    load_landscape_source_records,
)
from mip.storage.models.competitors import (
    CompetitiveLandscapeSnapshotRecord,
    CompetitorCsvImportRecord,
    CompetitorListingObservationRecord,
    CompetitorRecord,
)


class CompetitorConflictError(ValueError):
    """Raised on duplicate confirmed identity key or duplicate observation key."""


class CompetitorNotFoundError(LookupError):
    """Raised when the requested competitor record does not exist."""


async def register_competitor(
    session: AsyncSession,
    identity: CompetitorIdentity,
) -> tuple[CompetitorRecord, list[CompetitorRecord]]:
    """Register a competitor using pure identity rules without silent name merging."""
    validate_bounded_metadata(dict(identity.metadata), field_name="metadata")
    id_key = compute_identity_key(identity)
    existing = await find_competitors_by_identity_key(session, id_key.key)

    if id_key.confirmed_identity and existing:
        raise CompetitorConflictError(f"Confirmed competitor identity already exists: {id_key.key}")

    potential_duplicates = existing if not id_key.confirmed_identity else []
    slug = slugify_name(identity.canonical_name)

    try:
        record = await create_competitor(
            session,
            identity_key=id_key.key,
            match_kind=id_key.match_kind,
            confirmed_identity=id_key.confirmed_identity,
            canonical_name=identity.canonical_name,
            slug=slug,
            platform_code=identity.platform_code,
            external_id=identity.external_id,
            normalized_domain=identity.normalized_domain,
            website_url=identity.website_url,
            metadata_json=dict(identity.metadata),
        )
    except IntegrityError as exc:
        raise CompetitorConflictError(
            f"Confirmed competitor identity already exists: {id_key.key}"
        ) from exc

    return record, potential_duplicates


async def append_observation(
    session: AsyncSession,
    competitor_id: uuid.UUID,
    *,
    observation_key: str,
    external_listing_id: str | None,
    title: str,
    listing_url: str | None,
    category: str | None,
    attributes: dict[str, Any],
    asking_price: Decimal | None,
    currency: str | None,
    price_type: PriceType,
    availability_status: str | None,
    observed_at: datetime,
    collected_at: datetime,
    source_type: str,
    source_ref: str,
    is_synthetic: bool,
) -> CompetitorListingObservationRecord:
    """Validate via pure ListingObservation and append an immutable record."""
    validate_bounded_metadata(dict(attributes), field_name="attributes")
    competitor = await get_competitor(session, competitor_id)
    if competitor is None:
        raise CompetitorNotFoundError(f"Competitor {competitor_id} not found.")

    # Reuse pure domain validation rules
    validated = ListingObservation(
        observation_id=observation_key,
        competitor_key=competitor.identity_key,
        external_listing_id=external_listing_id,
        title=title,
        listing_url=listing_url,
        category=category,
        attributes=attributes,
        asking_price=float(asking_price) if asking_price is not None else None,
        currency=currency,
        price_type=price_type,
        availability_status=availability_status,
        observed_at=observed_at,
        collected_at=collected_at,
        source_type=source_type,
        source_ref=source_ref,
        is_synthetic=is_synthetic,
    )

    try:
        return await create_observation(
            session,
            observation_key=validated.observation_id,
            competitor_id=competitor.id,
            platform_code=competitor.platform_code,
            external_listing_id=validated.external_listing_id,
            title=validated.title,
            listing_url=validated.listing_url,
            category=validated.category,
            attributes_json=dict(validated.attributes),
            asking_price=asking_price,
            currency=validated.currency,
            price_type=validated.price_type,
            availability_status=validated.availability_status,
            observed_at=validated.observed_at,
            collected_at=validated.collected_at,
            source_type=validated.source_type,
            source_ref=validated.source_ref,
            is_synthetic=validated.is_synthetic,
        )
    except IntegrityError as exc:
        raise CompetitorConflictError(
            f"Observation with key {observation_key!r} already exists."
        ) from exc


class CsvImportNotFoundError(LookupError):
    """Raised when a requested CSV import record does not exist."""


class CsvImportConflictError(ValueError):
    """Raised when attempting to confirm an already-confirmed CSV import."""


async def _resolve_competitor_for_row(
    session: AsyncSession,
    row: ParsedCsvRow,
) -> CompetitorRecord | None:
    """Resolve a CSV row to an existing confirmed competitor (never by name)."""
    if row.competitor_id is not None:
        comp = await get_competitor(session, row.competitor_id)
        if comp is None or comp.platform_code != row.platform_code:
            return None
        return comp
    if row.competitor_external_id:
        key = f"{row.platform_code}:id:{row.competitor_external_id.strip()}"
        matches = [
            c for c in await find_competitors_by_identity_key(session, key) if c.confirmed_identity
        ]
        return matches[0] if len(matches) == 1 else None
    if row.competitor_domain:
        key = f"{row.platform_code}:domain:{row.competitor_domain}"
        matches = [
            c for c in await find_competitors_by_identity_key(session, key) if c.confirmed_identity
        ]
        return matches[0] if len(matches) == 1 else None
    return None


async def preview_csv_import(
    session: AsyncSession,
    raw_bytes: bytes,
    *,
    filename: str = "import.csv",
    created_by: str | None = None,
) -> CompetitorCsvImportRecord:
    """Parse CSV and persist a preview record without writing any observations."""
    parsed = parse_competitor_csv(raw_bytes, filename=filename)
    existing_keys = await find_existing_observation_keys(
        session, [r.observation_key for r in parsed.accepted_rows]
    )

    ready_payload: list[dict[str, Any]] = []
    errors: list[CsvRowError] = list(parsed.errors)
    dup_count = parsed.duplicate_in_file_count

    for row in parsed.accepted_rows:
        if row.observation_key in existing_keys:
            dup_count += 1
            errors.append(
                CsvRowError(
                    row_number=row.row_number,
                    observation_key=row.observation_key,
                    reason=f"Observation key already exists in database: {row.observation_key!r}.",
                    kind="duplicate_existing",
                )
            )
            continue
        comp = await _resolve_competitor_for_row(session, row)
        if comp is None:
            errors.append(
                CsvRowError(
                    row_number=row.row_number,
                    observation_key=row.observation_key,
                    reason="No matching existing confirmed competitor found for platform.",
                    kind="unknown_competitor",
                )
            )
            continue
        item = row.model_dump(mode="json")
        item["resolved_competitor_id"] = str(comp.id)
        ready_payload.append(item)

    return await create_csv_import(
        session,
        filename_sanitised=parsed.filename_sanitised,
        file_checksum_sha256=parsed.file_checksum_sha256,
        total_rows=parsed.total_rows,
        accepted_count=len(ready_payload),
        rejected_count=len(errors),
        duplicate_count=dup_count,
        contains_synthetic_data=parsed.contains_synthetic_data,
        created_by=created_by,
        preview_payload_json=ready_payload,
        row_errors_json=[e.model_dump(mode="json") for e in errors],
    )


async def confirm_csv_import(
    session: AsyncSession,
    import_id: uuid.UUID,
) -> CompetitorCsvImportRecord:
    """Atomically lock the import record, insert accepted observations, and mark confirmed."""
    imp = await get_csv_import_for_update(session, import_id)
    if imp is None:
        raise CsvImportNotFoundError(f"CSV import {import_id} not found.")
    if imp.status == "confirmed":
        raise CsvImportConflictError(f"CSV import {import_id} has already been confirmed.")

    for item in imp.preview_payload_json:
        comp_id = uuid.UUID(str(item["resolved_competitor_id"]))
        obs_at = datetime.fromisoformat(str(item["observed_at"]))
        col_at = datetime.fromisoformat(str(item["collected_at"]))
        price_str = item.get("asking_price")
        asking_price = Decimal(str(price_str)) if price_str is not None else None
        source_ref = str(item.get("source_ref") or f"csv:{imp.id}:row:{item['row_number']}")
        try:
            await create_observation(
                session,
                observation_key=str(item["observation_key"]),
                competitor_id=comp_id,
                platform_code=str(item["platform_code"]),
                external_listing_id=item.get("external_listing_id"),
                title=str(item["title"]),
                listing_url=item.get("listing_url"),
                category=item.get("category"),
                attributes_json=dict(item.get("attributes") or {}),
                asking_price=asking_price,
                currency=item.get("currency"),
                price_type=str(item.get("price_type") or "asking"),
                availability_status=item.get("availability_status"),
                observed_at=obs_at,
                collected_at=col_at,
                source_type="csv_import",
                source_ref=source_ref[:255],
                is_synthetic=bool(item.get("is_synthetic", False)),
            )
        except IntegrityError as exc:
            raise CompetitorConflictError(
                f"Observation key {item['observation_key']!r} conflicted during confirmation."
            ) from exc

    imp.status = "confirmed"
    imp.confirmed_at = utc_now()
    await session.flush()
    return imp


MAX_LANDSCAPE_COMPETITORS = 200
MAX_LANDSCAPE_OBSERVATIONS = 20_000


async def create_and_persist_landscape_snapshot(
    session: AsyncSession,
    *,
    platform_code: str | None = None,
    category: str | None = None,
    competitor_ids: list[uuid.UUID] | None = None,
    observed_after: datetime | None = None,
    observed_before: datetime | None = None,
    created_by: str | None = None,
) -> CompetitiveLandscapeSnapshotRecord:
    """Build and persist an immutable Competitive Landscape Snapshot."""
    if (
        observed_after is not None
        and observed_before is not None
        and observed_after > observed_before
    ):
        raise ValueError("observed_after must be <= observed_before.")
    if competitor_ids is not None and len(competitor_ids) > MAX_LANDSCAPE_COMPETITORS:
        raise ValueError(
            f"Too many competitors requested ({len(competitor_ids)} > {MAX_LANDSCAPE_COMPETITORS})."
        )

    rows = await load_landscape_source_records(
        session,
        platform_code=platform_code,
        category=category,
        competitor_ids=competitor_ids,
        observed_after=observed_after,
        observed_before=observed_before,
        max_observations=MAX_LANDSCAPE_OBSERVATIONS,
    )
    if len(rows) > MAX_LANDSCAPE_OBSERVATIONS:
        raise ValueError(
            f"Scope exceeds maximum of {MAX_LANDSCAPE_OBSERVATIONS} observations; narrow filters."
        )

    comp_ids_seen = sorted({str(comp.id) for _, comp in rows})
    if len(comp_ids_seen) > MAX_LANDSCAPE_COMPETITORS:
        raise ValueError(
            f"Scope includes {len(comp_ids_seen)} competitors "
            f"(max {MAX_LANDSCAPE_COMPETITORS}); narrow filters."
        )

    domain_obs: list[ListingObservation] = []
    source_obs_ids: list[str] = []
    source_import_ids: set[str] = set()
    comp_keys: set[str] = set()

    for obs, comp in rows:
        source_obs_ids.append(str(obs.id))
        comp_keys.add(comp.identity_key)
        if obs.source_type == "csv_import" and obs.source_ref.startswith("csv:"):
            parts = obs.source_ref.split(":")
            if len(parts) >= 2 and parts[1]:
                source_import_ids.add(parts[1])
        domain_obs.append(
            ListingObservation(
                observation_id=obs.observation_key,
                competitor_key=comp.identity_key,
                external_listing_id=obs.external_listing_id,
                title=obs.title,
                listing_url=obs.listing_url,
                category=obs.category,
                attributes=dict(obs.attributes_json),
                asking_price=float(obs.asking_price) if obs.asking_price is not None else None,
                currency=obs.currency,
                price_type=cast(PriceType, obs.price_type),
                availability_status=obs.availability_status,
                observed_at=obs.observed_at,
                collected_at=obs.collected_at,
                source_type=obs.source_type,
                source_ref=obs.source_ref,
                is_synthetic=obs.is_synthetic,
            )
        )

    scope = LandscapeScope(
        platform_code=platform_code.strip().lower() if platform_code else None,
        category=category,
        competitor_keys=sorted(comp_keys),
        observed_after=observed_after,
        observed_before=observed_before,
    )
    snapshot = build_landscape_snapshot(
        domain_obs,
        scope=scope,
        generated_at=utc_now(),
    )
    result_dict = snapshot.model_dump(mode="json")
    canonical_json = json.dumps(result_dict, sort_keys=True, separators=(",", ":"))
    checksum = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    return await create_landscape_snapshot(
        session,
        snapshot_version=snapshot.snapshot_version,
        platform_code=scope.platform_code,
        category=scope.category,
        confidence=snapshot.confidence.level,
        data_origin=snapshot.provenance.data_origin,
        contains_synthetic_data=snapshot.provenance.contains_synthetic_data,
        contains_real_data=snapshot.provenance.contains_real_data,
        competitor_count=snapshot.competitor_count,
        observation_count=snapshot.observation_count,
        result_checksum_sha256=checksum,
        scope_json=scope.model_dump(mode="json"),
        source_competitor_ids=comp_ids_seen,
        source_observation_ids=source_obs_ids,
        source_import_ids=sorted(source_import_ids),
        result_json=result_dict,
        created_by=created_by,
    )
