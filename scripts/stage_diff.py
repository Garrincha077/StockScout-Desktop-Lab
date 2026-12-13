"""What did a classifier change actually do, name by name?

Distribution shifts are easy to talk yourself into. This compares two sets of
stage records on the **(ticker, date) pairs both produced** - never on totals,
because a `--stages-only` pass covers every name that cleared the prefilter
while a full pass only classifies those that fired a setup.

Prints the transition matrix, then the forward return of each cell, which is
the part that decides whether a relabelling was an improvement: names moved from
stage 3 to stage 2 should look like stage 2 does, not like the stage 3 they came
from.

    python scripts/stage_diff.py OLD.json.gz [OLD2.json.gz ...] --after NEW.json.gz
"""
from __future__ import annotations

import argparse
import io
import statistics
import sys
from collections import Counter, defaultdict

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.signal_cache import read_cache

HORIZON = "3m"


def _load(paths, from_date=None):
    rows, baseline = {}, {}
    for p in paths:
        c = read_cache(p, keep_raw_features=set())
        for r in c["stage_records"]:
            d = str(r.get("date"))
            if from_date and d < from_date:
                continue
            rows[f"{r.get('ticker')}|{d}"] = r
        for d, per_h in c["baseline_by_date"].items():
            if from_date and d < from_date:
                continue
            vals = [v for v in per_h.get(HORIZON, []) if v is not None]
            if vals:
                baseline[d] = statistics.mean(vals)
        del c
    return rows, baseline


def _excess(rows, baseline):
    ex = []
    for r in rows:
        fwd = (r.get("fwd") or {}).get(HORIZON)
        base = baseline.get(str(r.get("date")))
        if fwd is not None and base is not None:
            ex.append((fwd - base) * 100.0)
    if not ex:
        return 0, 0.0, 0.0
    ex.sort()
    return len(ex), statistics.mean(ex), ex[len(ex) // 2]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before", nargs="+")
    ap.add_argument("--after", required=True, nargs="+")
    ap.add_argument("--from-date", default=None)
    args = ap.parse_args()

    old, base_old = _load(args.before, args.from_date)
    new, baseline = _load(args.after, args.from_date)
    baseline = {**base_old, **baseline}
    shared = sorted(set(old) & set(new))

    print(f"before : {len(old):,} stage records")
    print(f"after  : {len(new):,}")
    print(f"shared : {len(shared):,}  <- everything below is this set only\n")
    if not shared:
        raise SystemExit("!! no overlap")

    moved = [k for k in shared if old[k].get("stage") != new[k].get("stage")]
    print(f"stage changed for {len(moved):,} of {len(shared):,} "
          f"({100.0 * len(moved) / len(shared):.1f}%)\n")

    print("== distribution, shared pairs only ==")
    print(f"{'stage':<8}{'before':>10}{'after':>10}{'delta':>10}")
    cb = Counter(str(old[k].get("stage")) for k in shared)
    ca = Counter(str(new[k].get("stage")) for k in shared)
    for stage in sorted(set(cb) | set(ca)):
        b, a = cb[stage], ca[stage]
        print(f"{stage:<8}{100.0 * b / len(shared):>9.1f}%{100.0 * a / len(shared):>9.1f}%"
              f"{(a - b) / len(shared) * 100.0:>+10.1f}")

    print("\n== where they went (rows = before, columns = after) ==")
    matrix = defaultdict(Counter)
    for k in shared:
        matrix[str(old[k].get("stage"))][str(new[k].get("stage"))] += 1
    stages = sorted({s for s in cb} | {s for s in ca})
    print(f"{'':<8}" + "".join(f"{s:>10}" for s in stages))
    for a in stages:
        print(f"{a:<8}" + "".join(f"{matrix[a][b]:>10,}" for b in stages))

    print(f"\n== did the moved names earn like where they went? ({HORIZON} excess) ==")
    print(f"{'move':<22}{'n':>9}{'excess':>9}{'median':>9}")
    by_move = defaultdict(list)
    for k in shared:
        a, b = str(old[k].get("stage")), str(new[k].get("stage"))
        by_move[f"{a} -> {b}"].append(new[k])
    for move, rows in sorted(by_move.items()):
        n, mean, med = _excess(rows, baseline)
        if n >= 50:
            tag = "  (unchanged)" if move.split(" -> ")[0] == move.split(" -> ")[1] else ""
            print(f"{move + tag:<22}{n:>9,}{mean:>+9.2f}{med:>+9.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
