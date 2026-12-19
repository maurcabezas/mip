"""Unit tests for Phase 6.3.3 pure CSV parser and validator."""

from __future__ import annotations

import pytest

from mip.competitors.csv_import import (
    MAX_CSV_BYTES,
    parse_competitor_csv,
    sanitise_filename,
)


def test_sanitise_filename() -> None:
    assert sanitise_filename("../../evil/path/my file!.csv") == "my_file_.csv"
    assert sanitise_filename("   ") == "import.csv"


def test_parse_valid_csv_with_bom_and_decimal() -> None:
    csv_text = (
        "\ufeffobservation_key,competitor_external_id,platform_code,title,"
        "asking_price,currency,price_type,observed_at,is_synthetic,attributes_json\n"
        "k1,ext-1,etsy,Botanical Tee,24.9900,USD,asking,"
        '2026-12-01T12:00:00Z,true,"{""size"":""M""}"\n'
        "k2,ext-1,etsy,No Price,,,unknown,2026-12-01T12:00:00Z,false,\n"
    )
    res = parse_competitor_csv(csv_text.encode("utf-8"), filename="sample.csv")
    assert res.total_rows == 2
    assert len(res.accepted_rows) == 2
    assert res.errors == []
    assert res.contains_synthetic_data is True
    assert res.accepted_rows[0].asking_price == "24.9900"
    assert res.accepted_rows[1].asking_price is None
    assert res.accepted_rows[1].price_type == "unknown"


def test_parse_duplicates_and_validation_errors() -> None:
    csv_text = (
        "observation_key,competitor_external_id,platform_code,title,"
        "asking_price,currency,price_type,observed_at,attributes_json\n"
        "dup1,ext-1,etsy,Item 1,10.00,USD,asking,2026-12-01T12:00:00Z,\n"
        "dup1,ext-1,etsy,Item 1 dup,10.00,USD,asking,2026-12-01T12:00:00Z,\n"
        "bad-price,ext-1,etsy,Bad,-5.00,USD,asking,2026-12-01T12:00:00Z,\n"
        "bad-unk,ext-1,etsy,BadUnk,5.00,USD,unknown,2026-12-01T12:00:00Z,\n"
        'bad-secret,ext-1,etsy,Sec,,,unknown,2026-12-01T12:00:00Z,"{""api_key"":""x""}"\n'
    )
    res = parse_competitor_csv(csv_text.encode("utf-8"))
    assert len(res.accepted_rows) == 1
    assert res.duplicate_in_file_count == 1
    assert len(res.errors) == 4


def test_parse_limits_and_encoding() -> None:
    with pytest.raises(ValueError, match="maximum size"):
        parse_competitor_csv(b"a" * (MAX_CSV_BYTES + 1))

    with pytest.raises(ValueError, match="valid UTF-8"):
        parse_competitor_csv(b"\xff\xfe")

    with pytest.raises(ValueError, match="missing required columns"):
        parse_competitor_csv(b"foo,bar\n1,2\n")
