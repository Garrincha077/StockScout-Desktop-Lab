"""What does promoting the winning `ema_stack_launch` cell do to its buckets?

The cell cleared the grid (`+3.23` held out against a bar of `+0.03`) and both
RS controls (`+2.52` over the same names-per-date taken by `rs_rating` from the
detector's own signals). This prices the product change that follows: members
move up one rung from wherever their phase puts them.

**One field is missing and this is honest about it.** The detector's bucket for
`follow_through` is `near_actionable if (up_week and rel_vol >= 1.0) else watch`,
and `up_week` is not in `setup_raw_features`, so the bucket cannot be rebuilt
exactly. Rather than re-run a 2h40m cache to add one boolean, the effect is
**bounded**: every number is computed twice, once assuming `up_week` is true for
every record and once assuming it is false for every record. The truth is
between them, so a conclusion that holds at both ends holds.

Usage:
    python scripts/ema_stack_promotion.py
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any

from detector_grids import _baselines, _load, _select, _triggered

BLOCKS = (("IN SAMPLE 2016-2022", ("n1", "n2")), ("HELD OUT 2023-2025", ("n3",)))
HORIZONS = ("3m", "6m")
DETECTOR = "ema_stack_launch"
CELL = {
    "weekly_stack_width_pct": 3.62,
    "prior_pressure_score": 53.3,
    "weekly_30w_slope_pct": 2.92,
}
# EmaStackLaunchSetupConfig defaults, read off config/schema.py rather than
# remembered: strong_thrust_rel_volume 2.0, min_close_location 0.55.
STRONG_THRUST_REL_VOLUME = 2.0
MIN_CLOSE_LOCATION = 0.55

RUNGS = ["not_valid", "watch", "near_actionable", "actionable_now"]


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


def _bucket(record: dict[str, Any], *, up_week: bool) -> str:
    """The detector's own rung, with `up_week` supplied by the caller."""
    phase = record.get("ema_stack_sub_state")
    raw = (record.get("setup_raw_features") or {}).get(DETECTOR) or {}
    rel_vol = raw.get("current_thrust_rel_volume")
    rel_vol = float(rel_vol) if rel_vol is not None else None
    clv = raw.get("current_thrust_close_location")
    clv = float(clv) if clv is not None else None

    if phase == "extended_leader":
        return "watch"
    if phase == "stack_thrust":
        strong = rel_vol is not None and rel_vol >= STRONG_THRUST_REL_VOLUME
        return "actionable_now" if (strong and clv is not None and clv >= 0.65) else "near_actionable"
    if phase == "early_ignition":
        return "near_actionable"
    if phase == "follow_through":
        return "near_actionable" if (up_week and (rel_vol or 0.0) >= 1.0) else "watch"
    if phase in ("coil_watch", "failed_thrust"):
        return "watch"
    return "not_valid"


def _promote(bucket: str) -> str:
    i = RUNGS.index(bucket)
    return RUNGS[min(i + 1, len(RUNGS) - 1)]


def main() -> None:
    for label, windows in BLOCKS:
        rows, baseline_by_date = _load(windows)
        base = _baselines(baseline_by_date)
        triggered = _triggered(rows, DETECTOR)
        cell_ids = {id(r) for r in _select(triggered, DETECTOR, CELL)}

        print("=" * 78)
        print(f"{label}   triggered={len(triggered):,}  cell={len(cell_ids):,}")
        print("=" * 78)

        for assumption in (True, False):
            before: dict[str, list] = defaultdict(list)
            after: dict[str, list] = defaultdict(list)
            for r in triggered:
                b = _bucket(r, up_week=assumption)
                before[b].append(r)
                after[_promote(b) if id(r) in cell_ids else b].append(r)

            print(f"\n  assuming up_week = {assumption} for every record")
            print(f"    {'bucket':<18}{'n before':>10}{'obj before':>12}"
                  f"{'n after':>10}{'obj after':>11}{'delta':>9}")
            for rung in reversed(RUNGS):
                b_rows, a_rows = before.get(rung, []), after.get(rung, [])
                if not b_rows and not a_rows:
                    continue
                ob = _objective(b_rows, base) if b_rows else float("nan")
                oa = _objective(a_rows, base) if a_rows else float("nan")
                print(f"    {rung:<18}{len(b_rows):>10,}{ob:>+12.2f}"
                      f"{len(a_rows):>10,}{oa:>+11.2f}{oa - ob:>+9.2f}")
        print()


if __name__ == "__main__":
    main()
