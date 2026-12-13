"""Does the shipped weinstein promotion beat sorting the same signals by RS?

Registered in the addendum to `docs/prereg/2026-08-01-detector-cells-vs-rs.md`.
The rule under test is `min_promote_slope_pct = 3.5` from `17c3fd8`: a
`stage_2_early` signal whose 30-week average is rising at least that much over
the lookback is promoted from `near_actionable` to `actionable_now`.

The bucket reconstruction is imported rather than rewritten, so this cannot
drift from the one that was validated against `triggered_setups` at 99.99 %.

Usage:
    python scripts/weinstein_promotion_vs_rs.py
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any

from weinstein_gate_before_after import (
    HORIZONS,
    IS_WINDOWS,
    OOS_WINDOWS,
    _baselines,
    _load,
    weinstein_bucket,
)

MIN_PROMOTE_SLOPE_PCT = 3.5     # WeinsteinSetupConfig.min_promote_slope_pct
MIN_GAIN = 0.25


def _stage_2_early(raw: dict[str, Any]) -> bool:
    """The one sub-state the promotion can move.

    `weinstein_bucket` returns `near_actionable` for exactly this branch and for
    nothing else, so the bucket is the test.
    """
    return weinstein_bucket(raw) == "near_actionable"


def _objective(rows: list[dict[str, Any]], base) -> float:
    means = []
    for h in HORIZONS:
        vals = [
            (float(r["fwd"][h]) - base[(str(r["date"]), h)]) * 100.0
            for r in rows
            if (r.get("fwd") or {}).get(h) is not None and (str(r["date"]), h) in base
        ]
        if vals:
            means.append(statistics.fmean(vals))
    return statistics.fmean(means) if means else float("nan")


def _by_date(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r.get("date"))].append(r)
    return out


def _rs_matched(pool_by_date, counts: dict[str, int]) -> list[dict[str, Any]]:
    picked: list[dict[str, Any]] = []
    for date, k in counts.items():
        pool = pool_by_date.get(date) or []
        picked.extend(sorted(pool, key=lambda r: -(float(r.get("rs_rating") or 0.0)))[:k])
    return picked


def main() -> None:
    for label, windows in (("IN SAMPLE 2016-2022", IS_WINDOWS),
                           ("HELD OUT 2023-2025", OOS_WINDOWS)):
        rows = _load(windows)
        base = _baselines(rows)

        triggered: list[dict[str, Any]] = []
        early: list[dict[str, Any]] = []
        promoted: list[dict[str, Any]] = []
        for r in rows:
            raw = (r.get("setup_raw_features") or {}).get("weinstein")
            if not raw:
                continue
            bucket = weinstein_bucket(raw)
            if bucket in {"actionable_now", "near_actionable", "forming", "watch"}:
                triggered.append(r)
            if bucket != "near_actionable":
                continue
            early.append(r)
            slope = raw.get("sma_30w_slope_pct_over_lookback")
            if slope is not None and float(slope) >= MIN_PROMOTE_SLOPE_PCT:
                promoted.append(r)

        counts = {d: len(v) for d, v in _by_date(promoted).items()}
        rs_within = _rs_matched(_by_date(triggered), counts)
        rs_universe = _rs_matched(_by_date(rows), counts)

        print("=" * 74)
        print(f"{label}   weinstein triggered={len(triggered):,}  "
              f"stage_2_early={len(early):,}  promoted={len(promoted):,} "
              f"over {len(counts)} dates")
        print("=" * 74)
        arms = {
            "promoted cohort": promoted,
            "stage_2_early it left behind": [r for r in early if r not in promoted],
            "rs-within": rs_within,
            "rs-universe": rs_universe,
        }
        scores = {}
        for name, subset in arms.items():
            scores[name] = _objective(subset, base)
            print(f"  {name:<30} n={len(subset):>6,}  obj {scores[name]:+6.2f}")

        gap = scores["promoted cohort"] - scores["rs-within"]
        print(f"  promoted - rs-within  {gap:+6.2f}   "
              f"{'PASS' if gap >= MIN_GAIN else 'FAIL'} (needs >= +{MIN_GAIN})\n")


if __name__ == "__main__":
    main()
