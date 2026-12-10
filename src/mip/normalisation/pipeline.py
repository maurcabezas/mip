"""Bronze-to-Silver normalisation pipeline with quarantine logging."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from mip.normalisation.quality import validate_content_evidence, validate_numerical_observation
from mip.providers.base import (
    BaseProvider,
    NormalisedContentEvidenceRecord,
    NormalisedObservationRecord,
    RawProviderRecord,
)
from mip.storage.base import utc_now
from mip.storage.evidence_repo import upsert_content_evidence
from mip.storage.models.observations import DataQualityRecord
from mip.storage.observations_repo import (
    get_or_create_keyword,
    get_or_create_market,
    insert_raw_observation,
    upsert_normalized_observation,
)


@dataclass
class BatchIngestStats:
    """Counters for a Bronze-to-Silver ingestion run."""

    items_raw: int = 0
    items_norm: int = 0
    items_skipped: int = 0
    items_quarantined: int = 0


async def process_raw_record(
    session: AsyncSession,
    *,
    provider: BaseProvider,
    provider_id: uuid.UUID,
    job_id: uuid.UUID,
    raw_record: RawProviderRecord,
    stats: BatchIngestStats,
) -> None:
    """Persist Bronze payload, run quality gates, and upsert Silver numerical/content rows."""
    raw_row = await insert_raw_observation(
        session, job_id=job_id, provider_id=provider_id, record=raw_record
    )
    stats.items_raw += 1

    try:
        normalised_items = provider.normalise(raw_record)
    except Exception as exc:  # noqa: BLE001
        session.add(
            DataQualityRecord(
                id=uuid.uuid4(),
                job_id=job_id,
                raw_id=raw_row.id,
                check_name="provider_normalise",
                severity="error",
                passed=False,
                details_json={"error": str(exc)},
                recorded_at=utc_now(),
            )
        )
        stats.items_quarantined += 1
        return

    for item in normalised_items:
        if isinstance(item, NormalisedObservationRecord):
            q = validate_numerical_observation(item)
            if not q.passed:
                session.add(
                    DataQualityRecord(
                        id=uuid.uuid4(),
                        job_id=job_id,
                        raw_id=raw_row.id,
                        check_name=q.check_name,
                        severity="error",
                        passed=False,
                        details_json={"reason": q.reason, "keyword": item.keyword},
                        recorded_at=utc_now(),
                    )
                )
                stats.items_quarantined += 1
                continue

            kw = await get_or_create_keyword(
                session, surface_form=item.keyword, language_code=item.language_code
            )
            mkt = await get_or_create_market(
                session, country_code=item.country_code, region_code=item.region_code
            )
            outcome = await upsert_normalized_observation(
                session,
                raw_id=raw_row.id,
                provider_id=provider_id,
                keyword_id=kw.id,
                market_id=mkt.id,
                record=item,
            )
            if outcome == "skipped":
                stats.items_skipped += 1
            else:
                stats.items_norm += 1

        elif isinstance(item, NormalisedContentEvidenceRecord):
            q = validate_content_evidence(item)
            if not q.passed:
                session.add(
                    DataQualityRecord(
                        id=uuid.uuid4(),
                        job_id=job_id,
                        raw_id=raw_row.id,
                        check_name=q.check_name,
                        severity="error",
                        passed=False,
                        details_json={"reason": q.reason, "entry_id": item.external_entry_id},
                        recorded_at=utc_now(),
                    )
                )
                stats.items_quarantined += 1
                continue

            inserted = await upsert_content_evidence(
                session,
                raw_id=raw_row.id,
                provider_id=provider_id,
                job_id=job_id,
                record=item,
            )
            if inserted:
                stats.items_norm += 1
            else:
                stats.items_skipped += 1
