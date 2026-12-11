"""Deterministic evidence packaging and claim-grounding verification (Phase 5.2)."""

from __future__ import annotations

import math
import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from mip.reports.models import MarketReport

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ABS_VOLUME_TERMS = ("search volume", "monthly searches", "sales volume", "revenue")
_COMPETITION_TERMS = ("low competition", "high competition", "competition score")


def _sanitize_text(text: str, max_len: int) -> str:
    cleaned = _CTRL_RE.sub(" ", text).strip()
    if len(cleaned) > max_len:
        return cleaned[: max(0, max_len - 3)] + "..."
    return cleaned


class EvidenceItem(BaseModel):
    """Single traceable evidence item extracted from a MarketReport."""

    evidence_id: str
    evidence_kind: Literal["observed", "calculated", "interpreted", "insufficient"]
    section_key: str
    metric_name: str | None = None
    value: float | int | str | bool | None = None
    text: str


class EvidencePackage(BaseModel):
    """Bounded, sanitized evidence package built from an immutable MarketReport."""

    source_report_id: uuid.UUID | None = None
    report_schema_version: str
    topic_id: uuid.UUID
    topic_slug: str
    topic_title: str
    requested_window: str
    provider_code: str | None = None
    market_code: str | None = None
    metric_name: str | None = None
    metric_scale: str | None = None
    granularity: str | None = None
    is_synthetic: bool = False
    is_relative_index: bool = False
    history_start: datetime | None = None
    history_end: datetime | None = None
    missing_opportunity_dimensions: list[str] = Field(default_factory=list)
    evidence_observation_ids: list[int] = Field(default_factory=list)
    items: list[EvidenceItem] = Field(default_factory=list)
    truncated: bool = False
    omitted_count: int = 0
    delimited_prompt_block: str = ""


class IntelligenceClaim(BaseModel):
    """Provider-independent structured AI claim citing EvidencePackage items."""

    claim_text: str
    claim_type: Literal["trend", "seasonality", "outlier", "opportunity", "cluster", "limitation"]
    evidence_ids: list[str] = Field(default_factory=list)
    section_key: str
    topic_title: str | None = None
    metric_name: str | None = None
    claimed_value: float | None = None
    date_context: str | None = None


class ClaimVerificationResult(BaseModel):
    """Deterministic verification outcome for a single IntelligenceClaim."""

    claim: IntelligenceClaim
    status: Literal["verified", "needs_review", "rejected"]
    reasons: list[str] = Field(default_factory=list)


class GroundingVerificationResult(BaseModel):
    """Aggregate deterministic verification result for a set of claims."""

    overall_status: Literal["verified", "needs_review", "rejected"]
    passed: bool
    results: list[ClaimVerificationResult] = Field(default_factory=list)
    summary_reasons: list[str] = Field(default_factory=list)


def build_evidence_package(
    report: MarketReport,
    *,
    source_report_id: uuid.UUID | None = None,
    max_items: int = 80,
    max_text_len: int = 240,
) -> EvidencePackage:
    """Build a bounded, sanitized EvidencePackage from a persisted MarketReport."""
    prov = report.provenance
    lim = report.limitations
    raw_items: list[EvidenceItem] = []

    for sec in report.sections:
        for m_key, m_val in sec.metrics.items():
            if isinstance(m_val, (int, float, str, bool)) or m_val is None:
                raw_items.append(
                    EvidenceItem(
                        evidence_id=f"sec:{sec.key}:metric:{m_key}",
                        evidence_kind="calculated",
                        section_key=sec.key,
                        metric_name=m_key,
                        value=m_val,
                        text=_sanitize_text(f"{m_key}={m_val}", max_text_len),
                    )
                )
        for idx, ins in enumerate(sec.insights):
            raw_items.append(
                EvidenceItem(
                    evidence_id=f"sec:{sec.key}:insight:{idx}",
                    evidence_kind=ins.evidence_kind,
                    section_key=sec.key,
                    metric_name=None,
                    value=None,
                    text=_sanitize_text(f"{ins.title}: {ins.summary}", max_text_len),
                )
            )

    for dim in lim.missing_opportunity_dimensions:
        raw_items.append(
            EvidenceItem(
                evidence_id=f"lim:missing_dim:{dim}",
                evidence_kind="insufficient",
                section_key="limitations",
                metric_name=dim,
                value=None,
                text=_sanitize_text(f"Missing opportunity dimension: {dim}", max_text_len),
            )
        )

    for obs_id in prov.evidence_observation_ids:
        raw_items.append(
            EvidenceItem(
                evidence_id=f"obs:{obs_id}",
                evidence_kind="observed",
                section_key="provenance",
                metric_name=prov.metric_name,
                value=obs_id,
                text=f"Observed data point ID {obs_id}",
            )
        )

    truncated = len(raw_items) > max_items
    omitted_count = max(0, len(raw_items) - max_items)
    kept_items = raw_items[:max_items]

    lines = ["<UNTRUSTED_REPORT_EVIDENCE>"]
    for it in kept_items:
        lines.append(f"[{it.evidence_id}] ({it.evidence_kind}) {it.text}")
    lines.append("</UNTRUSTED_REPORT_EVIDENCE>")

    return EvidencePackage(
        source_report_id=source_report_id,
        report_schema_version=report.report_schema_version,
        topic_id=report.topic_id,
        topic_slug=report.topic_slug,
        topic_title=_sanitize_text(report.topic_title, max_text_len),
        requested_window=report.requested_window,
        provider_code=prov.provider_code,
        market_code=prov.market_code,
        metric_name=prov.metric_name,
        metric_scale=prov.metric_scale,
        granularity=prov.granularity,
        is_synthetic=prov.is_synthetic,
        is_relative_index=prov.is_relative_index,
        history_start=prov.history_start,
        history_end=prov.history_end,
        missing_opportunity_dimensions=list(lim.missing_opportunity_dimensions),
        evidence_observation_ids=list(prov.evidence_observation_ids),
        items=kept_items,
        truncated=truncated,
        omitted_count=omitted_count,
        delimited_prompt_block="\n".join(lines),
    )


def verify_claims_grounding(
    claims: list[IntelligenceClaim],
    package: EvidencePackage,
) -> GroundingVerificationResult:
    """Deterministically verify structured claims against an EvidencePackage."""
    item_map: dict[str, EvidenceItem] = {it.evidence_id: it for it in package.items}
    results: list[ClaimVerificationResult] = []
    summary_reasons: list[str] = []

    for claim in claims:
        reasons: list[str] = []
        status: Literal["verified", "needs_review", "rejected"] = "verified"

        if not claim.evidence_ids:
            status = "needs_review"
            reasons.append("Claim cites no evidence_ids.")

        unknown_ids = [eid for eid in claim.evidence_ids if eid not in item_map]
        if unknown_ids:
            status = "rejected"
            reasons.append(f"Unknown evidence_ids: {unknown_ids}")

        if (
            claim.topic_title is not None
            and claim.topic_title.strip().lower() != package.topic_title.strip().lower()
        ):
            status = "rejected"
            reasons.append(
                f"Topic mismatch: claim references '{claim.topic_title}', "
                f"package is '{package.topic_title}'."
            )

        cited_items = [item_map[eid] for eid in claim.evidence_ids if eid in item_map]

        if claim.metric_name is not None:
            allowed_metrics = {
                m for m in [package.metric_name, *(it.metric_name for it in cited_items)] if m
            }
            if claim.metric_name not in allowed_metrics:
                status = "rejected"
                reasons.append(
                    f"Metric mismatch: '{claim.metric_name}' not in cited evidence "
                    f"{sorted(allowed_metrics)}."
                )

        if claim.claimed_value is not None:
            cited_nums = [
                float(it.value)
                for it in cited_items
                if isinstance(it.value, (int, float)) and not isinstance(it.value, bool)
            ]
            if not any(math.isclose(claim.claimed_value, n, abs_tol=1e-2) for n in cited_nums):
                status = "rejected"
                reasons.append(
                    f"Numeric mismatch: {claim.claimed_value} not found in cited evidence values."
                )

        lowered = claim.claim_text.lower()
        if package.is_relative_index and any(term in lowered for term in _ABS_VOLUME_TERMS):
            status = "rejected"
            reasons.append(
                "Unsupported absolute volume/sales claim on a relative_index (0-100) series."
            )

        if "competition" in package.missing_opportunity_dimensions and any(
            term in lowered for term in _COMPETITION_TERMS
        ):
            status = "rejected"
            reasons.append("Unsupported competition claim when competition dimension is missing.")

        if claim.date_context and package.history_start and package.history_end:
            try:
                dt = datetime.fromisoformat(claim.date_context.replace("Z", "+00:00"))
                if dt < package.history_start or dt > package.history_end:
                    if status == "verified":
                        status = "needs_review"
                    reasons.append(
                        f"Date context {claim.date_context} is outside available history."
                    )
            except ValueError:
                if status == "verified":
                    status = "needs_review"
                reasons.append(f"Unparseable date_context: {claim.date_context!r}")

        results.append(ClaimVerificationResult(claim=claim, status=status, reasons=reasons))
        summary_reasons.extend(reasons)

    if any(r.status == "rejected" for r in results):
        overall: Literal["verified", "needs_review", "rejected"] = "rejected"
    elif any(r.status == "needs_review" for r in results):
        overall = "needs_review"
    else:
        overall = "verified"

    return GroundingVerificationResult(
        overall_status=overall,
        passed=(overall == "verified"),
        results=results,
        summary_reasons=summary_reasons,
    )
