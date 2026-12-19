"""Deterministic JSON and Markdown exporters for persisted landscape snapshots (Phase 6.3.4.3)."""

from __future__ import annotations

import json
import uuid

from mip.competitors.landscape import CompetitiveLandscapeSnapshot


def export_landscape_json(
    *,
    snapshot_id: uuid.UUID,
    result_checksum_sha256: str,
    snapshot: CompetitiveLandscapeSnapshot,
    source_competitor_ids: list[str],
    source_observation_ids: list[str],
    source_import_ids: list[str],
    created_by: str | None = None,
) -> str:
    """Serialise a persisted landscape snapshot deterministically as JSON."""
    payload = {
        "id": str(snapshot_id),
        "result_checksum_sha256": result_checksum_sha256,
        "created_by": created_by,
        "source_competitor_ids": list(source_competitor_ids),
        "source_observation_ids": list(source_observation_ids),
        "source_import_ids": list(source_import_ids),
        "snapshot": snapshot.model_dump(mode="json"),
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _fmt_price(val: float | None) -> str:
    return "n/a" if val is None else f"{val:.4f}"


def _md_cell(val: str) -> str:
    return val.replace("|", "\\|")


def export_landscape_markdown(
    *,
    snapshot_id: uuid.UUID,
    result_checksum_sha256: str,
    snapshot: CompetitiveLandscapeSnapshot,
    source_competitor_ids: list[str],
    source_observation_ids: list[str],
    source_import_ids: list[str],
    created_by: str | None = None,
) -> str:
    """Render a persisted landscape snapshot as human-readable Markdown."""
    lines: list[str] = [
        f"# Competitive Landscape Snapshot `{str(snapshot_id)[:8]}`",
        "",
        f"- **Snapshot ID:** `{snapshot_id}`",
        f"- **Version:** `{snapshot.snapshot_version}`",
        f"- **Generated At:** `{snapshot.generated_at.isoformat()}`",
        f"- **Checksum (SHA-256):** `{result_checksum_sha256}`",
        f"- **Created By:** `{created_by or 'unknown'}`",
        f"- **Platform Filter:** `{snapshot.scope.platform_code or 'all'}`",
        f"- **Category Filter:** `{snapshot.scope.category or 'all'}`",
        f"- **Provenance:** `{snapshot.provenance.data_origin}`",
        f"- **Confidence:** `{snapshot.confidence.level}` "
        f"(observations={snapshot.confidence.observation_count}, "
        f"price_completeness={snapshot.confidence.price_completeness:.2%})",
        "",
        "> **Disclaimer:** This report reflects only the selected observed sample, not the entire "
        "market. Asking prices are not transaction prices, observed catalogue counts do not "
        "represent market share or sales, and absence from a later observation does not establish "
        "product removal.",
        "",
    ]

    if snapshot.provenance.contains_synthetic_data:
        lines.extend(
            [
                "> **Synthetic Data Warning:** This snapshot contains synthetic observations. "
                "Do not interpret synthetic trends or prices as real-world market evidence.",
                "",
            ]
        )

    lines.extend(
        [
            "## Overall Sample Summary",
            "",
            f"- Competitors included: **{snapshot.competitor_count}**",
            f"- Total observations: **{snapshot.observation_count}**",
            f"- Identified listings: **{snapshot.identified_listing_count}**",
            f"- Unidentified observations: **{snapshot.unidentified_observation_count}**",
            f"- Categories observed: {', '.join(snapshot.overall_catalogue.categories) or 'none'}",
            "",
            "## Overall Asking-Price Distributions",
            "",
        ]
    )

    if snapshot.overall_price_distributions:
        lines.extend(
            [
                "| Currency | Price Type | Count | Min | P25 | Median | P75 | Max |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for d in snapshot.overall_price_distributions:
            lines.append(
                f"| {_md_cell(d.currency)} | {_md_cell(d.price_type)} | {d.count} | "
                f"{_fmt_price(d.minimum)} | {_fmt_price(d.p25)} | {_fmt_price(d.median)} | "
                f"{_fmt_price(d.p75)} | {_fmt_price(d.maximum)} |"
            )
    else:
        lines.append("No priced observations available in this scope.")

    lines.extend(["", "## Competitor Summaries", ""])
    if snapshot.competitors:
        for comp in snapshot.competitors:
            lines.extend(
                [
                    f"### `{comp.competitor_key}`",
                    "",
                    f"- Observations: {comp.observation_count} "
                    f"(identified: {comp.identified_listing_count}, "
                    f"unidentified: {comp.unidentified_observation_count})",
                    f"- Observed categories: {', '.join(comp.catalogue.categories) or 'none'}",
                    f"- Provenance: `{comp.provenance.data_origin}` | "
                    f"Confidence: `{comp.confidence.level}`",
                    "",
                ]
            )
    else:
        lines.append("No competitors in this snapshot.")

    lines.extend(["## Limitations", ""])
    for lim in snapshot.limitations:
        lines.append(f"- {lim}")

    lines.extend(
        [
            "",
            "## Source Provenance",
            "",
            f"- Source competitor IDs: {len(source_competitor_ids)}",
            f"- Source observation IDs: {len(source_observation_ids)}",
            f"- Source CSV import IDs: {', '.join(source_import_ids) or 'none'}",
            "",
        ]
    )
    return "\n".join(lines)
