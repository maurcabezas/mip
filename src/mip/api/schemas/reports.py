"""Pydantic schemas for Phase 4.3.2 Market Intelligence Reports API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from mip.reports.models import MarketReport


class GenerateReportRequest(BaseModel):
    """Request payload to generate and persist an immutable MarketReport snapshot."""

    topic_id: uuid.UUID
    window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "24m"
    market_code: str | None = Field(default=None, min_length=2, max_length=8)
    provider_code: str | None = Field(default=None, max_length=64)
    metric_name: str | None = Field(default=None, max_length=64)
    metric_scale: (
        Literal["relative_index", "absolute_count", "growth_pct", "currency_amount"] | None
    ) = None
    granularity: Literal["daily", "weekly", "monthly"] | None = None


class MarketReportSummaryResponse(BaseModel):
    """Lightweight summary of a persisted MarketReport snapshot."""

    report_id: uuid.UUID
    topic_id: uuid.UUID
    market_code: str | None = None
    window_code: str
    report_schema_version: str
    analytics_version: str
    scoring_formula_version: str
    config_version: str
    is_synthetic: bool
    created_at: datetime


class MarketReportResponse(MarketReportSummaryResponse):
    """Complete persisted MarketReport snapshot."""

    report: MarketReport
