"""Orchestration service for Phase 6.3.2 Competitive Intelligence persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mip.competitors.metrics import compute_identity_key
from mip.competitors.models import CompetitorIdentity, ListingObservation, PriceType
from mip.competitors.validation import slugify_name, validate_bounded_metadata
from mip.storage.competitors_repo import (
    create_competitor,
    create_observation,
    find_competitors_by_identity_key,
    get_competitor,
)
from mip.storage.models.competitors import (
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
