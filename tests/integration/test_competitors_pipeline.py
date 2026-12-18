"""PostgreSQL integration tests for Phase 6.3.2 Competitive Intelligence persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.competitors.models import CompetitorIdentity
from mip.competitors.service import (
    CompetitorConflictError,
    append_observation,
    register_competitor,
)
from mip.storage.models.competitors import CompetitorRecord

_NOW = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_3_2_constraints_numeric_and_restrict_delete(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        # 1. Register confirmed identity
        c1, dups = await register_competitor(
            session,
            CompetitorIdentity(canonical_name="Acme", platform_code="etsy", external_id="ext-1"),
        )
        await session.commit()
        c1_id = c1.id
        assert dups == []

        # Duplicate confirmed identity -> CompetitorConflictError
        with pytest.raises(CompetitorConflictError):
            await register_competitor(
                session,
                CompetitorIdentity(
                    canonical_name="Acme", platform_code="etsy", external_id="ext-1"
                ),
            )
        await session.rollback()

        # 2. Name-only candidates can coexist (not silently merged)
        n1, n1_dups = await register_competitor(
            session, CompetitorIdentity(canonical_name="Botanical Shop", platform_code="etsy")
        )
        await session.commit()
        assert n1_dups == []

        n2, n2_dups = await register_competitor(
            session, CompetitorIdentity(canonical_name="Botanical Shop", platform_code="etsy")
        )
        await session.commit()
        assert n2.id != n1.id
        assert len(n2_dups) == 1

        # 3. Append immutable observation with NUMERIC precision
        obs = await append_observation(
            session,
            c1_id,
            observation_key="obs-key-1",
            external_listing_id="L1",
            title="Botanical Tee",
            listing_url="https://example.com/item",
            category="Apparel",
            attributes={"material": "cotton"},
            asking_price=Decimal("24.9900"),
            currency="USD",
            price_type="asking",
            availability_status="in_stock",
            observed_at=_NOW,
            collected_at=_NOW,
            source_type="manual",
            source_ref="batch-1",
            is_synthetic=False,
        )
        await session.commit()
        assert obs.asking_price == Decimal("24.9900")
        assert obs.platform_code == "etsy"

        # 4. Duplicate observation_key -> CompetitorConflictError
        with pytest.raises(CompetitorConflictError):
            await append_observation(
                session,
                c1_id,
                observation_key="obs-key-1",
                external_listing_id="L1",
                title="Dup",
                listing_url=None,
                category=None,
                attributes={},
                asking_price=Decimal("24.9900"),
                currency="USD",
                price_type="asking",
                availability_status=None,
                observed_at=_NOW,
                collected_at=_NOW,
                source_type="manual",
                source_ref="batch-1",
                is_synthetic=False,
            )
        await session.rollback()

        # 5. ON DELETE RESTRICT prevents deleting competitor with observations
        with pytest.raises(IntegrityError):
            await session.execute(delete(CompetitorRecord).where(CompetitorRecord.id == c1_id))
            await session.flush()
        await session.rollback()

        # 6. price_type='unknown' with non-null asking_price rejected by DB CHECK
        from mip.storage.models.competitors import CompetitorListingObservationRecord

        with pytest.raises(IntegrityError):
            session.add(
                CompetitorListingObservationRecord(
                    observation_key="bad-unknown-price",
                    competitor_id=c1_id,
                    platform_code="etsy",
                    title="Bad Price",
                    asking_price=Decimal("10.0000"),
                    currency="USD",
                    price_type="unknown",
                    observed_at=_NOW,
                    collected_at=_NOW,
                    source_type="manual",
                    source_ref="b1",
                    is_synthetic=False,
                )
            )
            await session.flush()
        await session.rollback()

        # 7. Platform mismatch rejected by composite FK
        with pytest.raises(IntegrityError):
            session.add(
                CompetitorListingObservationRecord(
                    observation_key="bad-platform",
                    competitor_id=c1_id,
                    platform_code="shopify",
                    title="Wrong Platform",
                    asking_price=None,
                    currency=None,
                    price_type="unknown",
                    observed_at=_NOW,
                    collected_at=_NOW,
                    source_type="manual",
                    source_ref="b1",
                    is_synthetic=False,
                )
            )
            await session.flush()
        await session.rollback()
