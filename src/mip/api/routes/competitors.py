"""Authenticated Phase 6.3.2 Competitive Intelligence API routes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from mip.api.dependencies import get_db_session
from mip.api.schemas.competitors import (
    CompetitorResponse,
    CreateCompetitorRequest,
    CreateCompetitorResponse,
    CreateLandscapeSnapshotRequest,
    CreateObservationRequest,
    CsvImportPreviewRequest,
    CsvImportResponse,
    LandscapeSnapshotResponse,
    ObservationResponse,
)
from mip.api.security import AuthContext, require_auth
from mip.competitors.export import export_landscape_json, export_landscape_markdown
from mip.competitors.landscape import CompetitiveLandscapeSnapshot
from mip.competitors.models import CompetitorIdentity, IdentityMatchKind
from mip.competitors.service import (
    CompetitorConflictError,
    CompetitorNotFoundError,
    CsvImportConflictError,
    CsvImportNotFoundError,
    append_observation,
    confirm_csv_import,
    create_and_persist_landscape_snapshot,
    preview_csv_import,
    register_competitor,
)
from mip.storage.competitors_repo import (
    count_observations_for_competitor,
    get_competitor,
    get_csv_import,
    get_landscape_snapshot,
    list_competitors,
    list_csv_imports,
    list_landscape_snapshots,
    list_observations,
)
from mip.storage.models.competitors import (
    CompetitiveLandscapeSnapshotRecord,
    CompetitorCsvImportRecord,
    CompetitorListingObservationRecord,
    CompetitorRecord,
)

router = APIRouter(
    prefix="/api/v1/competitors",
    tags=["competitors"],
    dependencies=[Depends(require_auth)],
)


def _competitor_to_response(
    rec: CompetitorRecord, *, observation_count: int | None = None
) -> CompetitorResponse:
    return CompetitorResponse(
        id=rec.id,
        identity_key=rec.identity_key,
        match_kind=cast(IdentityMatchKind, rec.match_kind),
        confirmed_identity=rec.confirmed_identity,
        canonical_name=rec.canonical_name,
        slug=rec.slug,
        platform_code=rec.platform_code,
        external_id=rec.external_id,
        normalized_domain=rec.normalized_domain,
        website_url=rec.website_url,
        metadata=dict(rec.metadata_json),
        observation_count=observation_count,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _obs_to_response(rec: CompetitorListingObservationRecord) -> ObservationResponse:
    return ObservationResponse(
        id=rec.id,
        observation_key=rec.observation_key,
        competitor_id=rec.competitor_id,
        platform_code=rec.platform_code,
        external_listing_id=rec.external_listing_id,
        title=rec.title,
        listing_url=rec.listing_url,
        category=rec.category,
        attributes=dict(rec.attributes_json),
        asking_price=rec.asking_price,
        currency=rec.currency,
        price_type=cast(Literal["asking", "unknown"], rec.price_type),
        availability_status=rec.availability_status,
        observed_at=rec.observed_at,
        collected_at=rec.collected_at,
        source_type=rec.source_type,
        source_ref=rec.source_ref,
        is_synthetic=rec.is_synthetic,
        created_at=rec.created_at,
    )


@router.post(
    "",
    response_model=CreateCompetitorResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_competitor_endpoint(
    body: CreateCompetitorRequest,
    session: AsyncSession = Depends(get_db_session),
) -> CreateCompetitorResponse:
    """Register a competitor identity without silently merging name-only matches."""
    try:
        identity = CompetitorIdentity(
            canonical_name=body.canonical_name,
            platform_code=body.platform_code,
            external_id=body.external_id,
            normalized_domain=body.normalized_domain,
            website_url=body.website_url,
            metadata=body.metadata,
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    try:
        rec, duplicates = await register_competitor(session, identity)
    except CompetitorConflictError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    await session.commit()
    return CreateCompetitorResponse(
        competitor=_competitor_to_response(rec),
        potential_duplicates=[_competitor_to_response(d) for d in duplicates],
    )


@router.get("", response_model=list[CompetitorResponse])
async def list_competitors_endpoint(
    platform_code: str | None = Query(default=None),
    confirmed_identity: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[CompetitorResponse]:
    """List registered competitors with filtering and deterministic pagination."""
    rows = await list_competitors(
        session,
        platform_code=platform_code,
        confirmed_identity=confirmed_identity,
        limit=limit,
        offset=offset,
    )
    return [_competitor_to_response(r) for r in rows]


def _import_to_response(rec: CompetitorCsvImportRecord) -> CsvImportResponse:
    return CsvImportResponse(
        id=rec.id,
        filename_sanitised=rec.filename_sanitised,
        file_checksum_sha256=rec.file_checksum_sha256,
        status=cast(Literal["previewed", "confirmed"], rec.status),
        total_rows=rec.total_rows,
        accepted_count=rec.accepted_count,
        rejected_count=rec.rejected_count,
        duplicate_count=rec.duplicate_count,
        contains_synthetic_data=rec.contains_synthetic_data,
        created_by=rec.created_by,
        row_errors=list(rec.row_errors_json),
        created_at=rec.created_at,
        confirmed_at=rec.confirmed_at,
    )


@router.post(
    "/imports/preview",
    response_model=CsvImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def preview_csv_import_endpoint(
    body: CsvImportPreviewRequest,
    principal: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> CsvImportResponse:
    """Validate and preview a competitor CSV import without writing observations."""
    try:
        rec = await preview_csv_import(
            session,
            body.csv_content.encode("utf-8"),
            filename=body.filename,
            created_by=principal.actor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await session.commit()
    return _import_to_response(rec)


@router.get("/imports", response_model=list[CsvImportResponse])
async def list_csv_imports_endpoint(
    status_filter: Literal["previewed", "confirmed"] | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[CsvImportResponse]:
    """List CSV import records newest first."""
    rows = await list_csv_imports(session, status=status_filter, limit=limit, offset=offset)
    return [_import_to_response(r) for r in rows]


@router.get("/imports/{import_id}", response_model=CsvImportResponse)
async def get_csv_import_endpoint(
    import_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> CsvImportResponse:
    """Retrieve a single CSV import preview or confirmation summary."""
    rec = await get_csv_import(session, import_id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CSV import not found.")
    return _import_to_response(rec)


@router.post("/imports/{import_id}/confirm", response_model=CsvImportResponse)
async def confirm_csv_import_endpoint(
    import_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> CsvImportResponse:
    """Atomically lock and confirm a previewed CSV import."""
    try:
        rec = await confirm_csv_import(session, import_id)
    except CsvImportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (CsvImportConflictError, CompetitorConflictError) as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return _import_to_response(rec)


def _landscape_to_response(
    rec: CompetitiveLandscapeSnapshotRecord,
) -> LandscapeSnapshotResponse:
    return LandscapeSnapshotResponse(
        id=rec.id,
        snapshot_version=rec.snapshot_version,
        platform_code=rec.platform_code,
        category=rec.category,
        confidence=cast(Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"], rec.confidence),
        data_origin=cast(Literal["synthetic_only", "real_only", "mixed"], rec.data_origin),
        contains_synthetic_data=rec.contains_synthetic_data,
        contains_real_data=rec.contains_real_data,
        competitor_count=rec.competitor_count,
        observation_count=rec.observation_count,
        result_checksum_sha256=rec.result_checksum_sha256,
        scope=dict(rec.scope_json),
        source_competitor_ids=list(rec.source_competitor_ids_json),
        source_observation_ids=list(rec.source_observation_ids_json),
        source_import_ids=list(rec.source_import_ids_json),
        result=CompetitiveLandscapeSnapshot.model_validate(rec.result_json),
        created_by=rec.created_by,
        created_at=rec.created_at,
    )


@router.post(
    "/landscapes",
    response_model=LandscapeSnapshotResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_landscape_snapshot_endpoint(
    body: CreateLandscapeSnapshotRequest,
    principal: AuthContext = Depends(require_auth),
    session: AsyncSession = Depends(get_db_session),
) -> LandscapeSnapshotResponse:
    """Build and persist an immutable competitive landscape snapshot."""
    try:
        rec = await create_and_persist_landscape_snapshot(
            session,
            platform_code=body.platform_code,
            category=body.category,
            competitor_ids=body.competitor_ids,
            observed_after=body.observed_after,
            observed_before=body.observed_before,
            created_by=principal.actor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await session.commit()
    return _landscape_to_response(rec)


@router.get("/landscapes", response_model=list[LandscapeSnapshotResponse])
async def list_landscape_snapshots_endpoint(
    platform_code: str | None = Query(default=None),
    data_origin: Literal["synthetic_only", "real_only", "mixed"] | None = Query(default=None),
    confidence: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[LandscapeSnapshotResponse]:
    """List immutable competitive landscape snapshots newest first."""
    rows = await list_landscape_snapshots(
        session,
        platform_code=platform_code,
        data_origin=data_origin,
        confidence=confidence,
        limit=limit,
        offset=offset,
    )
    return [_landscape_to_response(r) for r in rows]


@router.get("/landscapes/{snapshot_id}", response_model=LandscapeSnapshotResponse)
async def get_landscape_snapshot_endpoint(
    snapshot_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> LandscapeSnapshotResponse:
    """Retrieve a single immutable competitive landscape snapshot."""
    rec = await get_landscape_snapshot(session, snapshot_id)
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Landscape snapshot not found."
        )
    return _landscape_to_response(rec)


@router.get("/landscapes/{snapshot_id}/export")
async def export_landscape_snapshot_endpoint(
    snapshot_id: uuid.UUID,
    export_format: Literal["json", "markdown"] = Query(default="json", alias="format"),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Export a persisted immutable landscape snapshot without recalculating metrics."""
    rec = await get_landscape_snapshot(session, snapshot_id)
    if rec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Landscape snapshot not found."
        )
    snap = CompetitiveLandscapeSnapshot.model_validate(rec.result_json)
    short_id = str(rec.id)[:8]
    if export_format == "markdown":
        content = export_landscape_markdown(
            snapshot_id=rec.id,
            result_checksum_sha256=rec.result_checksum_sha256,
            snapshot=snap,
            source_competitor_ids=list(rec.source_competitor_ids_json),
            source_observation_ids=list(rec.source_observation_ids_json),
            source_import_ids=list(rec.source_import_ids_json),
            created_by=rec.created_by,
        )
        return Response(
            content=content,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="landscape-{short_id}.md"',
            },
        )
    content = export_landscape_json(
        snapshot_id=rec.id,
        result_checksum_sha256=rec.result_checksum_sha256,
        snapshot=snap,
        source_competitor_ids=list(rec.source_competitor_ids_json),
        source_observation_ids=list(rec.source_observation_ids_json),
        source_import_ids=list(rec.source_import_ids_json),
        created_by=rec.created_by,
    )
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="landscape-{short_id}.json"',
        },
    )


@router.get("/{competitor_id}", response_model=CompetitorResponse)
async def get_competitor_endpoint(
    competitor_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> CompetitorResponse:
    """Retrieve a single competitor identity with its total observation count."""
    rec = await get_competitor(session, competitor_id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found.")
    obs_count = await count_observations_for_competitor(session, competitor_id)
    return _competitor_to_response(rec, observation_count=obs_count)


@router.post(
    "/{competitor_id}/observations",
    response_model=ObservationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_observation_endpoint(
    competitor_id: uuid.UUID,
    body: CreateObservationRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ObservationResponse:
    """Append an immutable listing observation for a competitor."""
    try:
        rec = await append_observation(
            session,
            competitor_id,
            observation_key=body.observation_key,
            external_listing_id=body.external_listing_id,
            title=body.title,
            listing_url=body.listing_url,
            category=body.category,
            attributes=body.attributes,
            asking_price=body.asking_price,
            currency=body.currency,
            price_type=body.price_type,
            availability_status=body.availability_status,
            observed_at=body.observed_at,
            collected_at=body.collected_at,
            source_type=body.source_type,
            source_ref=body.source_ref,
            is_synthetic=body.is_synthetic,
        )
    except CompetitorNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CompetitorConflictError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    await session.commit()
    return _obs_to_response(rec)


@router.get("/{competitor_id}/observations", response_model=list[ObservationResponse])
async def list_observations_endpoint(
    competitor_id: uuid.UUID,
    source_type: str | None = Query(default=None),
    is_synthetic: bool | None = Query(default=None),
    observed_after: datetime | None = Query(default=None),
    observed_before: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[ObservationResponse]:
    """List append-only observations for a competitor newest first."""
    comp = await get_competitor(session, competitor_id)
    if comp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found.")
    rows = await list_observations(
        session,
        competitor_id,
        source_type=source_type,
        is_synthetic=is_synthetic,
        observed_after=observed_after,
        observed_before=observed_before,
        limit=limit,
        offset=offset,
    )
    return [_obs_to_response(r) for r in rows]
