"""PostgreSQL integration tests for Phase 6.3.3 CSV import preview & confirm."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mip.competitors.models import CompetitorIdentity
from mip.competitors.service import (
    CsvImportConflictError,
    confirm_csv_import,
    preview_csv_import,
    register_competitor,
)
from mip.storage.competitors_repo import count_observations_for_competitor


@pytest.mark.integration
@pytest.mark.asyncio
async def test_phase6_3_3_csv_preview_confirm_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        comp, _ = await register_competitor(
            session,
            CompetitorIdentity(
                canonical_name="Acme",
                platform_code="etsy",
                external_id="ext-csv-1",
            ),
        )
        await session.commit()
        comp_id = comp.id

        csv_bytes = (
            b"observation_key,competitor_external_id,platform_code,title,"
            b"asking_price,currency,price_type,observed_at\n"
            b"csv-k1,ext-csv-1,etsy,Tee 1,19.9900,USD,asking,2026-12-01T12:00:00Z\n"
            b"csv-k2,unknown-ext,etsy,Unknown,10.00,USD,asking,2026-12-01T12:00:00Z\n"
        )

        # Preview writes zero observations
        imp = await preview_csv_import(session, csv_bytes, filename="test.csv", created_by="tester")
        await session.commit()
        imp_id = imp.id
        assert imp.status == "previewed"
        assert imp.accepted_count == 1
        assert imp.rejected_count == 1
        assert await count_observations_for_competitor(session, comp_id) == 0

        # Confirm persists accepted observation atomically
        confirmed = await confirm_csv_import(session, imp_id)
        await session.commit()
        assert confirmed.status == "confirmed"
        assert confirmed.confirmed_at is not None
        assert await count_observations_for_competitor(session, comp_id) == 1

        # Re-confirming returns conflict
        with pytest.raises(CsvImportConflictError):
            await confirm_csv_import(session, imp_id)
        await session.rollback()
