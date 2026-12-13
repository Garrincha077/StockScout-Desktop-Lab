"""The ranking grid, re-run on the fresh 2016+ cache.

Rules were pre-registered in `a77f4c7` on 2026-07-28 and are honoured here
unchanged: tune on dates <= 2022-12-31, apply the winner unchanged to the rest,
objective is the mean of the 3m and 6m excess against the same-date all-liquid
baseline, and a cell must hold positions on at least 80% of its block's dates.

Why it is being re-run at all: the original was executed ad hoc against caches
written 2026-07-26, before the classifier changes, and only the pre-registration
and the result went into git - the script did not. A result that cannot be
reproduced cannot be defended, so this time it is a file.

One honest deviation from the pre-registration. It says 131 weight vectors on a
0.1 lattice; that count cannot be reconstructed from a script that was never
committed, and 131 is not the size of any obvious lattice over four factors.
This uses the full lattice - every composition of 10 into four non-negative
parts, 286 vectors - which is a superset and, being wider, is if anything a
harder test: a bigger search degrades more at its argmax. That is exactly what
the stability median exists to catch.

Usage:
    python scripts/rank_grid.py
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

CACHE = Path("reports_benchmark/deep_2026")
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
PORTFOLIO_SIZES = (10, 15, 25, 50)
MIN_DATE_COVERAGE = 0.80
TOP_K_STABILITY = 10
LATTICE_STEPS = 10

FACTORS = ("score", "rs_rating", "setup_quality", "actionability")
ACTIONABILITY_POINTS = {
    "actionable_now": 100.0,
    "near_actionable": 75.0,
    "forming": 55.0,
    "watch": 35.0,
    "stage_only": 20.0,
}
# The incumbent, from scoring/focus_blend.py. Not re-typed as numbers here by
# choice - it is imported, so this cannot drift from what the product ships.
STAGE_FAVOURED = ("2B_healthy_advance", "2C_extended_advance")
STAGE_AVOID = ("1B_mature_base", "4A_fresh_breakdown")

STAGE_RESTRICTIONS = {
    "none": lambda stage, sub: True,
    "stage_2": lambda stage, sub: stage == 2,
    "2B_2C": lambda stage, sub: sub in STAGE_FAVOURED,
    "stages_1_2": lambda stage, sub: stage in (1, 2),
    "exclude_avoid": lambda stage, sub: sub not in STAGE_AVOID,
}


def _load(windows: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in windows:
        with gzip.open(CACHE / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            out.extend(json.load(fh).get("records") or [])
    return out


def _weight_vectors() -> list[tuple[float, ...]]:
    """Every composition of 10 into four non-negative parts, over 10."""
    out = []
    for a in range(LATTICE_STEPS + 1):
        for b in range(LATTICE_STEPS + 1 - a):
            for c in range(LATTICE_STEPS + 1 - a - b):
                d = LATTICE_STEPS - a - b - c
                out.append((a / 10.0, b / 10.0, c / 10.0, d / 10.0))
    return out


class Block:
    """One time block, flattened into arrays so the grid is dot products."""

    def __init__(self, rows: list[dict[str, Any]]):
        self.dates = sorted({str(r.get("date")) for r in rows})
        date_ix = {d: i for i, d in enumerate(self.dates)}

        factors = np.zeros((len(rows), len(FACTORS)), dtype=np.float64)
        excess = {h: np.full(len(rows), np.nan) for h in HORIZONS}
        self.date_of = np.zeros(len(rows), dtype=np.int32)
        keep_stage = {name: np.zeros(len(rows), dtype=bool) for name in STAGE_RESTRICTIONS}

        # Same-date mean per horizon: the benchmark is the day, not the decade.
        sums: dict[tuple[str, str], list[float]] = defaultdict(list)
        for r in rows:
            fwd = r.get("fwd") or {}
            for h in HORIZONS:
                v = fwd.get(h)
                if v is not None:
                    sums[(str(r.get("date")), h)].append(float(v))
        base = {k: statistics.fmean(v) for k, v in sums.items() if v}

        for i, r in enumerate(rows):
            factors[i, 0] = float(r.get("score") or 0.0)
            factors[i, 1] = float(r.get("rs_rating") or 0.0)
            factors[i, 2] = float(r.get("setup_quality") or 0.0)
            factors[i, 3] = ACTIONABILITY_POINTS.get(str(r.get("actionability") or ""), 0.0)
            d = str(r.get("date"))
            self.date_of[i] = date_ix[d]
            fwd = r.get("fwd") or {}
            for h in HORIZONS:
                v = fwd.get(h)
                b = base.get((d, h))
                if v is not None and b is not None:
                    excess[h][i] = (float(v) - b) * 100.0
            stage = r.get("weinstein_stage")
            sub = str(r.get("weinstein_substage") or "")
            stage = int(stage) if stage is not None else -1
            for name, fn in STAGE_RESTRICTIONS.items():
                keep_stage[name][i] = fn(stage, sub)

        self.factors = factors
        self.excess = excess
        self.keep_stage = keep_stage
        # Rows usable at all: both horizons known.
        self.usable = ~np.isnan(excess["3m"]) & ~np.isnan(excess["6m"])
        self.rows_by_date: dict[str, np.ndarray] = {}
        for i, d in enumerate(self.dates):
            self.rows_by_date[d] = np.where(self.date_of == i)[0]

    def evaluate(self, weights: tuple[float, ...], restriction: str,
                 sizes: tuple[int, ...]) -> dict[int, dict[str, float]]:
        """Mean excess per portfolio size, plus how many dates could be filled."""
        mask = self.keep_stage[restriction] & self.usable
        scores = self.factors @ np.asarray(weights)
        biggest = max(sizes)
        picked: dict[int, dict[str, list[float]]] = {
            k: {h: [] for h in HORIZONS} for k in sizes
        }
        filled = dict.fromkeys(sizes, 0)
        for d in self.dates:
            idx = self.rows_by_date[d]
            idx = idx[mask[idx]]
            if idx.size == 0:
                continue
            take = min(biggest, idx.size)
            # argpartition then sort only the head: the tail order is irrelevant
            # and sorting a whole day's universe 5,720 times is the cost here.
            head = idx[np.argpartition(-scores[idx], take - 1)[:take]]
            head = head[np.argsort(-scores[head])]
            for k in sizes:
                if idx.size < k:
                    continue
                filled[k] += 1
                sel = head[:k]
                for h in HORIZONS:
                    picked[k][h].append(float(np.mean(self.excess[h][sel])))
        out: dict[int, dict[str, float]] = {}
        for k in sizes:
            coverage = filled[k] / len(self.dates) if self.dates else 0.0
            per_h = {
                h: statistics.fmean(picked[k][h]) if picked[k][h] else float("nan")
                for h in HORIZONS
            }
            out[k] = {
                **per_h,
                "objective": statistics.fmean([per_h[h] for h in HORIZONS]),
                "coverage": coverage,
                "dates": filled[k],
            }
        return out


def main() -> None:
    from stock_scout.scoring.focus_blend import RS_QUALITY_BLEND

    is_block = Block(_load(IS_WINDOWS))
    oos_block = Block(_load(OOS_WINDOWS))
    print(f"IS {len(is_block.date_of):,} records over {len(is_block.dates)} dates; "
          f"OOS {len(oos_block.date_of):,} over {len(oos_block.dates)}")

    incumbent_w = tuple(RS_QUALITY_BLEND.get(f, 0.0) for f in FACTORS)
    inc_is = is_block.evaluate(incumbent_w, "none", PORTFOLIO_SIZES)[10]
    inc_oos = oos_block.evaluate(incumbent_w, "none", PORTFOLIO_SIZES)[10]
    print(f"\nIncumbent rs_quality {incumbent_w} at K=10")
    print(f"  IS  obj {inc_is['objective']:+.2f}   3m {inc_is['3m']:+.2f}  6m {inc_is['6m']:+.2f}")
    print(f"  OOS obj {inc_oos['objective']:+.2f}   3m {inc_oos['3m']:+.2f}  6m {inc_oos['6m']:+.2f}")

    vectors = _weight_vectors()
    cells = len(vectors) * len(STAGE_RESTRICTIONS) * len(PORTFOLIO_SIZES)
    print(f"\nSearching {len(vectors)} weight vectors x {len(STAGE_RESTRICTIONS)} stage "
          f"restrictions x {len(PORTFOLIO_SIZES)} sizes = {cells:,} cells")

    scored: list[dict[str, Any]] = []
    for w in vectors:
        for restriction in STAGE_RESTRICTIONS:
            per_k = is_block.evaluate(w, restriction, PORTFOLIO_SIZES)
            for k, stats in per_k.items():
                if stats["coverage"] < MIN_DATE_COVERAGE:
                    continue
                scored.append({"weights": w, "restriction": restriction, "k": k,
                               "is": stats})
    scored.sort(key=lambda c: c["is"]["objective"], reverse=True)
    print(f"  eligible after the 80% date-coverage rule: {len(scored):,}")

    def _label(c: dict[str, Any]) -> str:
        w = ", ".join(f"{f}={v:g}" for f, v in zip(FACTORS, c["weights"], strict=True) if v)
        return f"[{w}] stage={c['restriction']} K={c['k']}"

    winner = scored[0]
    w_oos = oos_block.evaluate(winner["weights"], winner["restriction"], (winner["k"],))[winner["k"]]
    print(f"\nIS winner  {_label(winner)}")
    print(f"  IS  obj {winner['is']['objective']:+.2f}")
    print(f"  OOS obj {w_oos['objective']:+.2f}   3m {w_oos['3m']:+.2f}  6m {w_oos['6m']:+.2f}"
          f"   dates {w_oos['dates']}/{len(oos_block.dates)}")

    top = scored[:TOP_K_STABILITY]
    top_oos = []
    print("\nTen best in sample, held out:")
    for c in top:
        o = oos_block.evaluate(c["weights"], c["restriction"], (c["k"],))[c["k"]]
        top_oos.append(o["objective"])
        print(f"  IS {c['is']['objective']:+7.2f}  OOS {o['objective']:+7.2f}   {_label(c)}")
    stability = statistics.median(top_oos)

    bar = inc_oos["objective"]
    primary = w_oos["objective"] > bar
    stable = stability > bar
    print(f"\nBar (incumbent rs_quality K=10, held out): {bar:+.2f}")
    print(f"  primary   {'PASS' if primary else 'FAIL'}   {w_oos['objective']:+.2f} vs {bar:+.2f}")
    print(f"  stability {'PASS' if stable else 'FAIL'}   median {stability:+.2f} "
          f"(range {min(top_oos):+.2f} .. {max(top_oos):+.2f})")
    verdict = "adopt" if (primary and stable) else ("one lucky cell" if primary else "incumbent stands")
    print(f"  VERDICT: {verdict}")


if __name__ == "__main__":
    main()
