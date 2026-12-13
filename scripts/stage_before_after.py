"""Did the classifier change earn its keep? Same dates, same universe, two labels.

Step 5 of the stage plan, and it carries a pre-committed retraction: the RS fix
was made on the argument that real stage 2 names were being filed under 3A, so
stage 2's excess return had to *rise*. If it does not, the argument was wrong and
the change comes back out.

Two stage-record caches are compared bucket by bucket, with a time split so a
number that only works in one regime cannot pass as a result. Nothing is
re-scanned; both caches already exist.

The join is on `(ticker, date)` and not on date, which is the whole reason this
script exists rather than a pair of report reads. A full backtest classifies a
stage only where some detector fired; a `--stages-only` pass has no detector to
fire and classifies everything. Comparing them by date alone put 14,074 extra
names into the second set and showed stage 4 gaining +1.58 at 6m - a difference
in who was measured, wearing the clothes of a difference in labelling.

    python scripts/stage_before_after.py --before w3.json.gz w4.json.gz \
        --after after_rsfix.json.gz --from-date 2016-01-01
"""
from __future__ import annotations

import argparse
import contextlib
import io
import statistics
import sys

if sys.platform == "win32":
    with contextlib.suppress(AttributeError, io.UnsupportedOperation):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

from stock_scout.backtest.calibration import baseline_mean_for_date
from stock_scout.backtest.signal_cache import read_cache

HORIZONS = ("1m", "3m", "6m")


def load(paths: list[str], from_date: str):
    recs: list[dict] = []
    base: dict[str, dict[str, list[float]]] = {}
    for p in paths:
        c = read_cache(p, keep_raw_features=set())
        recs.extend(r for r in c["stage_records"] if str(r.get("date")) >= from_date)
        base.update({d: v for d, v in c["baseline_by_date"].items() if d >= from_date})
        del c
    return recs, base


def excess(rows: list[dict], base, h: str) -> tuple[float | None, int]:
    vals = []
    for r in rows:
        ret = (r.get("fwd") or {}).get(h)
        if ret is None:
            continue
        b = baseline_mean_for_date(base, str(r.get("date")), h)
        if b is not None:
            vals.append(float(ret) - b)
    return (statistics.mean(vals) * 100.0, len(vals)) if vals else (None, 0)


def cell(m: float | None, width: int = 8) -> str:
    return f"{m:>+{width}.2f}" if m is not None else f"{'-':>{width}}"


def row(label: str, before: list[dict], after: list[dict], base, blocks) -> None:
    parts = [f"{label:<28}{len(before):>8,}{len(after):>8,}"]
    for h in HORIZONS:
        b, _ = excess(before, base, h)
        a, _ = excess(after, base, h)
        delta = a - b if (a is not None and b is not None) else None
        parts.append(f"{cell(b, 7)}{cell(a, 7)}{cell(delta, 8)}")
    for lo, hi in blocks:
        sub_b = [r for r in before if lo <= str(r.get("date")) <= hi]
        sub_a = [r for r in after if lo <= str(r.get("date")) <= hi]
        b, _ = excess(sub_b, base, "3m")
        a, _ = excess(sub_a, base, "3m")
        parts.append(cell(a - b if (a is not None and b is not None) else None, 9))
    print("".join(parts))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before", nargs="+", required=True)
    ap.add_argument("--after", nargs="+", required=True)
    ap.add_argument("--from-date", default="2016-01-01")
    args = ap.parse_args()

    old, base = load(args.before, args.from_date)
    new, base_new = load(args.after, args.from_date)

    # The baseline is the mean forward return of every liquid name on a date, so
    # it is a property of the universe scanned and not of the labels under test.
    # Letting the second cache's baseline win made the *before* column move
    # between runs - stage 2 read +1.17 against one universe and +1.91 against a
    # larger one, from identical files. The before cache defines the yardstick;
    # the after cache is only ever measured against it.
    drift = []
    for d, per_h in base_new.items():
        if d not in base:
            continue
        n_old = len(base[d].get("3m", []))
        n_new = len(per_h.get("3m", []))
        if n_old and abs(n_new - n_old) / n_old > 0.10:
            drift.append((d, n_old, n_new))
    if drift:
        d, a, b = drift[0]
        print(f"!! the two caches scanned different universes - {len(drift)} of "
              f"{len(base_new)} dates differ by more than 10% (e.g. {d}: "
              f"{a:,} names before, {b:,} after).")
        print("   Holding the before cache's baseline so the columns stay "
              "comparable; absolute levels are on that universe.")

    def key(r):
        return f"{r.get('ticker')}|{r.get('date')}"

    old_by, new_by = {key(r): r for r in old}, {key(r): r for r in new}
    shared = set(old_by) & set(new_by)
    if not shared:
        raise SystemExit("!! the two caches share no (ticker, date) pairs")
    raw_old, raw_new = len(old), len(new)
    old = [old_by[k] for k in shared]
    new = [new_by[k] for k in shared]

    dates = sorted({str(r.get("date")) for r in old})
    cut = dates[int(len(dates) * 0.7)]
    blocks = [(dates[0], cut), (cut, dates[-1])]
    print(f"{len(dates)} shared dates {dates[0]} -> {dates[-1]}, split at {cut}")
    print(f"loaded {raw_old:,} before / {raw_new:,} after; "
          f"comparing the {len(shared):,} (ticker, date) pairs in both")
    moved = sum(1 for k in shared if old_by[k].get("stage") != new_by[k].get("stage"))
    print(f"{moved:,} pairs changed stage ({100.0 * moved / len(shared):.2f}%)")

    head = (f"\n{'bucket':<28}{'n before':>8}{'n after':>8}"
            + "".join(f"{h + ' bef':>7}{h + ' aft':>7}{'delta':>8}" for h in HORIZONS)
            + f"{'3m d early':>9}{'3m d late':>9}")
    print(head)
    for stage in (1, 2, 3, 4):
        row(f"stage {stage}",
            [r for r in old if r.get("stage") == stage],
            [r for r in new if r.get("stage") == stage], base, blocks)

    print()
    subs = sorted({str(r.get("substage")) for r in old} | {str(r.get("substage")) for r in new})
    for sub in subs:
        b = [r for r in old if str(r.get("substage")) == sub]
        a = [r for r in new if str(r.get("substage")) == sub]
        if max(len(b), len(a)) >= 100:
            row(sub, b, a, base, blocks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
