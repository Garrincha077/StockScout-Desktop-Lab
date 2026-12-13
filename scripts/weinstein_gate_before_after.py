"""Before and after for the proposed weinstein actionability gate.

The gate demotes a weinstein signal out of `actionable_now` unless its 30-week
MA is rising past this project's flat line (2.0 = flat_slope_threshold_pct x
topping_max_slope_mult) and the breakout is under 8 weeks old.

Two earlier attempts to price it used `actionability` off the record, which is
the *candidate's* bucket, not weinstein's own. The first also filtered on
`primary_setup == "weinstein"` and produced the opposite conclusion. Neither is
the population the gate acts on.

This reconstructs weinstein's own bucket exactly. It can, because every branch
of the sub-state derivation in `setups/weinstein.py` reads fields that the cache
already stores, and because every sub-state has a bucket override - so the
generic `classify()` result is always replaced and never needs reimplementing.

The reconstruction is checked against `triggered_setups` before any of its
output is used: `result.triggered` is exactly `bucket in (actionable_now,
near_actionable, forming, watch)`, so agreement on that is a real test rather
than a restatement.

Usage:
    python scripts/weinstein_gate_before_after.py
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Any

from detector_grids import _baselines, _load

IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")

MAX_EXTENSION_PCT = 30.0          # weinstein.max_extension_from_30w_sma_pct
GATE_MIN_SLOPE_PCT = 2.0          # flat_slope_threshold_pct x topping_max_slope_mult
GATE_MAX_WEEKS = 8
TRIGGERED_BUCKETS = {"actionable_now", "near_actionable", "forming", "watch"}


def weinstein_bucket(raw: dict[str, Any]) -> str | None:
    """weinstein's own actionability, rebuilt from its recorded raw features."""
    close = raw.get("weekly_close")
    sma = raw.get("sma_30w")
    ext = raw.get("distance_to_30w_sma_pct")
    if close is None or sma is None or ext is None:
        return None
    ext = float(ext)
    slope = raw.get("sma_30w_slope_pct_over_lookback")
    slope = float(slope) if slope is not None else 0.0
    sma_rising = bool(raw.get("sma_30w_rising"))
    flat_or_rising = slope >= -0.5
    pre_base_ok = bool(raw.get("pre_base_ok"))
    weeks = raw.get("weeks_since_breakout")
    weeks = int(weeks) if weeks is not None else None
    at_high = bool(raw.get("at_26w_high"))
    vol = raw.get("weekly_vol_ratio")
    is_transition = bool(raw.get("stage_1_to_2_transition"))

    if float(close) <= float(sma):
        if -3.0 <= ext <= 1.0 and flat_or_rising and pre_base_ok:
            return "watch"                      # stage_1_late
        return "not_valid"
    if not sma_rising and not flat_or_rising:
        return "not_valid"
    if ext > MAX_EXTENSION_PCT or (weeks is not None and weeks > 26):
        return "extended_too_late"              # stage_2_extended
    if is_transition:
        return "actionable_now" if (at_high or (weeks or 99) <= 3) else "near_actionable"
    if at_high and sma_rising and (vol is None or float(vol) >= 1.4) \
            and (weeks is None or weeks <= 4) and pre_base_ok:
        return "actionable_now"                 # stage_2_breakout
    if ext < 15.0 and (weeks or 0) < 8 and pre_base_ok:
        return "near_actionable"                # stage_2_early
    if not pre_base_ok:
        return "excluded"                       # stage_2_no_base
    return "watch"                              # stage_2_mid


def passes_gate(raw: dict[str, Any]) -> bool:
    slope = raw.get("sma_30w_slope_pct_over_lookback")
    weeks = raw.get("weeks_since_breakout")
    return (
        slope is not None and float(slope) >= GATE_MIN_SLOPE_PCT
        and weeks is not None and int(weeks) <= GATE_MAX_WEEKS
    )


def _excess(rows: list[dict[str, Any]], base, h: str) -> list[float]:
    out = []
    for r in rows:
        v = (r.get("fwd") or {}).get(h)
        b = base.get((str(r.get("date")), h))
        if v is not None and b is not None:
            out.append((float(v) - b) * 100.0)
    return out


def _summary(rows: list[dict[str, Any]], base) -> str:
    cells = []
    for h in HORIZONS:
        vals = _excess(rows, base, h)
        cells.append(f"{statistics.fmean(vals):+6.2f}" if vals else f"{'—':>6}")
    obj = statistics.fmean(
        [statistics.fmean(_excess(rows, base, h)) for h in HORIZONS
         if _excess(rows, base, h)]
    ) if rows else 0.0
    return f"n={len(rows):6,}  3m {cells[0]}  6m {cells[1]}  obj {obj:+6.2f}"


def check_reconstruction(rows: list[dict[str, Any]]) -> None:
    agree = disagree = skipped = 0
    mismatch = Counter()
    for r in rows:
        raw = (r.get("setup_raw_features") or {}).get("weinstein")
        if not raw:
            skipped += 1
            continue
        bucket = weinstein_bucket(raw)
        if bucket is None:
            skipped += 1
            continue
        actually_triggered = "weinstein" in (r.get("triggered_setups") or [])
        rebuilt_triggered = bucket in TRIGGERED_BUCKETS
        if actually_triggered == rebuilt_triggered:
            agree += 1
        else:
            disagree += 1
            mismatch[(bucket, actually_triggered)] += 1
    total = agree + disagree
    pct = 100.0 * agree / total if total else 0.0
    print(f"Reconstruction check: {agree:,}/{total:,} agree with `triggered_setups` ({pct:.2f}%), "
          f"{skipped:,} without raw features")
    if mismatch:
        print("  disagreements:", dict(mismatch.most_common(5)))


def main() -> None:
    for label, windows in (("IN SAMPLE 2016-2022", IS_WINDOWS), ("HELD OUT 2023-2025", OOS_WINDOWS)):
        rows, baseline_by_date = _load(windows)
        base = _baselines(baseline_by_date)
        print(f"\n{'=' * 74}\n{label}  ({len(rows):,} records)\n{'=' * 74}")
        check_reconstruction(rows)

        own: list[tuple[str, dict, dict]] = []
        for r in rows:
            raw = (r.get("setup_raw_features") or {}).get("weinstein")
            if not raw:
                continue
            b = weinstein_bucket(raw)
            if b is not None:
                own.append((b, raw, r))

        before = [r for b, _raw, r in own if b == "actionable_now"]
        kept = [r for b, raw, r in own if b == "actionable_now" and passes_gate(raw)]
        demoted = [r for b, raw, r in own if b == "actionable_now" and not passes_gate(raw)]
        promoted_pool = [r for b, raw, r in own if b == "near_actionable" and passes_gate(raw)]

        print("\n  weinstein's own actionable_now")
        print(f"    before the gate   {_summary(before, base)}")
        print(f"    after  the gate   {_summary(kept, base)}")
        print(f"    demoted by it     {_summary(demoted, base)}")
        print("    (for contrast) near_actionable that passes the gate")
        print(f"                      {_summary(promoted_pool, base)}")


if __name__ == "__main__":
    main()
