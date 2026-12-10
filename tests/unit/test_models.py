"""Unit tests verifying ORM models, UTC timestamps, constraints, and partial indexes."""

from __future__ import annotations

from sqlalchemy import DateTime, Table

from mip.storage.models.audit import AuditEvent
from mip.storage.models.jobs import BackgroundJob


def test_audit_events_schema_and_utc() -> None:
    table = AuditEvent.__table__
    expected_cols = {
        "id",
        "actor",
        "action",
        "resource_type",
        "resource_id",
        "metadata_json",
        "occurred_at",
    }
    assert expected_cols <= set(table.columns.keys())
    occurred_col = table.c.occurred_at.type
    assert isinstance(occurred_col, DateTime)
    assert occurred_col.timezone is True


def test_background_jobs_constraints_and_partial_indexes() -> None:
    table = BackgroundJob.__table__
    assert isinstance(table, Table)
    index_names = {idx.name for idx in table.indexes}
    assert {
        "ix_background_jobs_claimable",
        "ix_background_jobs_stale_leases",
        "uq_background_jobs_idempotency_key",
    } <= index_names

    constraint_names = {c.name for c in table.constraints}
    assert {
        "ck_background_jobs_status",
        "ck_background_jobs_attempts_non_negative",
        "ck_background_jobs_max_attempts_positive",
    } <= constraint_names
