"""Does the bottom decile damage the screen's ordering?

Rules pre-registered in `docs/prereg/2026-08-01-screen-ordering.md` and honoured
here unchanged: tune on `n1`+`n2`, apply the winner unchanged to `n3`, objective
is the mean of the 3m and 6m excess against the **same-date** all-liquid mean,
and a cell must have at least 12 of the 36 held-out dates contributing.

Why the screen and not the blend: `headline_ranking` is stage-2 only, and
`1B_mature_base` is stage 1 while `4A_fresh_breakdown` is stage 4, so a penalty
inside `candidate_blend_score` cannot reach the report or the phone. The screen
sorts by raw `score`, and there the names do appear.

Usage:
    python scripts/screen_ordering_grid.py
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from stock_scout.scoring.focus_blend import STAGE_AVOID

CACHE = Path("reports_benchmark/deep_2026")
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
PORTFOLIO_SIZES = (10, 25, 50, 100)
PENALTIES = (5.0, 10.0, 20.0, 40.0, 80.0)
MIN_OOS_DATES = 12
TOP_K_STABILITY = 3
MIN_GAIN = 0.25
# `fwd` is stored as a fraction; every excess number on record in
# docs/PRODUCTION_GOAL.md - and the +0.25 bar registered for this run - is in
# percentage points. Scale once, here, so the two cannot drift apart.
SCALE = 100.0


def _load(windows: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in windows:
        with gzip.open(CACHE / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            out.extend(json.load(fh).get("records") or [])
    return out


def _is_avoid(record: dict[str, Any]) -> bool:
    return str(record.get("weinstein_substage") or "") in STAGE_AVOID


class Block:
    """One time block, grouped by date, because the benchmark is the day."""

    def __init__(self, rows: list[dict[str, Any]]):
        self.by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            self.by_date[str(r.get("date"))].append(r)
        self.baseline: dict[tuple[str, str], float] = {}
        for date, rs in self.by_date.items():
            for h in HORIZONS:
                vals = [
                    float(r["fwd"][h])
                    for r in rs
                    if (r.get("fwd") or {}).get(h) is not None
                ]
                if vals:
                    self.baseline[(date, h)] = statistics.fmean(vals)

    def score(self, key: Callable[[dict[str, Any]], float], k: int,
              keep: Callable[[dict[str, Any]], bool] | None = None
              ) -> tuple[float, int]:
        """Mean excess of the top `k` per date, and how many dates contributed."""
        per_horizon: dict[str, list[float]] = {h: [] for h in HORIZONS}
        dates = 0
        for date, rs in self.by_date.items():
            pool = [r for r in rs if keep(r)] if keep else rs
            if not pool:
                continue
            top = sorted(pool, key=key, reverse=True)[:k]
            contributed = False
            for h in HORIZONS:
                base = self.baseline.get((date, h))
                if base is None:
                    continue
                vals = [
                    float(r["fwd"][h]) - base
                    for r in top
                    if (r.get("fwd") or {}).get(h) is not None
                ]
                if vals:
                    per_horizon[h].append(statistics.fmean(vals))
                    contributed = True
            if contributed:
                dates += 1
        means = [statistics.fmean(v) for v in per_horizon.values() if v]
        return (statistics.fmean(means) * SCALE if means else float("nan")), dates


def _raw(r: dict[str, Any]) -> float:
    return float(r.get("score") or 0.0)


def _penalised(points: float) -> Callable[[dict[str, Any]], float]:
    """`score` with `points` docked off anything the holdout says to avoid."""
    def key(record: dict[str, Any]) -> float:
        return _raw(record) - (points if _is_avoid(record) else 0.0)
    return key


def _arms() -> list[tuple[str, Callable, Callable | None]]:
    return [
        ("incumbent", _raw, None),
        ("exclude", _raw, lambda r: not _is_avoid(r)),
        *((f"penalty_{p:g}", _penalised(p), None) for p in PENALTIES),
    ]


def main() -> None:
    is_block = Block(_load(IS_WINDOWS))
    oos_block = Block(_load(OOS_WINDOWS))
    print(f"in sample : {len(is_block.by_date)} dates")
    print(f"held out  : {len(oos_block.by_date)} dates\n")

    rows = []
    for name, key, keep in _arms():
        for k in PORTFOLIO_SIZES:
            is_obj, _ = is_block.score(key, k, keep)
            oos_obj, oos_dates = oos_block.score(key, k, keep)
            rows.append({"arm": name, "k": k, "is": is_obj,
                         "oos": oos_obj, "oos_dates": oos_dates})

    base = {r["k"]: r for r in rows if r["arm"] == "incumbent"}
    print(f"{'arm':<14}{'K':>5}{'IS':>9}{'OOS':>9}{'d(IS)':>9}{'d(OOS)':>9}{'dates':>7}")
    for r in sorted(rows, key=lambda r: (r["k"], -r["is"])):
        b = base[r["k"]]
        print(f"{r['arm']:<14}{r['k']:>5}{r['is']:>9.2f}{r['oos']:>9.2f}"
              f"{r['is'] - b['is']:>9.2f}{r['oos'] - b['oos']:>9.2f}{r['oos_dates']:>7}")

    contenders = [r for r in rows if r["arm"] != "incumbent"]
    winner = max(contenders, key=lambda r: r["is"] - base[r["k"]]["is"])
    wb = base[winner["k"]]
    gain_is = winner["is"] - wb["is"]
    gain_oos = winner["oos"] - wb["oos"]

    top = sorted(contenders, key=lambda r: r["is"] - base[r["k"]]["is"],
                 reverse=True)[:TOP_K_STABILITY]
    stability = statistics.median(r["oos"] - base[r["k"]]["oos"] for r in top)

    print(f"\nin-sample pick: {winner['arm']} at K={winner['k']}  "
          f"(+{gain_is:.2f} in sample)")
    print(f"  1 primary   : held out {gain_oos:+.2f} against the incumbent's "
          f"{wb['oos']:.2f}  -> {'PASS' if gain_oos >= MIN_GAIN else 'FAIL'} "
          f"(needs >= +{MIN_GAIN})")
    print(f"  2 coverage  : {winner['oos_dates']} of 36 dates contribute  -> "
          f"{'PASS' if winner['oos_dates'] >= MIN_OOS_DATES else 'FAIL'} "
          f"(needs >= {MIN_OOS_DATES})")
    print(f"  3 stability : median of the top {TOP_K_STABILITY} in-sample cells "
          f"is {stability:+.2f} held out  -> "
          f"{'PASS' if stability >= MIN_GAIN else 'FAIL'}")
    print("  top 3 in sample: "
          + ", ".join(f"{r['arm']}@{r['k']} ({r['oos'] - base[r['k']]['oos']:+.2f} oos)"
                      for r in top))

    passed = (gain_oos >= MIN_GAIN
              and winner["oos_dates"] >= MIN_OOS_DATES
              and stability >= MIN_GAIN)
    print(f"\n=> {'SHIP' if passed else 'NOTHING SHIPS'}")


if __name__ == "__main__":
    main()
