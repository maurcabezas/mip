"""Async repository for Phase 6.3.2 Competitive Intelligence persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mip.storage.base import utc_now
from mip.storage.models.competitors import (
    CompetitiveLandscapeSnapshotRecord,
    CompetitorCsvImportRecord,
    CompetitorListingObservationRecord,
    CompetitorRecord,
)


async def create_competitor(
    session: AsyncSession,
    *,
    identity_key: str,
    match_kind: str,
    confirmed_identity: bool,
    canonical_name: str,
    slug: str,
    platform_code: str,
    external_id: str | None,
    normalized_domain: str | None,
    website_url: str | None,
    metadata_json: dict[str, Any],
) -> CompetitorRecord:
    """Persist a new CompetitorRecord."""
    now = utc_now()
    rec = CompetitorRecord(
        id=uuid.uuid4(),
        identity_key=identity_key,
        match_kind=match_kind,
        confirmed_identity=confirmed_identity,
        canonical_name=canonical_name,
        slug=slug,
        platform_code=platform_code,
        external_id=external_id,
        normalized_domain=normalized_domain,
        website_url=website_url,
        metadata_json=metadata_json,
        created_at=now,
        updated_at=now,
    )
    session.add(rec)
    await session.flush()
    return rec


async def get_competitor(
    session: AsyncSession,
    competitor_id: uuid.UUID,
) -> CompetitorRecord | None:
    """Fetch a single CompetitorRecord by ID."""
    stmt = select(CompetitorRecord).where(CompetitorRecord.id == competitor_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def find_competitors_by_identity_key(
    session: AsyncSession,
    identity_key: str,
) -> list[CompetitorRecord]:
    """Find existing competitors matching an identity key (for duplicate flagging)."""
    stmt = (
        select(CompetitorRecord)
        .where(CompetitorRecord.identity_key == identity_key)
        .order_by(CompetitorRecord.created_at.desc(), CompetitorRecord.id.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_competitors(
    session: AsyncSession,
    *,
    platform_code: str | None = None,
    confirmed_identity: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CompetitorRecord]:
    """List competitors newest first with deterministic tie-breaker."""
    stmt = (
        select(CompetitorRecord)
        .order_by(CompetitorRecord.created_at.desc(), CompetitorRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if platform_code is not None:
        stmt = stmt.where(CompetitorRecord.platform_code == platform_code.strip().lower())
    if confirmed_identity is not None:
        stmt = stmt.where(CompetitorRecord.confirmed_identity == confirmed_identity)
    return list((await session.execute(stmt)).scalars().all())


async def count_observations_for_competitor(
    session: AsyncSession,
    competitor_id: uuid.UUID,
) -> int:
    """Count total persisted observations for a competitor."""
    stmt = (
        select(func.count())
        .select_from(CompetitorListingObservationRecord)
        .where(CompetitorListingObservationRecord.competitor_id == competitor_id)
    )
    return int((await session.execute(stmt)).scalar_one())


async def create_observation(
    session: AsyncSession,
    *,
    observation_key: str,
    competitor_id: uuid.UUID,
    platform_code: str,
    external_listing_id: str | None,
    title: str,
    listing_url: str | None,
    category: str | None,
    attributes_json: dict[str, Any],
    asking_price: Decimal | None,
    currency: str | None,
    price_type: str,
    availability_status: str | None,
    observed_at: datetime,
    collected_at: datetime,
    source_type: str,
    source_ref: str,
    is_synthetic: bool,
) -> CompetitorListingObservationRecord:
    """Append an immutable CompetitorListingObservationRecord."""
    rec = CompetitorListingObservationRecord(
        id=uuid.uuid4(),
        observation_key=observation_key,
        competitor_id=competitor_id,
        platform_code=platform_code,
        external_listing_id=external_listing_id,
        title=title,
        listing_url=listing_url,
        category=category,
        attributes_json=attributes_json,
        asking_price=asking_price,
        currency=currency,
        price_type=price_type,
        availability_status=availability_status,
        observed_at=observed_at,
        collected_at=collected_at,
        source_type=source_type,
        source_ref=source_ref,
        is_synthetic=is_synthetic,
        created_at=utc_now(),
    )
    session.add(rec)
    await session.flush()
    return rec


async def list_observations(
    session: AsyncSession,
    competitor_id: uuid.UUID,
    *,
    source_type: str | None = None,
    is_synthetic: bool | None = None,
    observed_after: datetime | None = None,
    observed_before: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CompetitorListingObservationRecord]:
    """List append-only observations newest first with deterministic tie-breaker."""
    stmt = (
        select(CompetitorListingObservationRecord)
        .where(CompetitorListingObservationRecord.competitor_id == competitor_id)
        .order_by(
            CompetitorListingObservationRecord.observed_at.desc(),
            CompetitorListingObservationRecord.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    if source_type is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.source_type == source_type)
    if is_synthetic is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.is_synthetic == is_synthetic)
    if observed_after is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.observed_at >= observed_after)
    if observed_before is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.observed_at <= observed_before)
    return list((await session.execute(stmt)).scalars().all())


async def find_existing_observation_keys(
    session: AsyncSession,
    keys: list[str],
) -> set[str]:
    """Return the subset of observation_keys that already exist."""
    if not keys:
        return set()
    stmt = select(CompetitorListingObservationRecord.observation_key).where(
        CompetitorListingObservationRecord.observation_key.in_(keys)
    )
    return set((await session.execute(stmt)).scalars().all())


async def create_csv_import(
    session: AsyncSession,
    *,
    filename_sanitised: str,
    file_checksum_sha256: str,
    total_rows: int,
    accepted_count: int,
    rejected_count: int,
    duplicate_count: int,
    contains_synthetic_data: bool,
    created_by: str | None,
    preview_payload_json: list[dict[str, Any]],
    row_errors_json: list[dict[str, Any]],
) -> CompetitorCsvImportRecord:
    """Persist a CSV import preview record."""
    rec = CompetitorCsvImportRecord(
        id=uuid.uuid4(),
        filename_sanitised=filename_sanitised,
        file_checksum_sha256=file_checksum_sha256,
        status="previewed",
        total_rows=total_rows,
        accepted_count=accepted_count,
        rejected_count=rejected_count,
        duplicate_count=duplicate_count,
        contains_synthetic_data=contains_synthetic_data,
        created_by=created_by,
        preview_payload_json=preview_payload_json,
        row_errors_json=row_errors_json,
        created_at=utc_now(),
    )
    session.add(rec)
    await session.flush()
    return rec


async def get_csv_import(
    session: AsyncSession,
    import_id: uuid.UUID,
) -> CompetitorCsvImportRecord | None:
    """Fetch a single CSV import record by ID."""
    stmt = select(CompetitorCsvImportRecord).where(CompetitorCsvImportRecord.id == import_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_csv_import_for_update(
    session: AsyncSession,
    import_id: uuid.UUID,
) -> CompetitorCsvImportRecord | None:
    """Fetch a CSV import record locked FOR UPDATE for atomic confirmation."""
    stmt = (
        select(CompetitorCsvImportRecord)
        .where(CompetitorCsvImportRecord.id == import_id)
        .with_for_update()
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_csv_imports(
    session: AsyncSession,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CompetitorCsvImportRecord]:
    """List CSV import records newest first with deterministic tie-breaker."""
    stmt = (
        select(CompetitorCsvImportRecord)
        .order_by(CompetitorCsvImportRecord.created_at.desc(), CompetitorCsvImportRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if status is not None:
        stmt = stmt.where(CompetitorCsvImportRecord.status == status)
    return list((await session.execute(stmt)).scalars().all())


async def load_landscape_source_records(
    session: AsyncSession,
    *,
    platform_code: str | None = None,
    category: str | None = None,
    competitor_ids: list[uuid.UUID] | None = None,
    observed_after: datetime | None = None,
    observed_before: datetime | None = None,
    max_observations: int = 20_000,
) -> list[tuple[CompetitorListingObservationRecord, CompetitorRecord]]:
    """Load bounded observations joined with their competitors in one query."""
    stmt = (
        select(CompetitorListingObservationRecord, CompetitorRecord)
        .join(
            CompetitorRecord,
            CompetitorRecord.id == CompetitorListingObservationRecord.competitor_id,
        )
        .order_by(
            CompetitorListingObservationRecord.observed_at.asc(),
            CompetitorListingObservationRecord.id.asc(),
        )
        .limit(max_observations + 1)
    )
    if platform_code is not None:
        stmt = stmt.where(
            CompetitorListingObservationRecord.platform_code == platform_code.strip().lower()
        )
    if category is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.category == category)
    if competitor_ids is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.competitor_id.in_(competitor_ids))
    if observed_after is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.observed_at >= observed_after)
    if observed_before is not None:
        stmt = stmt.where(CompetitorListingObservationRecord.observed_at <= observed_before)
    return [(obs, comp) for obs, comp in (await session.execute(stmt)).all()]


async def create_landscape_snapshot(
    session: AsyncSession,
    *,
    snapshot_version: str,
    platform_code: str | None,
    category: str | None,
    confidence: str,
    data_origin: str,
    contains_synthetic_data: bool,
    contains_real_data: bool,
    competitor_count: int,
    observation_count: int,
    result_checksum_sha256: str,
    scope_json: dict[str, Any],
    source_competitor_ids: list[str],
    source_observation_ids: list[str],
    source_import_ids: list[str],
    result_json: dict[str, Any],
    created_by: str | None,
) -> CompetitiveLandscapeSnapshotRecord:
    """Persist an immutable CompetitiveLandscapeSnapshotRecord."""
    rec = CompetitiveLandscapeSnapshotRecord(
        id=uuid.uuid4(),
        snapshot_version=snapshot_version,
        platform_code=platform_code,
        category=category,
        confidence=confidence,
        data_origin=data_origin,
        contains_synthetic_data=contains_synthetic_data,
        contains_real_data=contains_real_data,
        competitor_count=competitor_count,
        observation_count=observation_count,
        result_checksum_sha256=result_checksum_sha256,
        scope_json=scope_json,
        source_competitor_ids_json=source_competitor_ids,
        source_observation_ids_json=source_observation_ids,
        source_import_ids_json=source_import_ids,
        result_json=result_json,
        created_by=created_by,
        created_at=utc_now(),
    )
    session.add(rec)
    await session.flush()
    return rec


async def get_landscape_snapshot(
    session: AsyncSession,
    snapshot_id: uuid.UUID,
) -> CompetitiveLandscapeSnapshotRecord | None:
    """Retrieve a single landscape snapshot by ID."""
    stmt = select(CompetitiveLandscapeSnapshotRecord).where(
        CompetitiveLandscapeSnapshotRecord.id == snapshot_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_landscape_snapshots(
    session: AsyncSession,
    *,
    platform_code: str | None = None,
    data_origin: str | None = None,
    confidence: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CompetitiveLandscapeSnapshotRecord]:
    """List landscape snapshots newest first with deterministic tie-breaker."""
    stmt = (
        select(CompetitiveLandscapeSnapshotRecord)
        .order_by(
            CompetitiveLandscapeSnapshotRecord.created_at.desc(),
            CompetitiveLandscapeSnapshotRecord.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    if platform_code is not None:
        stmt = stmt.where(
            CompetitiveLandscapeSnapshotRecord.platform_code == platform_code.strip().lower()
        )
    if data_origin is not None:
        stmt = stmt.where(CompetitiveLandscapeSnapshotRecord.data_origin == data_origin)
    if confidence is not None:
        stmt = stmt.where(CompetitiveLandscapeSnapshotRecord.confidence == confidence)
    return list((await session.execute(stmt)).scalars().all())
