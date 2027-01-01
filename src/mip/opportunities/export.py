"""Deterministic JSON and Markdown exporters for persisted ranking snapshots."""

from __future__ import annotations

import json
from typing import Any

from mip.storage.models.opportunities import OpportunityRankingSnapshotRecord


def _escape_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def export_ranking_json(record: OpportunityRankingSnapshotRecord) -> str:
    """Export canonical JSON directly from a persisted snapshot without recalculating."""
    payload = {
        "snapshot_id": str(record.id),
        "ranking_version": record.ranking_version,
        "config_hash": record.config_hash,
        "config_json": record.config_json,
        "result_checksum": record.result_checksum,
        "generated_at": record.generated_at.isoformat(),
        "created_at": record.created_at.isoformat(),
        "created_by": record.created_by,
        "opportunity_count": record.opportunity_count,
        "contains_synthetic_data": record.contains_synthetic_data,
        "contains_real_data": record.contains_real_data,
        "data_origin": record.data_origin,
        "result": record.result_json,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def export_ranking_markdown(record: OpportunityRankingSnapshotRecord) -> str:
    """Export readable Markdown directly from a persisted snapshot without recalculating."""
    lines: list[str] = [
        f"# Opportunity Ranking Snapshot `{record.id}`",
        "",
        f"- **Ranking version:** `{record.ranking_version}`",
        f"- **Config hash:** `{record.config_hash}`",
        f"- **Result checksum:** `{record.result_checksum}`",
        f"- **Generated at:** `{record.generated_at.isoformat()}`",
        f"- **Data origin:** `{record.data_origin}`",
        f"- **Opportunity count:** `{record.opportunity_count}`",
        "",
    ]
    if record.data_origin in ("synthetic_only", "mixed"):
        lines.extend(
            [
                "> **Synthetic Data Warning:** This snapshot includes synthetic evidence. "
                "Interpret rankings as illustrative rather than commercial demand.",
                "",
            ]
        )
    if record.data_origin == "unknown":
        lines.extend(
            [
                "> **Provenance Warning:** Data origin is unknown (neither synthetic nor real "
                "evidence was declared).",
                "",
            ]
        )

    opps = record.result_json.get("opportunities", [])
    lines.append("## Ranked Opportunities")
    lines.append("")
    if not opps:
        lines.append("No eligible opportunities in this snapshot.")
        lines.append("")
    else:
        lines.append("| Rank | Slug | Market | Score | Confidence | Origin |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for opp in opps:
            score = opp.get("composite_score")
            score_str = "N/A" if score is None else str(score)
            lines.append(
                "| {rank} | {slug} | {market} | {score} | {conf} | {origin} |".format(
                    rank=_escape_cell(opp.get("rank", "")),
                    slug=_escape_cell(opp.get("niche_slug", "")),
                    market=_escape_cell(opp.get("market_code", "")),
                    score=_escape_cell(score_str),
                    conf=_escape_cell(opp.get("confidence", "")),
                    origin=_escape_cell(opp.get("data_origin", "")),
                )
            )
        lines.append("")

    limitations = record.result_json.get("limitations", [])
    if limitations:
        lines.append("## Limitations")
        lines.append("")
        for lim in limitations:
            lines.append(f"- {lim}")
        lines.append("")

    return "\n".join(lines)
