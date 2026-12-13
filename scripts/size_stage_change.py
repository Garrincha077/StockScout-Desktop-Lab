"""How many names would move if an inside_range top had to have a non-rising MA?

The RS fix reached one branch of `_detect_main_stage`; it did not reach the one
that fires first. When a name sits inside a range whose prior move was up,
[stage_classifier.py:311](src/stock_scout/pipeline/stage_classifier.py:311)
returns stage 3 before any moving average is consulted. MAR at a new high, 14.5%
above a 30-week MA rising 2.7% a week, comes out `3A_early_distribution` through
exactly that door.

This prices the door before opening it: how many classifications sit behind it,
how many distinct names, and - the part that decides - what those names earn
against the same-day universe, split in time so the answer cannot be fitted.

    python size_inside_range.py w1.json.gz ... w6.json.gz
"""
from __future__ import annotations

import contextlib
import io
import statistics
import sys
from collections import defaultdict

if sys.platform == "win32":
    with contextlib.suppress(AttributeError, io.UnsupportedOperation):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

from stock_scout.backtest.calibration import baseline_mean_for_date
from stock_scout.backtest.signal_cache import read_cache

FROM = "2016-01-01"
HORIZONS = ("1m", "3m", "6m")


def load(paths):
    recs = []
    base: dict[str, dict[str, list[float]]] = {}
    for p in paths:
        c = read_cache(p, keep_raw_features=set())
        for r in c["stage_records"]:
            if str(r.get("date")) >= FROM:
                recs.append(r)
        for d, v in c["baseline_by_date"].items():
            if d >= FROM:
                base[d] = v
        del c
    return recs, base


def excess(rows, base, h):
    vals = []
    for r in rows:
        ret = (r.get("fwd") or {}).get(h)
        if ret is None:
            continue
        b = baseline_mean_for_date(base, str(r.get("date")), h)
        if b is not None:
            vals.append(float(ret) - b)
    if not vals:
        return None, 0
    return statistics.mean(vals) * 100.0, len(vals)


def line(label, rows, base, blocks=None):
    cells = []
    for h in HORIZONS:
        m, _n = excess(rows, base, h)
        cells.append(f"{m:>+8.2f}" if m is not None else f"{'-':>8}")
    tick = len({r.get("ticker") for r in rows})
    out = f"{label:<44}{len(rows):>9,}{tick:>8,}" + "".join(cells)
    if blocks:
        for blk in blocks:
            sub = [r for r in rows if blk[0] <= str(r.get("date")) <= blk[1]]
            m, _ = excess(sub, base, "3m")
            out += f"{m:>+9.2f}" if m is not None else f"{'-':>9}"
    print(out)


def main() -> int:
    recs, base = load(sys.argv[1:])
    dates = sorted({str(r.get("date")) for r in recs})
    cut = dates[int(len(dates) * 0.7)]
    blocks = [(dates[0], cut), (cut, dates[-1])]
    print(f"{len(recs):,} stage records from {dates[0]} to {dates[-1]} "
          f"({len(dates)} dates); split at {cut}")

    s3 = [r for r in recs if r.get("stage") == 3]
    s2 = [r for r in recs if r.get("stage") == 2]

    print("\n-- where do the stage 3 labels come from --")
    by_branch = defaultdict(list)
    for r in s3:
        by_branch[(str(r.get("stage_range_state")), str(r.get("stage_origin")))].append(r)
    for k, rows in sorted(by_branch.items(), key=lambda kv: -len(kv[1])):
        rising = sum(1 for r in rows if r.get("ma_direction") == "rising")
        print(f"   {k[0]:<16}{k[1]:<16}{len(rows):>9,}  rising MA {100.0*rising/len(rows):>5.1f}%")

    hdr = (f"\n{'group':<44}{'n':>9}{'names':>8}"
           + "".join(f"{h:>8}" for h in HORIZONS)
           + f"{'3m early':>9}{'3m late':>9}")
    print(hdr)

    def is_candidate(r):
        return (r.get("stage") == 3
                and str(r.get("stage_range_state")) == "inside_range"
                and str(r.get("stage_origin")) == "from_advance"
                and r.get("ma_direction") == "rising"
                and isinstance(r.get("ext_pct"), (int, float))
                and r["ext_pct"] > 0)

    cand = [r for r in recs if is_candidate(r)]
    rest3 = [r for r in s3 if not is_candidate(r)]
    line("stage 3 -> would become stage 2", cand, base, blocks)
    line("stage 3 that stays stage 3", rest3, base, blocks)
    line("stage 3 (all, today)", s3, base, blocks)
    line("stage 2 (all, today)", s2, base, blocks)
    line("stage 2 after the change", s2 + cand, base, blocks)

    print("\n-- the candidate bucket, sliced by how far above the MA --")
    bands = [(0, 5), (5, 10), (10, 20), (20, 1e9)]
    for lo, hi in bands:
        rows = [r for r in cand if lo <= r["ext_pct"] < hi]
        if rows:
            line(f"   ext {lo:g}-{hi:g}%", rows, base, blocks)

    print("\n-- and by slope of the 30-week MA --")
    for lo, hi in [(0, 1), (1, 2), (2, 4), (4, 1e9)]:
        rows = [r for r in cand
                if isinstance(r.get("slope_pct"), (int, float)) and lo <= r["slope_pct"] < hi]
        if rows:
            line(f"   slope {lo:g}-{hi:g}%", rows, base, blocks)

    # Pre-registered before running: if MAR is misfiled because it sits pinned at
    # the top of its range above a rising MA, this must rise monotonically AND
    # hold in both blocks. No pattern means the branch is right and the
    # complaint was about one name.
    print("\n-- pre-registered: by position in the range --")
    for lo, hi in [(0.0, 0.4), (0.4, 0.7), (0.7, 0.9), (0.9, 1.01)]:
        rows = [r for r in cand
                if isinstance(r.get("range_pos"), (int, float)) and lo <= r["range_pos"] < hi]
        if rows:
            line(f"   range_pos {lo:g}-{hi:g}", rows, base, blocks)
    print("   (same slice on the stage 3 records that would NOT move)")
    for lo, hi in [(0.0, 0.4), (0.4, 0.7), (0.7, 0.9), (0.9, 1.01)]:
        rows = [r for r in rest3
                if isinstance(r.get("range_pos"), (int, float)) and lo <= r["range_pos"] < hi]
        if rows:
            line(f"   range_pos {lo:g}-{hi:g}", rows, base, blocks)

    # Does the substage the classifier already assigns separate these on its own?
    # If it does, the design is sound and nothing needs changing.
    print("\n-- does the existing 3A/3B substage already say this? --")
    for sub in sorted({str(r.get("substage")) for r in s3}):
        rows = [r for r in s3 if str(r.get("substage")) == sub]
        if len(rows) >= 200:
            line(f"   {sub}", rows, base, blocks)
    print("   -- and inside the candidate bucket alone --")
    for sub in sorted({str(r.get("substage")) for r in cand}):
        rows = [r for r in cand if str(r.get("substage")) == sub]
        if len(rows) >= 200:
            line(f"   {sub}", rows, base, blocks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
