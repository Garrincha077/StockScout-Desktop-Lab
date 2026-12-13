"""Run a pre-registered setup replay against cached opportunities and paths.

This module deliberately has no optimiser. A specification fixes one setup,
one parameter set, the temporal/purged split, horizons and RS control before a
cache is opened. The runner then reports what those fixed choices did; it never
searches for a better combination or promotes a result into application ranking.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from statistics import fmean
from typing import Any

from stock_scout.backtest.exits import HORIZON_BARS
from stock_scout.config.schema import TightBreakoutSetupConfig
from stock_scout.scoring.risk_levels import clamp_invalidation
from stock_scout.setups.tight_breakout import (
    classify_tight_breakout_features,
    tight_breakout_levels,
)

TUNABLE_PARAMETERS: dict[str, frozenset[str]] = {
    "tight_breakout": frozenset({"atr_contraction_ratio", "max_distance_below_pivot_pct"}),
}
DEFAULT_HORIZONS = ("3m", "6m")


@dataclass(frozen=True)
class ExperimentSpec:
    experiment_id: str
    preregistration: str
    setup_id: str
    parameters: dict[str, float]
    train_end: str
    oos_start: str
    purge_calendar_days: int = 200
    rs_match_tolerance: float = 5.0
    horizons: tuple[str, ...] = DEFAULT_HORIZONS

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ExperimentSpec":
        allowed = {
            "experiment_id", "preregistration", "setup_id", "parameters",
            "train_end", "oos_start", "purge_calendar_days", "rs_match_tolerance", "horizons",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown experiment fields: {', '.join(sorted(unknown))}")
        required = ("experiment_id", "preregistration", "setup_id", "parameters", "train_end", "oos_start")
        missing = [key for key in required if key not in value]
        if missing:
            raise ValueError(f"experiment missing required fields: {', '.join(missing)}")
        setup_id = str(value["setup_id"])
        if setup_id not in TUNABLE_PARAMETERS:
            raise ValueError(f"unsupported replay setup {setup_id!r}")
        raw_parameters = value["parameters"]
        if not isinstance(raw_parameters, Mapping) or not raw_parameters:
            raise ValueError("parameters must be a non-empty object")
        unknown_parameters = set(raw_parameters) - TUNABLE_PARAMETERS[setup_id]
        if unknown_parameters:
            raise ValueError(
                f"unsupported {setup_id} parameters: {', '.join(sorted(unknown_parameters))}"
            )
        parameters = {str(key): float(parameter) for key, parameter in raw_parameters.items()}
        horizons = tuple(str(horizon) for horizon in value.get("horizons", DEFAULT_HORIZONS))
        if not horizons or any(horizon not in HORIZON_BARS for horizon in horizons):
            raise ValueError(f"horizons must be drawn from {sorted(HORIZON_BARS)}")
        train_end = str(value["train_end"])
        oos_start = str(value["oos_start"])
        if date.fromisoformat(train_end) >= date.fromisoformat(oos_start):
            raise ValueError("train_end must be earlier than oos_start")
        purge_calendar_days = int(value.get("purge_calendar_days", 200))
        if purge_calendar_days < 126:
            raise ValueError("purge_calendar_days must cover the 126-trading-day maximum horizon")
        tolerance = float(value.get("rs_match_tolerance", 5.0))
        if tolerance <= 0:
            raise ValueError("rs_match_tolerance must be positive")
        return cls(
            experiment_id=str(value["experiment_id"]),
            preregistration=str(value["preregistration"]),
            setup_id=setup_id,
            parameters=parameters,
            train_end=train_end,
            oos_start=oos_start,
            purge_calendar_days=purge_calendar_days,
            rs_match_tolerance=tolerance,
            horizons=horizons,
        )


def replay_setup(setup_id: str, raw_features: Mapping[str, Any], parameters: Mapping[str, float]) -> dict[str, Any]:
    """Reclassify cached raw features with the fixed, allowlisted parameters."""
    if setup_id != "tight_breakout":
        raise ValueError(f"unsupported replay setup {setup_id!r}")
    config = TightBreakoutSetupConfig.model_validate({
        **TightBreakoutSetupConfig().model_dump(),
        **dict(parameters),
    })
    result = classify_tight_breakout_features(raw_features, config)
    return {
        "setup_id": result.setup_name,
        "triggered": result.triggered,
        "actionability": result.actionability,
        "actionability_reason": result.actionability_reason,
        "sub_state": result.sub_state,
        "score": result.score,
        "failed_conditions": result.failed_conditions,
        "warning_flags": result.warning_flags,
        "trigger_level": result.trigger_level,
        "invalidation_level": result.invalidation_level,
        "raw_features": result.raw_features,
    }


def _risk_fraction(entry: float | None, raw_features: Mapping[str, Any]) -> float | None:
    if entry is None or entry <= 0:
        return None
    levels = tight_breakout_levels(raw_features)
    if levels is None:
        return None
    _, proposed_stop = levels
    stop = clamp_invalidation(entry, proposed_stop)
    if stop is None or stop >= entry:
        return None
    risk = (entry - stop) / entry
    return risk if 0.0 < risk < 1.0 else None


def r_multiple(path: list[float] | None, risk: float | None, bars: int) -> tuple[float | None, bool]:
    """Return close-exit R and whether the static stop was breached first."""
    if not path or risk is None or risk <= 0.0 or len(path) < bars:
        return None, False
    stop = 1.0 - risk
    for ratio in path[:bars]:
        if ratio <= stop:
            return (ratio - 1.0) / risk, True
    return (path[bars - 1] - 1.0) / risk, False


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _point(
    opportunity: Mapping[str, Any],
    spec: ExperimentSpec,
    paths: Mapping[str, list[float]],
    entries: Mapping[str, float],
) -> dict[str, Any] | None:
    evaluations = opportunity.get("setup_evaluations") or {}
    before = evaluations.get(spec.setup_id)
    if not isinstance(before, Mapping):
        return None
    raw = before.get("raw_features") or {}
    if not isinstance(raw, Mapping):
        return None
    key = str(opportunity.get("path_key") or f"{opportunity.get('ticker')}|{opportunity.get('date')}")
    entry = _as_float(entries.get(key))
    path = paths.get(key)
    risk = _risk_fraction(entry, raw)
    after = replay_setup(spec.setup_id, raw, spec.parameters)
    values: dict[str, float | None] = {}
    stops: dict[str, bool] = {}
    for horizon in spec.horizons:
        value, stopped = r_multiple(path, risk, HORIZON_BARS[horizon])
        values[horizon], stops[horizon] = value, stopped
    return {
        "ticker": str(opportunity.get("ticker")),
        "date": str(opportunity.get("date")),
        "path_key": key,
        "rs_rating": _as_float(opportunity.get("rs_rating")),
        "before": dict(before),
        "after": after,
        "risk": risk,
        "r": values,
        "stopped": stops,
        "eligible_for_r": bool(path and risk is not None),
    }


def _block_for(as_of: str, spec: ExperimentSpec) -> str | None:
    current = date.fromisoformat(as_of)
    oos_start = date.fromisoformat(spec.oos_start)
    if current >= oos_start:
        return "oos"
    if current > date.fromisoformat(spec.train_end):
        return None
    purge_start = oos_start - timedelta(days=spec.purge_calendar_days)
    if current >= purge_start:
        return None
    return "is"


def _selection(points: Iterable[dict[str, Any]], state: str) -> list[dict[str, Any]]:
    return [point for point in points if bool((point[state] or {}).get("triggered"))]


def _rs_controls(
    selected: list[dict[str, Any]],
    pool: Iterable[dict[str, Any]],
    tolerance: float,
) -> tuple[list[dict[str, Any]], int]:
    """Match each pick to one non-picked, same-date point by closest RS rating."""
    selected_keys = {(point["ticker"], point["date"]) for point in selected}
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in pool:
        if not point["eligible_for_r"]:
            continue
        if (point["ticker"], point["date"]) not in selected_keys:
            by_date[point["date"]].append(point)
    used: set[tuple[str, str]] = set()
    matched: list[dict[str, Any]] = []
    unmatched = 0
    for target in sorted(selected, key=lambda point: (point["date"], point["ticker"])):
        target_rs = target["rs_rating"]
        if target_rs is None:
            unmatched += 1
            continue
        choices = [
            point for point in by_date[target["date"]]
            if (point["ticker"], point["date"]) not in used
            and point["rs_rating"] is not None
            and abs(point["rs_rating"] - target_rs) <= tolerance
        ]
        if not choices:
            unmatched += 1
            continue
        control = min(choices, key=lambda point: (abs(point["rs_rating"] - target_rs), point["ticker"]))
        used.add((control["ticker"], control["date"]))
        matched.append(control)
    return matched, unmatched


def _mean(values: Iterable[float | None]) -> float | None:
    clean = [value for value in values if value is not None]
    return round(fmean(clean), 4) if clean else None


def _summary(
    selected: list[dict[str, Any]],
    controls: list[dict[str, Any]],
    unmatched_controls: int,
    universe_count: int,
    spec: ExperimentSpec,
) -> dict[str, Any]:
    horizons: dict[str, Any] = {}
    for horizon in spec.horizons:
        selected_r = _mean(point["r"][horizon] for point in selected)
        control_r = _mean(point["r"][horizon] for point in controls)
        stopped = [point["stopped"][horizon] for point in selected if point["r"][horizon] is not None]
        horizons[horizon] = {
            "n": sum(point["r"][horizon] is not None for point in selected),
            "mean_r": selected_r,
            "control_n": sum(point["r"][horizon] is not None for point in controls),
            "rs_matched_control_mean_r": control_r,
            "mean_r_excess_vs_rs_control": (
                round(selected_r - control_r, 4)
                if selected_r is not None and control_r is not None else None
            ),
            "stop_out_rate": round(sum(stopped) / len(stopped), 4) if stopped else None,
        }
    return {
        "coverage": {
            "universe_opportunities": universe_count,
            "selected": len(selected),
            "selected_pct": round(len(selected) / universe_count * 100.0, 3) if universe_count else 0.0,
            "eligible_for_r": sum(point["eligible_for_r"] for point in selected),
        },
        "unmatched_rs_controls": unmatched_controls,
        "horizons": horizons,
    }


def _stability(selected: list[dict[str, Any]], controls: list[dict[str, Any]], spec: ExperimentSpec) -> dict[str, Any]:
    controls_by_year: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in controls:
        controls_by_year[point["date"][:4]].append(point)
    selected_by_year: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in selected:
        selected_by_year[point["date"][:4]].append(point)
    cells: dict[str, Any] = {}
    for year, rows in sorted(selected_by_year.items()):
        cell: dict[str, Any] = {"selected": len(rows), "horizons": {}}
        for horizon in spec.horizons:
            pick = _mean(row["r"][horizon] for row in rows)
            control = _mean(row["r"][horizon] for row in controls_by_year[year])
            cell["horizons"][horizon] = {
                "mean_r": pick,
                "control_mean_r": control,
                "excess": round(pick - control, 4) if pick is not None and control is not None else None,
            }
        cells[year] = cell
    return cells


def _examples(points: list[dict[str, Any]], spec: ExperimentSpec, limit: int = 5) -> list[dict[str, Any]]:
    ordered = sorted(points, key=lambda point: (-float(point["after"].get("score") or 0), point["date"], point["ticker"]))
    return [
        {
            "ticker": point["ticker"],
            "date": point["date"],
            "path_key": point["path_key"],
            "rs_rating": point["rs_rating"],
            "before_triggered": bool(point["before"].get("triggered")),
            "after_triggered": bool(point["after"].get("triggered")),
            "after_score": point["after"].get("score"),
            "failed_conditions": point["after"].get("failed_conditions", []),
            "raw_features": {
                key: (point["after"].get("raw_features") or {}).get(key)
                for key in ("atr10_over_atr50", "distance_to_pivot_pct", "volume_dryup_score")
            },
            "risk": point["risk"],
            "r": point["r"],
        }
        for point in ordered[:limit]
    ]


def run_experiment(
    spec: ExperimentSpec,
    opportunities: Iterable[Mapping[str, Any]],
    paths: Mapping[str, list[float]],
    entries: Mapping[str, float],
) -> dict[str, Any]:
    """Run one fixed-specification IS/OOS replay and produce audit-ready data."""
    points_by_block: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
    seen: set[tuple[str, str]] = set()
    discarded = 0
    for opportunity in opportunities:
        ticker, as_of = str(opportunity.get("ticker")), str(opportunity.get("date"))
        key = (ticker, as_of)
        if key in seen:
            raise ValueError(f"duplicate opportunity for (ticker, date): {ticker}, {as_of}")
        seen.add(key)
        block = _block_for(as_of, spec)
        if block is None:
            discarded += 1
            continue
        point = _point(opportunity, spec, paths, entries)
        if point is not None:
            points_by_block[block].append(point)

    blocks: dict[str, Any] = {}
    for block, points in points_by_block.items():
        before = _selection(points, "before")
        after = _selection(points, "after")
        before_controls, before_unmatched = _rs_controls(before, points, spec.rs_match_tolerance)
        after_controls, after_unmatched = _rs_controls(after, points, spec.rs_match_tolerance)
        blocks[block] = {
            "before": _summary(before, before_controls, before_unmatched, len(points), spec),
            "after": _summary(after, after_controls, after_unmatched, len(points), spec),
            "cell_stability": {
                "before": _stability(before, before_controls, spec),
                "after": _stability(after, after_controls, spec),
            },
            "examples": _examples(after, spec),
        }
    return {
        "experiment": asdict(spec),
        "method": {
            "outcome": "close-exit mean R; breaching close realizes the stop loss",
            "control": "same-date, non-selected nearest-RS match without replacement",
            "join_key": "(ticker, date)",
            "ranking_change": "none; pilot evidence only",
        },
        "input": {
            "opportunities_seen": len(seen),
            "discarded_by_temporal_or_purged_split": discarded,
            "paths_available": len(paths),
        },
        "blocks": blocks,
    }


def markdown_report(report: Mapping[str, Any]) -> str:
    """Render the decision-critical result in a compact human-readable form."""
    experiment = report["experiment"]
    lines = [
        f"# Setup experiment: {experiment['experiment_id']}",
        "",
        f"- Setup: `{experiment['setup_id']}`",
        f"- Pre-registration: `{experiment['preregistration']}`",
        f"- Parameters (fixed before OOS): `{experiment['parameters']}`",
        f"- Split: IS through {experiment['train_end']}; OOS from {experiment['oos_start']}; "
        f"purge {experiment['purge_calendar_days']} calendar days.",
        "- Status: pilot evidence only; this does not modify headline ranking or focus blend.",
    ]
    for block, data in report["blocks"].items():
        lines.extend(("", f"## {block.upper()}", "", "| state | coverage | 3m mean R | 3m control excess | 3m stop-out |", "|---|---:|---:|---:|---:|"))
        for state in ("before", "after"):
            summary = data[state]
            coverage = summary["coverage"]
            three_month = summary["horizons"].get("3m", {})
            lines.append(
                f"| {state} | {coverage['selected']}/{coverage['universe_opportunities']} "
                f"({coverage['selected_pct']}%) | {three_month.get('mean_r')} | "
                f"{three_month.get('mean_r_excess_vs_rs_control')} | {three_month.get('stop_out_rate')} |"
            )
        examples = data.get("examples") or []
        if examples:
            lines.extend(("", "Examples after replay:"))
            lines.extend(f"- {row['ticker']} on {row['date']} (RS {row['rs_rating']}, R {row['r']})" for row in examples)
    return "\n".join(lines) + "\n"
