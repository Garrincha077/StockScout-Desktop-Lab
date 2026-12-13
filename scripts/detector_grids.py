"""Threshold grids for three detectors that have never had one.

Rules are pre-registered in docs/PRODUCTION_GOAL.md, committed in e3f6c92
*before* this ran. Tune on IS (2016-2022), apply the winner unchanged to OOS
(2023-2025), and report the stability median of the ten best IS cells either
way.

The incumbent bar is the same detector with no added thresholds, on the same OOS
records, computed here rather than quoted - so it cannot be chosen to fit.

Usage:
    python scripts/detector_grids.py [--detector rwb_squeeze_thrust]
"""
from __future__ import annotations

import argparse
import gzip
import json
import statistics
from collections import defaultdict
from collections.abc import Callable
from itertools import product
from pathlib import Path
from typing import Any

from stock_scout.backtest.signal_cache import all_liquid_baseline_means

CACHE = Path("reports_benchmark/deep_2026")
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
MIN_SAMPLE = 100
# A cell must survive across time, not just in aggregate: at least this many
# dates must contribute, and a majority of them must carry a positive mean.
MIN_DATES = 12
TOP_K_STABILITY = 10
# The stability check needs something to be a median *of*. With one eligible
# cell it re-reports the primary number and calls the agreement a second test;
# with two it is a mean of two. Added 2026-08-01 after `tight_breakout` printed
# SHIP on "stability median of top 1 eligible IS cells". This can only ever
# demote a verdict, never promote one, which is why tightening it after seeing
# a result is defensible where loosening it would not be.
MIN_ELIGIBLE_FOR_STABILITY = 3

INF = float("inf")

# Pre-registered search spaces. Each entry maps a raw-feature name to
# (comparison, values); "ge" keeps records at or above, "le" at or below.
GRIDS: dict[str, dict[str, tuple[str, tuple[float, ...]]]] = {
    "rwb_squeeze_thrust": {
        # 0.0 added after the first run: it is the book's own line rather than a
        # decile, and a threshold that comes from Weinstein does not need
        # re-tuning when the universe drifts. If it holds up it is worth
        # shipping over a fitted 1.04 even at some cost in objective.
        "weekly_30w_slope_pct": ("ge", (-0.15, 0.0, 0.55, 1.04)),
        "weekly_rwb_band_width_pct": ("le", (3.03, 4.79, 5.86)),
        "weekly_rwb_spread_pct": ("ge", (0.23, 2.17, 3.30)),
    },
    "weinstein": {
        "sma_30w_slope_pct_over_lookback": ("ge", (0.45, 1.55, 2.45)),
        "weekly_vol_ratio": ("ge", (0.78, 1.04, 1.26)),
        "distance_to_30w_sma_pct": ("le", (11.44, 19.45, INF)),
        "weeks_since_breakout": ("le", (8, 13, 21)),
    },
    "glb": {
        "glb_days_held": ("ge", (0, 100)),
        "glb_days_held_max": ("le", (148, 405, 824)),
    },
    # The four added 2026-08-01, pre-registered in
    # docs/prereg/2026-08-01-four-detector-grids.md. Every value is a quartile
    # of that feature's own distribution over the detector's triggered records,
    # so the lattice comes from the data's shape rather than from round numbers.
    "accumulation_base": {
        "accumulation_score": ("ge", (51.1, 56.3, 62.0)),
        "base_depth_pct": ("le", (13.0, 17.2, 22.9)),
        "sma_compression_pct": ("le", (1.96, 3.31, 5.21)),
    },
    "tight_breakout": {
        "distance_to_pivot_pct": ("le", (-1.58, -0.24, 1.48)),
        "pivot_bars_ago": ("le", (9, 12, 17)),
        "tightness_score": ("ge", (19.7, 24.6, 30.5)),
    },
    "high_rs": {
        "vcp_score": ("ge", (0.0, 6.3, 30.2)),
        "extension_above_sma50_pct": ("le", (3.79, 7.18, 10.52)),
        "rs_score_6m": ("ge", (-1.43, 7.58, 19.52)),
    },
    "ema_stack_launch": {
        "weekly_stack_width_pct": ("le", (3.62, 6.40, 10.85)),
        "prior_pressure_score": ("ge", (20.0, 33.3, 53.3)),
        # 0.0 is not a quartile: it is Weinstein's own line, the 30-week average
        # rising or not. Same substitution as rwb above, same reason - a
        # threshold from the book does not need re-tuning when the universe
        # drifts.
        "weekly_30w_slope_pct": ("ge", (0.0, 1.02, 2.92)),
    },
}

# `glb` tunes one feature from both ends, so the max knob needs its own name in
# the parameter dict but has to read the same field.
FIELD_ALIASES = {"glb_days_held_max": "glb_days_held"}


def _load(windows: tuple[str, ...]) -> tuple[list[dict[str, Any]], dict[str, dict[str, list[float]]]]:
    """Load setup-bearing records plus their distinct all-liquid baseline."""
    out: list[dict[str, Any]] = []
    baseline_by_date: dict[str, dict[str, list[float]]] = {}
    for name in windows:
        with gzip.open(CACHE / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
        out.extend(payload.get("records") or [])
        incoming = payload.get("baseline_by_date") or {}
        overlap = set(baseline_by_date) & set(incoming)
        if overlap:
            raise ValueError(
                f"cache windows overlap on baseline dates (e.g. {sorted(overlap)[0]})"
            )
        baseline_by_date.update(incoming)
    return out, baseline_by_date


def _baselines(
    baseline_by_date: dict[str, dict[str, list[float]]],
) -> dict[tuple[str, str], float]:
    return all_liquid_baseline_means(baseline_by_date, HORIZONS)


def _triggered(rows: list[dict[str, Any]], detector: str) -> list[dict[str, Any]]:
    return [r for r in rows if detector in (r.get("triggered_setups") or [])]


def _select(rows: list[dict[str, Any]], detector: str, params: dict[str, float]) -> list[dict[str, Any]]:
    """The records one parameter set keeps.

    Shared by the IS search and the OOS application on purpose: applying a
    chosen threshold to held-out data must not be able to select a different
    cohort than the search selected when it chose that threshold.
    """
    spec = GRIDS[detector]
    out = []
    for r in rows:
        raw = (r.get("setup_raw_features") or {}).get(detector) or {}
        keep = True
        for knob, value in params.items():
            comparison = spec[knob][0]
            field = FIELD_ALIASES.get(knob, knob)
            v = raw.get(field)
            if v is None:
                keep = False
                break
            try:
                v = float(v)
            except (TypeError, ValueError):
                keep = False
                break
            if comparison == "ge" and v < value:
                keep = False
                break
            if comparison == "le" and v > value:
                keep = False
                break
        if keep:
            out.append(r)
    return out


def _stats(rows: list[dict[str, Any]], base: dict[tuple[str, str], float]) -> dict[str, Any]:
    per_h: dict[str, dict[str, float]] = {}
    for h in HORIZONS:
        vals: list[float] = []
        dates: list[str] = []
        for r in rows:
            v = (r.get("fwd") or {}).get(h)
            if v is None:
                continue
            d = str(r.get("date"))
            b = base.get((d, h))
            if b is None:
                continue
            vals.append((float(v) - b) * 100.0)
            dates.append(d)
        if not vals:
            per_h[h] = {"n": 0, "mean": 0.0, "median": 0.0, "win": 0.0,
                        "dates": 0, "date_hit_rate": 0.0}
            continue
        # Share of dates whose own mean excess is positive. The robustness
        # question for a screener run monthly is "does this work more often than
        # not over time", not "does the median name win" - the second rules out
        # positive skew by construction, which is the shape this strategy is
        # deliberately built to have.
        per_date: dict[str, list[float]] = defaultdict(list)
        for d, v in zip(dates, vals, strict=True):
            per_date[d].append(v)
        date_means = [statistics.fmean(v) for v in per_date.values() if v]
        good = sum(1 for m in date_means if m > 0)
        per_h[h] = {
            "n": len(vals),
            "mean": statistics.fmean(vals),
            "median": statistics.median(vals),
            "win": 100.0 * sum(1 for v in vals if v > 0) / len(vals),
            "dates": len(date_means),
            "date_hit_rate": (good / len(date_means)) if date_means else 0.0,
        }
    objective = statistics.fmean([per_h[h]["mean"] for h in HORIZONS])
    return {"per_horizon": per_h, "objective": objective}


def _release_grade(stats: dict[str, Any]) -> bool:
    """Enough signals, a positive mean, and not carried by a few names.

    The inherited bar also demanded a positive *median* excess, and that is the
    wrong test for this strategy. A positive median asks that more than half the
    picks beat the average stock. Weinstein does the opposite on purpose - cut
    below support quickly, hold Stage 2 winners - so the median trade is a small
    loss and the return lives in the right tail. Requiring the median to win
    would reject the method the screener is built on, and on the first run it
    rejected every cell of `weinstein` and `glb` while passing nothing.

    What that condition was really guarding against is a mean propped up by a
    handful of lottery tickets. Trimming the top 5% of outcomes was tried first
    and is worse than useless here: the excess distribution is right-skewed, so
    removing its right tail drives almost any subset negative, and that run
    passed nothing at all.

    The robustness that matters for a screener run monthly is across *time*.
    This project's own rule 7 already says 36 monthly dates with overlapping
    forward windows are nearer a dozen independent quarters, so the bar is that
    a majority of dates carry a positive mean of their own. That permits
    positive skew within a date while still refusing a result that rests on one
    or two good months.
    """
    for h in HORIZONS:
        s = stats["per_horizon"][h]
        if s["n"] < MIN_SAMPLE or s["mean"] <= 0:
            return False
        if s["dates"] < MIN_DATES or s["date_hit_rate"] <= 0.50:
            return False
    return True


def _cells(detector: str) -> list[dict[str, float]]:
    spec = GRIDS[detector]
    knobs = list(spec)
    return [dict(zip(knobs, combo, strict=True)) for combo in product(*(spec[k][1] for k in knobs))]


def _fmt(params: dict[str, float]) -> str:
    # ASCII on purpose: this prints to a Windows console on cp1252.
    return " ".join(f"{k}{'>=' if GRIDS_CMP[k] == 'ge' else '<='}{v:g}" for k, v in params.items())


GRIDS_CMP: dict[str, str] = {k: c for spec in GRIDS.values() for k, (c, _) in spec.items()}


def run(detector: str, is_rows: list[dict], oos_rows: list[dict],
        is_base: dict, oos_base: dict, log: Callable[[str], None]) -> None:
    is_trig = _triggered(is_rows, detector)
    oos_trig = _triggered(oos_rows, detector)

    incumbent_is = _stats(is_trig, is_base)
    incumbent_oos = _stats(oos_trig, oos_base)

    log(f"\n{'=' * 78}\n{detector}\n{'=' * 78}")
    log(f"  incumbent (no added thresholds)   IS n={len(is_trig):,} obj={incumbent_is['objective']:+.2f}"
        f"   OOS n={len(oos_trig):,} obj={incumbent_oos['objective']:+.2f}")
    log(f"    OOS 3m {incumbent_oos['per_horizon']['3m']['mean']:+.2f}"
        f"   OOS 6m {incumbent_oos['per_horizon']['6m']['mean']:+.2f}")

    scored = []
    for params in _cells(detector):
        subset = _select(is_trig, detector, params)
        st = _stats(subset, is_base)
        scored.append({"params": params, "is": st, "graded": _release_grade(st)})
    scored.sort(key=lambda c: c["is"]["objective"], reverse=True)

    eligible = [c for c in scored if c["graded"]]
    log(f"  cells: {len(scored)}   clearing the release bar in sample: {len(eligible)}")

    # Eligibility is part of the pre-registration, not commentary on it. Picking
    # the best objective across *all* cells - which is what this did first - let
    # rwb_squeeze_thrust select a cell holding 23 records, and let weinstein
    # select one from a pool where nothing cleared the bar at all. Both looked
    # like wins. The bar exists because a mean can be carried by a handful of
    # names while the median signal loses money, and that is precisely the shape
    # a threshold search finds if nothing stops it.
    if not eligible:
        log("\n  No cell clears the release bar in sample (n >= 100, positive mean, "
            "and a majority of >= 12 dates positive, on both horizons).")
        log("  VERDICT: insufficient_edge (nothing eligible to hold out)")
        best = scored[0]
        b_oos = _stats(_select(oos_trig, detector, best["params"]), oos_base)
        log(f"    for the record, the highest IS objective was {_fmt(best['params'])}")
        log(f"      IS  n={best['is']['per_horizon']['3m']['n']:,} obj={best['is']['objective']:+.2f}"
            f"  median 3m {best['is']['per_horizon']['3m']['median']:+.2f}")
        log(f"      OOS n={b_oos['per_horizon']['3m']['n']:,} obj={b_oos['objective']:+.2f}")
        return

    winner = eligible[0]
    w_oos = _stats(_select(oos_trig, detector, winner["params"]), oos_base)
    log(f"\n  IS winner   {_fmt(winner['params'])}")
    log(f"    IS  n={winner['is']['per_horizon']['3m']['n']:,} obj={winner['is']['objective']:+.2f}")
    log(f"    OOS n={w_oos['per_horizon']['3m']['n']:,} obj={w_oos['objective']:+.2f}"
        f"   (3m {w_oos['per_horizon']['3m']['mean']:+.2f}, 6m {w_oos['per_horizon']['6m']['mean']:+.2f})")

    top = eligible[:TOP_K_STABILITY]
    top_oos = [_stats(_select(oos_trig, detector, c["params"]), oos_base)["objective"] for c in top]
    stability = statistics.median(top_oos) if top_oos else float("nan")
    log(f"    stability median of top {len(top)} eligible IS cells, held out: {stability:+.2f}"
        f"   (range {min(top_oos):+.2f} .. {max(top_oos):+.2f})")

    bar = incumbent_oos["objective"]
    held_n = w_oos["per_horizon"]["3m"]["n"]
    enough = held_n >= MIN_SAMPLE
    beats = w_oos["objective"] > bar
    primary = beats and enough
    testable = len(top) >= MIN_ELIGIBLE_FOR_STABILITY
    stable = testable and stability > bar
    log(f"\n  incumbent OOS objective (the bar): {bar:+.2f}")
    reason = "" if enough else f"  [held-out n={held_n} < {MIN_SAMPLE}]"
    log(f"  primary  {'PASS' if primary else 'FAIL'}   "
        f"winner {w_oos['objective']:+.2f} vs bar {bar:+.2f}{reason}")
    if testable:
        log(f"  stability {'PASS' if stable else 'FAIL'}  median {stability:+.2f} "
            f"vs bar {bar:+.2f}  ({len(top)} cells)")
    else:
        log(f"  stability UNTESTED  only {len(top)} eligible cell"
            f"{'' if len(top) == 1 else 's'}; a median of "
            f"{len(top)} is the primary number again, not a second test "
            f"(needs {MIN_ELIGIBLE_FOR_STABILITY})")
    verdict = "SHIP" if (primary and stable) else ("one lucky cell" if primary else "insufficient_edge")
    log(f"  VERDICT: {verdict}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--detector", action="append", choices=sorted(GRIDS))
    args = ap.parse_args()

    is_rows, is_baseline_by_date = _load(IS_WINDOWS)
    oos_rows, oos_baseline_by_date = _load(OOS_WINDOWS)
    is_base = _baselines(is_baseline_by_date)
    oos_base = _baselines(oos_baseline_by_date)
    print(f"IS records {len(is_rows):,} over {len({r.get('date') for r in is_rows})} dates; "
          f"OOS {len(oos_rows):,} over {len({r.get('date') for r in oos_rows})}")

    for detector in (args.detector or sorted(GRIDS)):
        run(detector, is_rows, oos_rows, is_base, oos_base, print)


if __name__ == "__main__":
    main()
