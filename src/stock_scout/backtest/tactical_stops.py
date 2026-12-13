"""Read-only measurement helpers for the pre-registered tactical-stop study.

This module deliberately has no detector configuration, ranking, optimizer or
database write path.  A caller supplies an entry-ready historical point, four
fixed levels and the immutable forward-close path; the helpers then apply the
same realistic close-breach outcome to every stop definition.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, median
from typing import Any

import pandas as pd

from stock_scout.backtest.exits import HORIZON_BARS

STOP_VARIANTS = (
    "structural_invalidation",
    "confirmed_swing_low",
    "trigger_candle_low",
    "ma_support",
)
COMPARISON_HORIZONS = ("3m", "6m")
MAX_ACTIONABLE_RISK = 0.10
BOOTSTRAP_SEED = 20260802
BOOTSTRAP_REPLICATES = 10_000


def _finite_positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def initial_risk(entry: Any, stop: Any) -> float | None:
    """Return initial R risk when the stop is a valid level below entry."""
    entry_value = _finite_positive(entry)
    stop_value = _finite_positive(stop)
    if entry_value is None or stop_value is None or stop_value >= entry_value:
        return None
    return (entry_value - stop_value) / entry_value


def valid_stop(entry: Any, stop: Any) -> tuple[float | None, str | None]:
    """Validate a stop under the existing entry-ready maximum-risk contract."""
    risk = initial_risk(entry, stop)
    if risk is None:
        return None, "stop_not_below_entry"
    if risk > MAX_ACTIONABLE_RISK:
        return None, "stop_risk_above_10pct"
    return risk, None


def confirmed_swing_low(daily: pd.DataFrame) -> float | None:
    """Last two-left/two-right confirmed daily-low pivot available at signal time."""
    if daily is None or "low" not in daily.columns or len(daily) < 5:
        return None
    lows = pd.to_numeric(daily["low"], errors="coerce")
    values = lows.to_numpy()
    for index in range(len(values) - 3, 1, -1):
        value = values[index]
        if not math.isfinite(float(value)):
            continue
        left = values[index - 2 : index]
        right = values[index + 1 : index + 3]
        if all(math.isfinite(float(item)) for item in [*left, *right]) and value < min(*left, *right):
            return float(value)
    return None


def trigger_candle_low(daily: pd.DataFrame, as_of: str) -> float | None:
    """Low of the exact signal-date candle; no nearest-date substitution."""
    if daily is None or "low" not in daily.columns:
        return None
    timestamp = pd.Timestamp(as_of)
    if timestamp not in daily.index:
        return None
    return _finite_positive(daily.loc[timestamp, "low"])


def ma_support_stop(
    entry: Any,
    sma50: Any,
    completed_weekly_sma30: Any,
) -> float | None:
    """Highest signal-date 50d/30w moving-average support strictly below entry."""
    entry_value = _finite_positive(entry)
    if entry_value is None:
        return None
    candidates = [
        value
        for value in (
            _finite_positive(sma50),
            _finite_positive(completed_weekly_sma30),
        )
        if value is not None and value < entry_value
    ]
    return max(candidates) if candidates else None


def stop_levels(
    *,
    entry: Any,
    structural_invalidation: Any,
    daily_through_signal: pd.DataFrame,
    as_of: str,
    sma50: Any,
    completed_weekly_sma30: Any,
) -> dict[str, float | None]:
    """Return the four pre-registered stop levels without fallback substitution."""
    return {
        "structural_invalidation": _finite_positive(structural_invalidation),
        "confirmed_swing_low": confirmed_swing_low(daily_through_signal),
        "trigger_candle_low": trigger_candle_low(daily_through_signal, as_of),
        "ma_support": ma_support_stop(entry, sma50, completed_weekly_sma30),
    }


@dataclass(frozen=True)
class PathOutcome:
    r_multiple: float
    stop_out: bool
    exit_bar: int
    exit_ratio: float
    mae_r: float
    mfe_r: float


def evaluate_close_path(
    *,
    entry: Any,
    stop: Any,
    path: Sequence[float] | None,
    bars: int,
) -> PathOutcome | None:
    """Score one static stop with a close-breach exit, never an idealized fill."""
    risk = initial_risk(entry, stop)
    if risk is None or not path or len(path) < bars:
        return None
    try:
        values = [float(value) for value in path[:bars]]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(value) or value <= 0 for value in values):
        return None

    stop_ratio = 1.0 - risk
    exit_index: int | None = None
    for index, ratio in enumerate(values):
        if ratio <= stop_ratio:
            exit_index = index
            break
    observed = values[: exit_index + 1] if exit_index is not None else values
    exit_ratio = observed[-1]
    return PathOutcome(
        r_multiple=round((exit_ratio - 1.0) / risk, 6),
        stop_out=exit_index is not None,
        exit_bar=(exit_index + 1) if exit_index is not None else bars,
        exit_ratio=round(exit_ratio, 6),
        mae_r=round((min(observed) - 1.0) / risk, 6),
        mfe_r=round((max(observed) - 1.0) / risk, 6),
    )


def forward_exit_date(forward_dates: Sequence[str], exit_bar: int) -> str | None:
    """Map a one-based path bar back to its known copied-store calendar date."""
    index = exit_bar - 1
    return str(forward_dates[index]) if 0 <= index < len(forward_dates) else None


def _mean(values: Iterable[float]) -> float | None:
    clean = [float(value) for value in values if math.isfinite(float(value))]
    return round(fmean(clean), 6) if clean else None


def _median(values: Iterable[float]) -> float | None:
    clean = [float(value) for value in values if math.isfinite(float(value))]
    return round(float(median(clean)), 6) if clean else None


def _outcome_row(
    point: Mapping[str, Any],
    variant: str,
    horizon: str,
) -> dict[str, Any] | None:
    outcome = evaluate_close_path(
        entry=point["entry"],
        stop=point["stops"][variant],
        path=point["path"],
        bars=HORIZON_BARS[horizon],
    )
    if outcome is None:
        return None
    return {
        "ticker": point["ticker"],
        "date": point["date"],
        "variant": variant,
        "horizon": horizon,
        "entry": point["entry"],
        "stop": point["stops"][variant],
        "initial_risk_pct": round(point["risks"][variant] * 100.0, 4),
        "r_multiple": outcome.r_multiple,
        "stop_out": outcome.stop_out,
        "exit_bar": outcome.exit_bar,
        "exit_date": forward_exit_date(point.get("forward_dates") or [], outcome.exit_bar),
        "exit_ratio": outcome.exit_ratio,
        "mae_r": outcome.mae_r,
        "mfe_r": outcome.mfe_r,
    }


def _examples(outcomes: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    if not outcomes:
        return {"largest_gain": None, "largest_loss": None, "first_stop_out": None}

    def stable(row: Mapping[str, Any]) -> tuple[str, str]:
        return str(row["ticker"]), str(row["date"])

    stopped = [row for row in outcomes if row["stop_out"]]
    return {
        "largest_gain": min(outcomes, key=lambda row: (-row["r_multiple"], *stable(row))),
        "largest_loss": min(outcomes, key=lambda row: (row["r_multiple"], *stable(row))),
        "first_stop_out": min(stopped, key=stable) if stopped else None,
    }


def outcome_summary(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    """Metrics requested by the stop preregistration for one variant/horizon."""
    if not outcomes:
        return {
            "completed_trades": 0,
            "mean_r": None,
            "median_r": None,
            "win_rate": None,
            "stop_out_rate": None,
            "median_mae_r": None,
            "median_mfe_r": None,
            "examples": _examples(outcomes),
        }
    total = len(outcomes)
    return {
        "completed_trades": total,
        "mean_r": _mean(row["r_multiple"] for row in outcomes),
        "median_r": _median(row["r_multiple"] for row in outcomes),
        "win_rate": round(sum(row["r_multiple"] > 0 for row in outcomes) / total, 6),
        "stop_out_rate": round(sum(row["stop_out"] for row in outcomes) / total, 6),
        "median_mae_r": _median(row["mae_r"] for row in outcomes),
        "median_mfe_r": _median(row["mfe_r"] for row in outcomes),
        "examples": _examples(outcomes),
    }


def _bootstrap_date_delta(
    date_deltas: Mapping[str, float],
    *,
    replicates: int = BOOTSTRAP_REPLICATES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    values = [float(value) for _, value in sorted(date_deltas.items())]
    if not values:
        return {"date_count": 0, "date_equal_weighted_delta_r": None, "ci95": [None, None]}
    rng = random.Random(seed)
    n = len(values)
    samples = sorted(
        fmean(values[rng.randrange(n)] for _ in range(n)) for _ in range(replicates)
    )
    lower = samples[int((replicates - 1) * 0.025)]
    upper = samples[int((replicates - 1) * 0.975)]
    return {
        "date_count": n,
        "date_equal_weighted_delta_r": round(fmean(values), 6),
        "ci95": [round(lower, 6), round(upper, 6)],
    }


def _paired_delta(
    points: list[Mapping[str, Any]], variant: str, horizon: str) -> dict[str, Any]:
    by_date: dict[str, list[float]] = defaultdict(list)
    completed = 0
    for point in points:
        alternative = _outcome_row(point, variant, horizon)
        structural = _outcome_row(point, "structural_invalidation", horizon)
        if alternative is None or structural is None:
            continue
        completed += 1
        by_date[str(point["date"])].append(alternative["r_multiple"] - structural["r_multiple"])
    date_deltas = {date: fmean(values) for date, values in by_date.items() if values}
    return {
        "completed_paired_trades": completed,
        "trade_equal_weighted_delta_r": _mean(
            delta for values in by_date.values() for delta in values
        ),
        **_bootstrap_date_delta(date_deltas),
    }


def _normalise_point(point: Mapping[str, Any]) -> dict[str, Any]:
    entry = _finite_positive(point.get("entry"))
    if entry is None:
        raise ValueError("point entry must be a positive finite number")
    raw_stops = point.get("stops") or {}
    if not isinstance(raw_stops, Mapping):
        raise ValueError("point stops must be a mapping")
    stops: dict[str, float | None] = {}
    risks: dict[str, float | None] = {}
    reasons: dict[str, str | None] = {}
    for variant in STOP_VARIANTS:
        stop = _finite_positive(raw_stops.get(variant))
        risk, reason = valid_stop(entry, stop)
        stops[variant], risks[variant], reasons[variant] = stop, risk, reason
    return {
        "ticker": str(point["ticker"]),
        "date": str(point["date"]),
        "entry": entry,
        "path": list(point.get("path") or []),
        "forward_dates": list(point.get("forward_dates") or []),
        "stops": stops,
        "risks": risks,
        "stop_reasons": reasons,
    }


def build_tactical_stop_report(
    *,
    points_by_block: Mapping[str, Iterable[Mapping[str, Any]]],
    input_summary: Mapping[str, Any],
) -> dict[str, Any]:
    """Aggregate fixed stop outcomes, availability and the pre-registered decision.

    ``points_by_block`` contains only records already proven `entry_ready` by
    the caller.  This intentional separation stops report aggregation from
    having any say in detector replay, primary selection or readiness.
    """
    blocks: dict[str, Any] = {}
    for block, raw_points in points_by_block.items():
        points = [_normalise_point(point) for point in raw_points]
        standalone: dict[str, Any] = {}
        common = [
            point for point in points
            if all(point["risks"][variant] is not None for variant in STOP_VARIANTS)
        ]
        for variant in STOP_VARIANTS:
            valid = [point for point in points if point["risks"][variant] is not None]
            horizons = {
                horizon: outcome_summary([
                    outcome
                    for point in valid
                    if (outcome := _outcome_row(point, variant, horizon)) is not None
                ])
                for horizon in COMPARISON_HORIZONS
            }
            standalone[variant] = {
                "valid_stops": len(valid),
                "invalid_stop_reasons": {
                    reason: sum(point["stop_reasons"][variant] == reason for point in points)
                    for reason in sorted({point["stop_reasons"][variant] for point in points if point["stop_reasons"][variant]})
                },
                "horizons": horizons,
            }
        common_metrics: dict[str, Any] = {}
        paired_deltas: dict[str, Any] = {}
        for variant in STOP_VARIANTS:
            common_metrics[variant] = {
                horizon: outcome_summary([
                    outcome
                    for point in common
                    if (outcome := _outcome_row(point, variant, horizon)) is not None
                ])
                for horizon in COMPARISON_HORIZONS
            }
            if variant != "structural_invalidation":
                paired_deltas[variant] = {
                    horizon: _paired_delta(common, variant, horizon)
                    for horizon in COMPARISON_HORIZONS
                }
        blocks[block] = {
            "entry_ready_records": len(points),
            "common_cohort_records": len(common),
            "standalone": standalone,
            "common_cohort": common_metrics,
            "paired_delta_vs_structural": paired_deltas,
        }

    oos = blocks.get("oos", {})
    eligible: list[str] = []
    for variant, horizons in (oos.get("paired_delta_vs_structural") or {}).items():
        six_month = horizons.get("6m") or {}
        ci95 = six_month.get("ci95") or [None, None]
        if (
            six_month.get("completed_paired_trades", 0) >= 200
            and six_month.get("date_count", 0) >= 24
            and (six_month.get("date_equal_weighted_delta_r") or float("-inf")) >= 0.10
            and ci95[0] is not None
            and ci95[0] > 0
        ):
            eligible.append(variant)
    recommendation = {
        "status": "one_clear_candidate" if len(eligible) == 1 else "retain_structural_invalidation",
        "eligible_alternatives": eligible,
        "recommended_stop": eligible[0] if len(eligible) == 1 else "structural_invalidation",
        "reason": (
            "One alternative cleared every pre-registered 6m OOS condition; separate implementation review required."
            if len(eligible) == 1
            else "No single alternative cleared every pre-registered 6m OOS condition."
        ),
    }
    return {
        "study": {
            "preregistration": "docs/prereg/2026-08-02-entry-ready-tactical-stops.md",
            "variants": list(STOP_VARIANTS),
            "horizons": list(COMPARISON_HORIZONS),
            "outcome": "close-breach exit at the first close at or below static stop",
            "join_key": "(ticker, date)",
            "bootstrap": {"replicates": BOOTSTRAP_REPLICATES, "seed": BOOTSTRAP_SEED, "unit": "rebalance_date"},
        },
        "input": dict(input_summary),
        "blocks": blocks,
        "recommendation": recommendation,
    }


def markdown_report(report: Mapping[str, Any]) -> str:
    """Render the decision table and deterministic named examples compactly."""
    lines = [
        "# Entry-ready tactical-stop comparison",
        "",
        f"- Pre-registration: `{report['study']['preregistration']}`",
        "- Entry cohort: current `trade_plan.status == entry_ready`; outcomes use close-breach exits.",
        "- No detector, ranking, focus blend, scan report or production stop was changed.",
    ]
    for block, block_data in report["blocks"].items():
        lines.extend((
            "",
            f"## {block.upper()}",
            "",
            f"Entry-ready records: {block_data['entry_ready_records']}; common cohort: {block_data['common_cohort_records']}.",
            "",
            "### Common cohort",
            "",
            "| stop | horizon | n | mean R | median R | win rate | stop-out | median MAE R | median MFE R |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ))
        for variant in STOP_VARIANTS:
            for horizon in COMPARISON_HORIZONS:
                item = block_data["common_cohort"][variant][horizon]
                lines.append(
                    f"| {variant} | {horizon} | {item['completed_trades']} | {item['mean_r']} | "
                    f"{item['median_r']} | {item['win_rate']} | {item['stop_out_rate']} | "
                    f"{item['median_mae_r']} | {item['median_mfe_r']} |"
                )
        lines.extend(("", "### Standalone stop availability", "", "| stop | valid stops | 6m completed |", "|---|---:|---:|"))
        for variant in STOP_VARIANTS:
            item = block_data["standalone"][variant]
            lines.append(f"| {variant} | {item['valid_stops']} | {item['horizons']['6m']['completed_trades']} |")
        if block_data["paired_delta_vs_structural"]:
            lines.extend(("", "### Paired common-cohort delta vs structural", "", "| stop | horizon | paired n | dates | date-mean ΔR | 95% CI |", "|---|---|---:|---:|---:|---:|"))
            for variant, horizons in block_data["paired_delta_vs_structural"].items():
                for horizon, item in horizons.items():
                    lines.append(
                        f"| {variant} | {horizon} | {item['completed_paired_trades']} | {item['date_count']} | "
                        f"{item['date_equal_weighted_delta_r']} | {item['ci95']} |"
                    )
        lines.extend(("", "### Named 6m examples", ""))
        for variant in STOP_VARIANTS:
            examples = block_data["common_cohort"][variant]["6m"]["examples"]
            lines.append(f"- **{variant}**")
            for label, row in examples.items():
                if row is None:
                    lines.append(f"  - {label}: none")
                else:
                    lines.append(
                        f"  - {label}: {row['ticker']} {row['date']}; entry {row['entry']:.4f}, "
                        f"stop {row['stop']:.4f}, risk {row['initial_risk_pct']:.2f}%, "
                        f"exit bar/date {row['exit_bar']}/{row['exit_date']}, R {row['r_multiple']:.4f}"
                    )
    decision = report["recommendation"]
    lines.extend(("", "## Decision", "", f"- Status: `{decision['status']}`", f"- Recommended stop: `{decision['recommended_stop']}`", f"- {decision['reason']}"))
    return "\n".join(lines) + "\n"
