"""Pure deterministic early signal detection algorithms (Phase 6.4.1)."""

from __future__ import annotations

import statistics

from mip.signals.models import (
    SIGNAL_DETECTION_VERSION,
    ConfidenceLevel,
    DataOrigin,
    DetectedSignal,
    SeriesIdentity,
    SignalDetectionConfig,
    SignalDetectionResult,
    SignalObservationPoint,
    SignalType,
)


def _safe_growth_pct(
    current_mean: float, baseline_mean: float, min_baseline_abs: float
) -> float | None:
    if abs(baseline_mean) < min_baseline_abs:
        return None
    return round(((current_mean - baseline_mean) / abs(baseline_mean)) * 100.0, 4)


def _robust_z(value: float, history: list[float]) -> float | None:
    if len(history) < 3:
        return None
    med = statistics.median(history)
    abs_devs = [abs(x - med) for x in history]
    mad = statistics.median(abs_devs)
    if mad > 0.0:
        return round((value - med) / (1.4826 * mad), 4)
    mean_ad = sum(abs_devs) / len(abs_devs)
    if mean_ad > 0.0:
        return round((value - med) / (1.2533 * mean_ad), 4)
    return 0.0 if value == med else None


def _provenance(points: list[SignalObservationPoint]) -> tuple[bool, bool, DataOrigin]:
    has_synth = any(p.is_synthetic for p in points)
    has_real = any(not p.is_synthetic for p in points)
    if has_synth and has_real:
        return True, True, "mixed"
    if has_synth:
        return True, False, "synthetic_only"
    return False, True, "real_only"


def _confidence(count: int, coverage: float, cfg: SignalDetectionConfig) -> ConfidenceLevel:
    if count < cfg.min_observations or coverage < cfg.min_coverage_ratio:
        return "INSUFFICIENT"
    if count >= cfg.min_observations * 2 and coverage >= 0.90:
        return "HIGH"
    if count >= cfg.min_observations and coverage >= 0.80:
        return "MEDIUM"
    return "LOW"


def detect_signals(
    observations: list[SignalObservationPoint],
    *,
    series_identity: SeriesIdentity,
    coverage_ratio: float = 1.0,
    seasonal_strength: float | None = None,
    in_seasonal_peak: bool = False,
    config: SignalDetectionConfig | None = None,
) -> SignalDetectionResult:
    """Detect deterministic, evidence-backed early signals on one exact time series."""
    cfg = config or SignalDetectionConfig()
    if not (0.0 <= coverage_ratio <= 1.0):
        raise ValueError("coverage_ratio must be between 0.0 and 1.0.")

    ids = [o.observation_id for o in observations]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate observation_id detected.")

    ordered = sorted(observations, key=lambda p: (p.observed_at, p.observation_id))
    has_synth, has_real, data_origin = _provenance(ordered)
    count = len(ordered)
    conf = _confidence(count, coverage_ratio, cfg)
    notes: list[str] = []

    if conf == "INSUFFICIENT":
        notes.append(
            f"Insufficient history or coverage (count={count}, coverage={coverage_ratio:.2f})."
        )
        return SignalDetectionResult(
            detection_version=SIGNAL_DETECTION_VERSION,
            series_identity=series_identity,
            observation_count=count,
            coverage_ratio=coverage_ratio,
            confidence=conf,
            contains_synthetic_data=has_synth,
            contains_real_data=has_real,
            data_origin=data_origin,
            signals=[],
            notes=notes,
        )

    vals = [p.value for p in ordered]
    obs_ids = [p.observation_id for p in ordered]

    short_curr = vals[-cfg.short_window :]
    short_prev = vals[-2 * cfg.short_window : -cfg.short_window]
    long_curr = vals[-cfg.long_window :]
    long_prev = vals[-2 * cfg.long_window : -cfg.long_window]

    short_growth = _safe_growth_pct(
        statistics.fmean(short_curr), statistics.fmean(short_prev), cfg.min_baseline_abs
    )
    long_growth = _safe_growth_pct(
        statistics.fmean(long_curr), statistics.fmean(long_prev), cfg.min_baseline_abs
    )

    latest_val = vals[-1]
    hist_vals = vals[:-1]
    z_score = _robust_z(latest_val, hist_vals)

    is_seasonal_peak = (
        seasonal_strength is not None
        and seasonal_strength >= cfg.seasonal_strength_threshold
        and in_seasonal_peak
    )

    short_prev_median = statistics.median(short_prev)
    sustained_above = sum(1 for v in short_curr if v > short_prev_median) >= min(2, len(short_curr))

    detected: list[DetectedSignal] = []

    def _emit(sig_type: SignalType, reasons: list[str]) -> None:
        detected.append(
            DetectedSignal(
                signal_type=sig_type,
                lifecycle="new",
                series_identity=series_identity,
                confidence=conf,
                contains_synthetic_data=has_synth,
                contains_real_data=has_real,
                data_origin=data_origin,
                coverage_ratio=coverage_ratio,
                short_growth_pct=short_growth,
                long_growth_pct=long_growth,
                robust_z_score=z_score,
                seasonal_strength=seasonal_strength,
                evidence_observation_ids=obs_ids[-cfg.long_window * 2 :],
                reasons=reasons,
                detection_version=SIGNAL_DETECTION_VERSION,
            )
        )

    if is_seasonal_peak:
        _emit(
            "seasonal_context",
            [
                f"Observed change aligns with recurring seasonal peak "
                f"(seasonal_strength={seasonal_strength:.2f})."
            ],
        )

    if short_growth is not None and long_growth is not None:
        momentum_delta = round(short_growth - long_growth, 4)

        if (
            not is_seasonal_peak
            and short_growth >= cfg.emerging_short_growth_pct
            and long_growth >= cfg.emerging_long_growth_pct
            and sustained_above
        ):
            _emit(
                "emerging",
                [f"Sustained positive growth: short={short_growth:.2f}%, long={long_growth:.2f}%."],
            )
        if short_growth > 0.0 and momentum_delta >= cfg.momentum_delta_pp:
            _emit(
                "accelerating",
                [
                    f"Short-term growth ({short_growth:.2f}%) exceeds long-term "
                    f"({long_growth:.2f}%) by {momentum_delta:.2f} pp."
                ],
            )
        if long_growth > 0.0 and momentum_delta <= -cfg.momentum_delta_pp:
            _emit(
                "decelerating",
                [
                    f"Short-term growth ({short_growth:.2f}%) trails long-term "
                    f"({long_growth:.2f}%) by {abs(momentum_delta):.2f} pp."
                ],
            )
        if (
            short_growth <= cfg.declining_short_growth_pct
            and long_growth <= cfg.declining_long_growth_pct
        ):
            _emit(
                "declining",
                [f"Sustained negative growth: short={short_growth:.2f}%, long={long_growth:.2f}%."],
            )

    if not is_seasonal_peak and z_score is not None and abs(z_score) >= cfg.anomaly_robust_z:
        _emit(
            "anomalous",
            [f"Latest observation robust z-score ({z_score:.2f}) exceeds threshold."],
        )

    if short_growth is None or long_growth is None:
        notes.append("Growth percentage suppressed due to zero or near-zero baseline.")

    return SignalDetectionResult(
        detection_version=SIGNAL_DETECTION_VERSION,
        series_identity=series_identity,
        observation_count=count,
        coverage_ratio=coverage_ratio,
        confidence=conf,
        contains_synthetic_data=has_synth,
        contains_real_data=has_real,
        data_origin=data_origin,
        signals=detected,
        notes=notes,
    )
