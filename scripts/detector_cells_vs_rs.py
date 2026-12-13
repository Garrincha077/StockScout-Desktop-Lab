"""Are the two SHIP cells anything more than relative strength?

Rules pre-registered in `docs/prereg/2026-08-01-detector-cells-vs-rs.md`. Both
winning cells lead with a steeply rising 30-week average, and this project has
already caught `ema_stack_launch` being an RS proxy once. The grid's bar was the
detector unfiltered, which cannot tell the two apart.

Held-out block only. The cell's own selection fixes how many names to take per
date, so every arm holds the same count on the same dates and the comparison is
not a portfolio-size effect in disguise.

Usage:
    python scripts/detector_cells_vs_rs.py
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any

from detector_grids import GRIDS, _baselines, _load, _select, _triggered

OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
MIN_GAIN = 0.25

# The two cells that cleared the grid, copied from its output verbatim.
CELLS: dict[str, dict[str, float]] = {
    "ema_stack_launch": {
        "weekly_stack_width_pct": 3.62,
        "prior_pressure_score": 53.3,
        "weekly_30w_slope_pct": 2.92,
    },
    "weinstein": {
        "sma_30w_slope_pct_over_lookback": 2.45,
        "weekly_vol_ratio": 0.78,
        "distance_to_30w_sma_pct": 19.45,
        "weeks_since_breakout": 8,
    },
}


def _objective(rows: list[dict[str, Any]], base) -> float:
    means = []
    for h in HORIZONS:
        vals = []
        for r in rows:
            v = (r.get("fwd") or {}).get(h)
            b = base.get((str(r.get("date")), h))
            if v is not None and b is not None:
                vals.append((float(v) - b) * 100.0)
        if vals:
            means.append(statistics.fmean(vals))
    return statistics.fmean(means) if means else float("nan")


def _by_date(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r.get("date"))].append(r)
    return out


def _rs_matched(pool_by_date, counts: dict[str, int]) -> list[dict[str, Any]]:
    """The same number of names per date, taken by `rs_rating` descending."""
    picked: list[dict[str, Any]] = []
    for date, k in counts.items():
        pool = pool_by_date.get(date) or []
        picked.extend(
            sorted(pool, key=lambda r: -(float(r.get("rs_rating") or 0.0)))[:k]
        )
    return picked


def main() -> None:
    rows, baseline_by_date = _load(OOS_WINDOWS)
    base = _baselines(baseline_by_date)
    universe_by_date = _by_date(rows)
    print(f"held out: {len(rows):,} records over {len(universe_by_date)} dates\n")

    for detector, params in CELLS.items():
        assert detector in GRIDS, detector
        triggered = _triggered(rows, detector)
        cell = _select(triggered, detector, params)
        counts = {d: len(v) for d, v in _by_date(cell).items()}

        arms = {
            "cell": cell,
            "rs-within": _rs_matched(_by_date(triggered), counts),
            "rs-universe": _rs_matched(universe_by_date, counts),
        }

        print("=" * 74)
        print(f"{detector}   cell keeps {len(cell):,} of {len(triggered):,} "
              f"triggered records over {len(counts)} dates")
        print("=" * 74)
        scores = {}
        for name, subset in arms.items():
            obj = _objective(subset, base)
            scores[name] = obj
            print(f"  {name:<14} n={len(subset):>6,}  obj {obj:+6.2f}")

        gaps = {
            "rs-within": scores["cell"] - scores["rs-within"],
            "rs-universe": scores["cell"] - scores["rs-universe"],
        }
        for name, gap in gaps.items():
            print(f"  cell - {name:<12} {gap:+6.2f}   "
                  f"{'PASS' if gap >= MIN_GAIN else 'FAIL'} (needs >= +{MIN_GAIN})")
        ok = all(g >= MIN_GAIN for g in gaps.values())
        print(f"  => {'write it in' if ok else 'NOT written in'}\n")


if __name__ == "__main__":
    main()
