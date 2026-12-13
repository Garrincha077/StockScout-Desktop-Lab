"""How should Stage 2 be ranked - by return, or by return per unit of risk?

Rules pre-registered in `docs/prereg/2026-08-01-stage2-ranking.md`. Both
objectives are declared there and both are reported here, because today has
already shown they disagree sharply and reading only one would be choosing after
the fact.

`excess_per_risk` divides by the distance to the 30-week line, which is where a
Weinstein stop goes. That assumes fixed-fractional risk sizing - a constant
fraction of equity risked per position - so a 5% stop earns four times the
position of a 20% stop. It is the only reading under which the arms compare.

Usage:
    python scripts/stage2_ranking_grid.py
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

CACHE = Path("reports_benchmark/deep_2026")
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
PORTFOLIO_SIZES = (10, 25, 50, 100)
MIN_OOS_DATES = 12
MIN_DATE_COVERAGE = 0.80
TOP_K_STABILITY = 3
MIN_ELIGIBLE_FOR_STABILITY = 3
MIN_GAIN = 0.05
RISK_FLOOR_PCT = 3.0
NEAR_LINE_MAX_EXT = 5.0
# An arm must beat the incumbent on a *majority of dates*, not only on average.
#
# This is not a new standard invented after seeing the result - it is the one
# `detector_grids._release_grade` has enforced all along, and leaving it out of
# this file was an oversight. It matters here more than anywhere, because
# `excess_per_risk` divides by a floored denominator, so one month of
# near-the-line names with large excess can carry an entire arm.
#
# It caught exactly that: `rs` at K=25 was the in-sample pick and cleared every
# other criterion, while beating the incumbent on 17 of 36 held-out dates with a
# median date difference of -0.050. Its whole margin was one month - remove that
# single date and +0.078 becomes +0.005.
MIN_DATE_WIN_RATE = 0.50

ACTIONABILITY_POINTS = {
    "actionable_now": 100.0, "near_actionable": 75.0,
    "forming": 55.0, "watch": 35.0, "stage_only": 20.0,
}
BLEND = {"score": 0.35, "rs_rating": 0.30, "setup_quality": 0.25, "actionability": 0.10}


def _load(windows: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in windows:
        with gzip.open(CACHE / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            out.extend(json.load(fh).get("records") or [])
    return out


def _ext(r: dict[str, Any]) -> float | None:
    v = ((r.get("setup_raw_features") or {}).get("weinstein") or {}).get(
        "distance_to_30w_sma_pct"
    )
    return float(v) if v is not None else None


def _risk(r: dict[str, Any]) -> float:
    e = _ext(r)
    return max(RISK_FLOOR_PCT, e if e is not None else RISK_FLOOR_PCT)


def _blend(r: dict[str, Any]) -> float:
    return (
        BLEND["score"] * float(r.get("score") or 0.0)
        + BLEND["rs_rating"] * float(r.get("rs_rating") or 0.0)
        + BLEND["setup_quality"] * float(r.get("setup_quality") or 0.0)
        + BLEND["actionability"] * ACTIONABILITY_POINTS.get(str(r.get("actionability") or ""), 0.0)
    )


def _rs(r: dict[str, Any]) -> float:
    return float(r.get("rs_rating") or 0.0)


def _near_line(r: dict[str, Any]) -> bool:
    e = _ext(r)
    return e is not None and 0.0 <= e <= NEAR_LINE_MAX_EXT


def _weinstein(r: dict[str, Any]) -> bool:
    return "weinstein" in (r.get("triggered_setups") or [])


ARMS: dict[str, tuple[Callable, Callable | None]] = {
    "incumbent": (_blend, None),
    "rs": (_rs, None),
    "weinstein-rs": (_rs, _weinstein),
    "near-line": (_rs, _near_line),
    "near-line-blend": (_blend, _near_line),
    "weinstein-near-line": (_rs, lambda r: _weinstein(r) and _near_line(r)),
}


class Block:
    def __init__(self, rows: list[dict[str, Any]]):
        stage2 = [r for r in rows if r.get("weinstein_stage") == 2]
        self.by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in stage2:
            self.by_date[str(r.get("date"))].append(r)
        # The benchmark is the whole liquid universe on that date, not stage 2.
        self.baseline: dict[tuple[str, str], float] = {}
        per_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            per_date[str(r.get("date"))].append(r)
        for date, rs in per_date.items():
            for h in HORIZONS:
                vals = [float(x["fwd"][h]) for x in rs if (x.get("fwd") or {}).get(h) is not None]
                if vals:
                    self.baseline[(date, h)] = statistics.fmean(vals)
        self.n_dates = len(per_date)

    def per_date_adj(self, key, keep, k: int) -> dict[str, float]:
        """`excess_per_risk` for each date on its own, for the majority rule."""
        out: dict[str, float] = {}
        for date, rows in self.by_date.items():
            pool = [r for r in rows if keep(r)] if keep else rows
            if not pool:
                continue
            top = sorted(pool, key=key, reverse=True)[:k]
            adj = []
            for h in HORIZONS:
                base = self.baseline.get((date, h))
                if base is None:
                    continue
                vals = [
                    ((float(r["fwd"][h]) - base) * 100.0) / _risk(r)
                    for r in top
                    if (r.get("fwd") or {}).get(h) is not None
                ]
                if vals:
                    adj.append(statistics.fmean(vals))
            if adj:
                out[date] = statistics.fmean(adj)
        return out

    def score(self, key, keep, k: int) -> tuple[float, float, int]:
        """(excess, excess_per_risk, dates that contributed)."""
        raw: list[float] = []
        adj: list[float] = []
        dates = 0
        for date, rows in self.by_date.items():
            pool = [r for r in rows if keep(r)] if keep else rows
            if not pool:
                continue
            top = sorted(pool, key=key, reverse=True)[:k]
            per_h_raw, per_h_adj = [], []
            for h in HORIZONS:
                base = self.baseline.get((date, h))
                if base is None:
                    continue
                vals = [
                    ((float(r["fwd"][h]) - base) * 100.0, _risk(r))
                    for r in top
                    if (r.get("fwd") or {}).get(h) is not None
                ]
                if vals:
                    per_h_raw.append(statistics.fmean(v for v, _ in vals))
                    per_h_adj.append(statistics.fmean(v / rk for v, rk in vals))
            if per_h_raw:
                raw.append(statistics.fmean(per_h_raw))
                adj.append(statistics.fmean(per_h_adj))
                dates += 1
        return (
            statistics.fmean(raw) if raw else float("nan"),
            statistics.fmean(adj) if adj else float("nan"),
            dates,
        )


def main() -> None:
    is_block = Block(_load(IS_WINDOWS))
    oos_block = Block(_load(OOS_WINDOWS))
    print(f"stage 2 records: in sample over {len(is_block.by_date)} dates, "
          f"held out over {len(oos_block.by_date)} of {oos_block.n_dates}\n")

    rows = []
    for name, (key, keep) in ARMS.items():
        for k in PORTFOLIO_SIZES:
            i_raw, i_adj, i_dates = is_block.score(key, keep, k)
            o_raw, o_adj, o_dates = oos_block.score(key, keep, k)
            rows.append({"arm": name, "k": k, "is_raw": i_raw, "is_adj": i_adj,
                         "oos_raw": o_raw, "oos_adj": o_adj,
                         "is_dates": i_dates, "oos_dates": o_dates})

    base = {r["k"]: r for r in rows if r["arm"] == "incumbent"}
    print(f"{'arm':<22}{'K':>4}{'IS exc':>9}{'OOS exc':>9}"
          f"{'IS /risk':>10}{'OOS /risk':>11}{'d(OOS/risk)':>13}{'dates':>7}")
    for r in sorted(rows, key=lambda r: (r["k"], -r["is_adj"])):
        b = base[r["k"]]
        print(f"{r['arm']:<22}{r['k']:>4}{r['is_raw']:>+9.2f}{r['oos_raw']:>+9.2f}"
              f"{r['is_adj']:>+10.3f}{r['oos_adj']:>+11.3f}"
              f"{r['oos_adj'] - b['oos_adj']:>+13.3f}{r['oos_dates']:>7}")

    eligible = [
        r for r in rows
        if r["arm"] != "incumbent"
        and r["oos_dates"] >= MIN_OOS_DATES
        and r["is_dates"] >= MIN_DATE_COVERAGE * len(is_block.by_date)
        and r["oos_dates"] >= MIN_DATE_COVERAGE * len(oos_block.by_date)
    ]
    print(f"\ncells clearing the coverage rule: {len(eligible)} of {len(rows) - len(base)}")
    if not eligible:
        print("=> NOTHING SHIPS (no arm holds positions often enough)")
        return

    # The date-majority rule, applied to every eligible cell before the winner
    # is chosen, so a cell carried by one month cannot be the in-sample pick.
    for r in eligible:
        key, keep = ARMS[r["arm"]]
        for label, block in (("is", is_block), ("oos", oos_block)):
            arm_dates = block.per_date_adj(key, keep, r["k"])
            inc_dates = block.per_date_adj(*ARMS["incumbent"], r["k"])
            common = sorted(set(arm_dates) & set(inc_dates))
            wins = sum(1 for d in common if arm_dates[d] > inc_dates[d])
            r[f"{label}_win_rate"] = wins / len(common) if common else 0.0
            r[f"{label}_median_gap"] = (
                statistics.median(arm_dates[d] - inc_dates[d] for d in common)
                if common else float("nan")
            )

    print(f"\n{'arm':<22}{'K':>4}{'IS win%':>9}{'OOS win%':>10}"
          f"{'IS med gap':>12}{'OOS med gap':>13}")
    for r in sorted(eligible, key=lambda r: -r["is_adj"]):
        print(f"{r['arm']:<22}{r['k']:>4}{r['is_win_rate'] * 100:>8.0f}%"
              f"{r['oos_win_rate'] * 100:>9.0f}%"
              f"{r['is_median_gap']:>+12.3f}{r['oos_median_gap']:>+13.3f}")

    robust = [r for r in eligible if r["is_win_rate"] > MIN_DATE_WIN_RATE]
    print(f"\ncells also beating the incumbent on a majority of in-sample dates: "
          f"{len(robust)} of {len(eligible)}")
    if not robust:
        print("=> NOTHING SHIPS (no arm wins on more dates than it loses)")
        return
    eligible = robust

    winner = max(eligible, key=lambda r: r["is_adj"] - base[r["k"]]["is_adj"])
    wb = base[winner["k"]]
    gain = winner["oos_adj"] - wb["oos_adj"]
    top = sorted(eligible, key=lambda r: r["is_adj"] - base[r["k"]]["is_adj"],
                 reverse=True)[:TOP_K_STABILITY]
    testable = len(top) >= MIN_ELIGIBLE_FOR_STABILITY
    stability = statistics.median(r["oos_adj"] - base[r["k"]]["oos_adj"] for r in top)

    print(f"\nin-sample pick: {winner['arm']} at K={winner['k']}")
    print(f"  1 primary   : held out {gain:+.3f} per unit risk against the incumbent's "
          f"{wb['oos_adj']:+.3f}  -> {'PASS' if gain >= MIN_GAIN else 'FAIL'} "
          f"(needs >= +{MIN_GAIN})")
    print(f"  2 coverage  : {winner['oos_dates']} of {oos_block.n_dates} dates  -> "
          f"{'PASS' if winner['oos_dates'] >= MIN_OOS_DATES else 'FAIL'}")
    if testable:
        print(f"  3 stability : median of the top {len(top)} in-sample cells is "
              f"{stability:+.3f} held out -> {'PASS' if stability >= MIN_GAIN else 'FAIL'}")
    else:
        print(f"  3 stability : UNTESTED, only {len(top)} eligible cells")
    print(f"  raw excess  : {winner['is_raw']:+.2f} in sample, {winner['oos_raw']:+.2f} held out "
          f"-> {'ok' if min(winner['is_raw'], winner['oos_raw']) > 0 else 'NEGATIVE, blocks the ship'}")

    print(f"  4 majority   : beats the incumbent on {winner['oos_win_rate'] * 100:.0f}% of "
          f"held-out dates, median gap {winner['oos_median_gap']:+.3f}  -> "
          f"{'PASS' if winner['oos_win_rate'] > MIN_DATE_WIN_RATE else 'FAIL'}")

    passed = (
        gain >= MIN_GAIN
        and winner["oos_dates"] >= MIN_OOS_DATES
        and testable and stability >= MIN_GAIN
        and min(winner["is_raw"], winner["oos_raw"]) > 0
        and winner["oos_win_rate"] > MIN_DATE_WIN_RATE
    )
    print(f"\n=> {'SHIP' if passed else 'NOTHING SHIPS'}")


if __name__ == "__main__":
    main()
