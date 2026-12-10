"""Contract tests for GoogleTrendsCSVProvider (<1 -> 0.5 imputation & relative_index)."""

from __future__ import annotations

from mip.providers.base import NormalisedObservationRecord
from mip.providers.google_trends_csv import GoogleTrendsCSVProvider, parse_google_trends_csv

_SAMPLE_CSV = b"""Category: All categories

Week,botanical posters: (United States),minimalist mug: (United States)
2026-11-01,82,<1
2026-11-08,90,14
"""


def test_google_trends_csv_preserves_metadata_sha256_and_imputes_below_one() -> None:
    raw = parse_google_trends_csv(_SAMPLE_CSV, country_code="US", filename="trends.csv")
    assert len(raw.source_metadata["file_sha256"]) == 64
    assert raw.source_metadata["header_metadata"] == ["Category: All categories"]

    provider = GoogleTrendsCSVProvider()
    norm = provider.normalise(raw)
    assert len(norm) == 4
    assert all(isinstance(n, NormalisedObservationRecord) for n in norm)
    assert all(n.metric_scale == "relative_index" for n in norm)  # type: ignore[union-attr]

    mug_nov1 = next(
        n
        for n in norm
        if isinstance(n, NormalisedObservationRecord)
        and n.keyword == "minimalist mug"
        and n.observed_at.day == 1
    )
    assert mug_nov1.value == 0.5
