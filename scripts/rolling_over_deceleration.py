"""Price the half of `_is_rolling_over` that has never been measured.

The rule has two conditions. The slope must be at or under
`flat_slope_threshold_pct x topping_max_slope_mult` (1.0 x 2.0 = 2.0), and it
must not be steepening. The first was measured when the rule landed in 94c399a.
The second never was, because nothing recorded `slope_prior_pct` until 49cd544 -
the reading the rule depends on was not in the data.

It is now, so this asks what that half is worth on its own.

The deceleration test only changes an outcome in a narrow band: a name inside a
range from an advance, whose slope is under the 2.0 ceiling but over the 1.0
flat band, and which is steepening rather than flattening. Everywhere else the
two conditions agree. So this compares that band against the names that reach
stage 3 through the same branch, on the same dates.

Excess is against the same-date mean over every stage record, as everywhere
else here. IS is 2016-2022, OOS is 2023-2025, and nothing is fitted - this is a
measurement, not a search.

Usage:
    python scripts/rolling_over_deceleration.py
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import defaultdict
from pathlib import Path

CACHE = Path("reports_benchmark/deep_2026")
WINDOWS = ("n1", "n2", "n3")
IS_END = "2022-12-31"

FLAT_BAND = 1.0          # stage_analysis.flat_slope_threshold_pct
CEILING = 1.0 * 2.0      # x topping_max_slope_mult
HORIZONS = ("3m", "6m")


def _load() -> list[dict]:
    out: list[dict] = []
    for name in WINDOWS:
        path = CACHE / f"{name}.json.gz"
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            out.extend(json.load(fh).get("stage_records") or [])
    return out


def _baselines(rows: list[dict]) -> dict[tuple[str, str], float]:
    """Same-date mean forward return, per horizon. The benchmark is the day."""
    buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        fwd = r.get("fwd") or {}
        for h in HORIZONS:
            v = fwd.get(h)
            if v is not None:
                buckets[(str(r.get("date")), h)].append(float(v))
    return {k: statistics.fmean(v) for k, v in buckets.items() if v}


def _excess(r: dict, h: str, base: dict[tuple[str, str], float]) -> float | None:
    v = (r.get("fwd") or {}).get(h)
    if v is None:
        return None
    b = base.get((str(r.get("date")), h))
    if b is None:
        return None
    return (float(v) - b) * 100.0


def _cohort(r: dict) -> str | None:
    """Which side of the deceleration test this record falls on.

    Only records that reach the `inside_range` + `from_advance` branch and pass
    the ceiling are in scope; for the rest the two conditions never disagree.
    """
    if r.get("stage_range_state") != "inside_range":
        return None
    if r.get("stage_origin") != "from_advance":
        return None
    slope = r.get("slope_pct")
    if slope is None:
        return None
    slope = float(slope)
    if slope > CEILING:
        return None  # not a top under either reading
    prior = r.get("slope_prior_pct")
    if prior is None:
        # Deliberately allowed through by the rule: an absent reading is not
        # evidence. Counted separately so its size is visible.
        return "no_prior"
    if float(slope) > float(prior):
        # Steepening. The rule keeps it out of stage 3 only when it is also
        # above the flat band; under the band it is called a top anyway.
        return "steepening_above_band" if slope > FLAT_BAND else "steepening_under_band"
    return "flattening"


def main() -> None:
    rows = _load()
    base = _baselines(rows)

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        c = _cohort(r)
        if c is None:
            continue
        block = "IS" if str(r.get("date")) <= IS_END else "OOS"
        groups[(c, block)].append(r)

    order = ["flattening", "steepening_above_band", "steepening_under_band", "no_prior"]
    print(f"Stage records: {len(rows):,}   dates: {len({r.get('date') for r in rows})}")
    print()
    print(f"{'cohort':<24} {'block':<4} {'n':>7} {'3m':>8} {'6m':>8}")
    print("-" * 56)
    for c in order:
        for block in ("IS", "OOS"):
            rs = groups.get((c, block)) or []
            if not rs:
                continue
            cells = []
            for h in HORIZONS:
                vals = [x for x in (_excess(r, h, base) for r in rs) if x is not None]
                cells.append(f"{statistics.fmean(vals):+8.2f}" if vals else f"{'—':>8}")
            print(f"{c:<24} {block:<4} {len(rs):>7,} {cells[0]} {cells[1]}")
        print()

    moved = sum(len(groups.get(("steepening_above_band", b)) or []) for b in ("IS", "OOS"))
    total = sum(len(v) for v in groups.values())
    share = 100.0 * moved / total if total else 0.0
    print(f"The deceleration half changes the verdict on {moved:,} of {total:,} "
          f"in-branch records ({share:.2f}%).")
    print()

    # The cohort table above compares the three groups. The decision needs the
    # thing the rule actually produces: stage 3. Stage 3 exists to be avoided,
    # so it is better when it is *more* negative.
    print("Stage 3 through this branch, as shipped vs with the deceleration half removed:")
    print(f"{'':<28} {'block':<4} {'n':>7} {'3m':>8} {'6m':>8}")
    print("-" * 60)
    for label, cohorts in (
        ("as shipped", ("flattening", "steepening_under_band", "no_prior")),
        ("without deceleration half", ("flattening", "steepening_under_band",
                                       "steepening_under_band", "no_prior",
                                       "steepening_above_band")),
    ):
        for block in ("IS", "OOS"):
            rs: list[dict] = []
            for c in dict.fromkeys(cohorts):
                rs.extend(groups.get((c, block)) or [])
            if not rs:
                continue
            cells = []
            for h in HORIZONS:
                vals = [x for x in (_excess(r, h, base) for r in rs) if x is not None]
                cells.append(f"{statistics.fmean(vals):+8.2f}" if vals else f"{'—':>8}")
            print(f"{label:<28} {block:<4} {len(rs):>7,} {cells[0]} {cells[1]}")
        print()


if __name__ == "__main__":
    main()
