"""Pydantic request/response schemas for Phase 6.5.2 Opportunity Ranking API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mip.opportunities.models import (
    OpportunityDataOrigin,
    OpportunityRankingResult,
    RankingWeightsConfig,
)


class CreateOpportunityRankingRequest(BaseModel):
    """Request body for generating and persisting a new ranking snapshot."""

    config: RankingWeightsConfig | None = None
    niche_ids: list[uuid.UUID] | None = None
    market_code: str | None = Field(default=None, min_length=1, max_length=8)


class OpportunityRankingSummaryResponse(BaseModel):
    """Summary metadata for a persisted immutable ranking snapshot."""

    id: uuid.UUID
    ranking_version: str
    config_hash: str
    generated_at: datetime
    contains_synthetic_data: bool
    contains_real_data: bool
    data_origin: OpportunityDataOrigin
    opportunity_count: int
    result_checksum: str
    created_by: str | None = None
    created_at: datetime


class OpportunityRankingDetailResponse(OpportunityRankingSummaryResponse):
    """Full persisted immutable ranking snapshot including config and result."""

    config_json: dict[str, Any]
    result: OpportunityRankingResult
