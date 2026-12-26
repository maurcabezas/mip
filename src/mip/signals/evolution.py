"""Pure deterministic signal evolution comparison (Phase 6.4.3a)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from mip.signals.models import ConfidenceLevel, SignalLifecycle

SYSTEM_EVOLUTION_ACTOR = "system:signal_evolution"


class SignalEvolutionConfig(BaseModel):
    """Configurable thresholds for comparing successive detections."""

    model_config = ConfigDict(frozen=True)

    growth_delta_pp: float = Field(default=5.0, gt=0.0)
    z_delta: float = Field(default=0.5, gt=0.0)


class EvolutionSnapshot(BaseModel):
    """Comparable fields extracted from a detected signal record."""

    model_config = ConfigDict(frozen=True)

    signal_id: str
    signal_fingerprint: str
    topic_id: str | None = None
    provider_code: str
    market_code: str
    metric_name: str
    metric_scale: str
    granularity: str
    signal_type: str
    detection_version: str
    window_code: str | None = None
    config_hash: str
    confidence: ConfidenceLevel
    short_growth_pct: float | None = None
    robust_z_score: float | None = None


class EvolutionDecision(BaseModel):
    """Deterministic evolution classification for a newly created signal."""

    model_config = ConfigDict(frozen=True)

    target_state: SignalLifecycle | None = None
    reason: str
    comparable: bool = True


def evaluate_signal_evolution(
    previous: EvolutionSnapshot,
    current: EvolutionSnapshot,
    *,
    config: SignalEvolutionConfig | None = None,
) -> EvolutionDecision:
    """Compare a newly created detection against its immediately preceding comparable signal."""
    cfg = config or SignalEvolutionConfig()

    if previous.signal_fingerprint == current.signal_fingerprint:
        return EvolutionDecision(
            target_state=None,
            reason="Repeated fingerprint; no evolution transition emitted.",
            comparable=False,
        )

    identity_match = (
        previous.topic_id == current.topic_id
        and previous.provider_code == current.provider_code
        and previous.market_code == current.market_code
        and previous.metric_name == current.metric_name
        and previous.metric_scale == current.metric_scale
        and previous.granularity == current.granularity
        and previous.signal_type == current.signal_type
        and previous.detection_version == current.detection_version
        and previous.config_hash == current.config_hash
        and previous.window_code is not None
        and previous.window_code == current.window_code
    )
    if not identity_match:
        return EvolutionDecision(
            target_state=None,
            reason="Incompatible series, window, version, or configuration; skipped evolution.",
            comparable=False,
        )

    if previous.confidence == "INSUFFICIENT" or current.confidence == "INSUFFICIENT":
        return EvolutionDecision(
            target_state=None,
            reason="Insufficient confidence on previous or current detection; skipped evolution.",
            comparable=False,
        )

    votes: list[str] = []
    details: list[str] = []

    if previous.short_growth_pct is not None and current.short_growth_pct is not None:
        g_delta = round(abs(current.short_growth_pct) - abs(previous.short_growth_pct), 4)
        details.append(f"|short_growth| delta={g_delta:+.2f}pp")
        if g_delta >= cfg.growth_delta_pp:
            votes.append("strengthening")
        elif g_delta <= -cfg.growth_delta_pp:
            votes.append("weakening")
        else:
            votes.append("neutral")

    if previous.robust_z_score is not None and current.robust_z_score is not None:
        z_diff = round(abs(current.robust_z_score) - abs(previous.robust_z_score), 4)
        details.append(f"|robust_z| delta={z_diff:+.2f}")
        if z_diff >= cfg.z_delta:
            votes.append("strengthening")
        elif z_diff <= -cfg.z_delta:
            votes.append("weakening")
        else:
            votes.append("neutral")

    if not votes:
        return EvolutionDecision(
            target_state=None,
            reason=(
                f"prev_signal_id={previous.signal_id}; window_code={current.window_code}; "
                f"config_hash={current.config_hash[:12]}; no comparable metric pairs."
            ),
            comparable=True,
        )

    has_str = "strengthening" in votes
    has_wk = "weakening" in votes
    meta = (
        f"prev_signal_id={previous.signal_id}; window_code={current.window_code}; "
        f"config_hash={current.config_hash[:12]}; "
        f"thresholds(growth_delta_pp={cfg.growth_delta_pp}, z_delta={cfg.z_delta}); "
        f"{', '.join(details)}"
    )
    if has_str and has_wk:
        return EvolutionDecision(
            target_state="active",
            reason=f"Conflicting metric directions; classified as active. {meta}",
            comparable=True,
        )
    if has_str:
        return EvolutionDecision(
            target_state="strengthening",
            reason=f"Signal magnitude strengthened. {meta}",
            comparable=True,
        )
    if has_wk:
        return EvolutionDecision(
            target_state="weakening",
            reason=f"Signal magnitude weakened. {meta}",
            comparable=True,
        )
    return EvolutionDecision(
        target_state="active",
        reason=f"Comparable continuation without significant shift. {meta}",
        comparable=True,
    )
