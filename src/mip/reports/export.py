"""Deterministic Markdown and JSON exporters for MarketReport."""

from __future__ import annotations

from mip.reports.models import MarketReport


def export_report_json(report: MarketReport) -> str:
    """Serialize MarketReport to deterministic, indented JSON."""
    return report.model_dump_json(indent=2)


def export_report_markdown(report: MarketReport) -> str:
    """Render MarketReport to human-readable, deterministic Markdown."""
    lines: list[str] = [
        f"# Market Intelligence Report: {report.topic_title}",
        "",
        f"- **Topic Slug:** `{report.topic_slug}`",
        f"- **Requested Window:** `{report.requested_window}`",
        f"- **Generated At (UTC):** {report.generated_at.isoformat()}",
        f"- **Report Schema:** `{report.report_schema_version}` "
        f"(Analytics `{report.analytics_version}`, Scoring `{report.scoring_formula_version}`)",
    ]

    if report.classification:
        lines.append(
            f"- **Classification:** {report.classification} ({report.classification_confidence})"
        )
    if report.opportunity_score is not None:
        lines.append(
            f"- **Opportunity Score:** {report.opportunity_score}/100 "
            f"({report.opportunity_band}, {report.opportunity_confidence})"
        )

    prov = report.provenance
    lines.extend(
        [
            "",
            "## Provenance & Data Scope",
            f"- **Provider / Market:** `{prov.provider_code or 'n/a'}` / "
            f"`{prov.market_code or 'n/a'}`",
            f"- **Metric / Scale / Granularity:** `{prov.metric_name or 'n/a'}` / "
            f"`{prov.metric_scale or 'n/a'}` / `{prov.granularity or 'n/a'}`",
            f"- **Synthetic Sample Data:** {'Yes' if prov.is_synthetic else 'No'}",
            f"- **Relative Index (0–100):** {'Yes' if prov.is_relative_index else 'No'}",
            f"- **Evidence Observation IDs:** {len(prov.evidence_observation_ids)} observation(s)",
        ]
    )

    lim = report.limitations
    lines.extend(
        [
            "",
            "## Coverage & Limitations",
            f"- **Coverage:** {lim.point_count}/{lim.expected_points} "
            f"({lim.coverage_ratio:.0%}, {lim.missing_points} missing)",
        ]
    )
    if lim.missing_opportunity_dimensions:
        lines.append(
            f"- **Missing Opportunity Dimensions:** {', '.join(lim.missing_opportunity_dimensions)}"
        )
    for reason in lim.insufficient_data_reasons:
        lines.append(f"- **Insufficient Data:** {reason}")
    for warn in lim.warnings:
        lines.append(f"- **Warning:** {warn}")

    for sec in report.sections:
        lines.extend(["", f"## {sec.title}", sec.summary])
        for ins in sec.insights:
            lines.append(f"- **[{ins.evidence_kind}] {ins.title}:** {ins.summary}")

    lines.append("")
    return "\n".join(lines)
