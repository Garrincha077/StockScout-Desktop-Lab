"""Does a breakout that meets Weinstein's conditions beat one that does not?

The conformance audit found that 89.4% of `2A_fresh_breakout` classifications
cleared no tested resistance, and that only 17.1% met the 2x volume floor the
book names. Stage 2's fresh breakout is also the one stage 2 substage that is
negative out-of-sample, at -0.37.

Those two facts predict something specific and falsifiable: the fresh breakouts
that *do* clear a tested base on real volume should outperform the ones that do
not. If they do, the classifier is admitting breakouts the method would reject
and the fix is a gate, not a rewrite. If they do not, the book's conditions are
not carrying weight on this universe and no amount of tightening will help.

Splits the cached stage records four ways and scores each against the mean
forward return of every liquid name on the same date, exactly as the rest of the
study does.

    python scripts/breakout_quality.py reports_benchmark/deep_monthly/w*.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import statistics
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.signal_cache import read_cache

HORIZON = "3m"
VOLUME_FLOOR = 2.0      # the book's named minimum on the breakout week
MIN_TOUCHES = 2         # a level price never returned to is not resistance


def _pctf(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "--"


def _stats(rows: list[dict], baseline: dict[str, float]) -> tuple:
    ex = []
    for r in rows:
        fwd = (r.get("fwd") or {}).get(HORIZON)
        base = baseline.get(str(r.get("date")))
        if fwd is not None and base is not None:
            ex.append((fwd - base) * 100.0)
    if not ex:
        return 0, 0.0, 0.0, 0.0
    ex.sort()
    return (len(ex), statistics.mean(ex), ex[len(ex) // 2],
            100.0 * sum(1 for v in ex if v > 0) / len(ex))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+")
    ap.add_argument("--from-date", default=None)
    ap.add_argument(
        "--to-date",
        default=None,
        help="latest date to include. With --from-date this carves out a tuning "
             "block and a held-out one, which is the only way to tell a real "
             "interaction from a cell that looked good because it was searched for.",
    )
    ap.add_argument("--substage", default="2A_fresh_breakout")
    ap.add_argument(
        "--overhead",
        nargs="+",
        default=None,
        help="overhead files from scripts/enrich_overhead.py. Adds the book's "
             "'no nearby resistance' condition to the comparison.",
    )
    args = ap.parse_args()

    rows: list[dict] = []
    baseline: dict[str, float] = {}
    # Mansfield RS lives on the candidate records, the stage label on the stage
    # records; they are separate lists in the same cache, keyed alike. Only
    # signals that passed the prefilter and triggered a setup have a candidate
    # row, so the join covers a subset and the coverage is reported rather than
    # assumed.
    rs_by_key: dict[str, dict] = {}
    for p in args.cache:
        c = read_cache(p, keep_raw_features=set())
        for r in c["stage_records"]:
            d = str(r.get("date"))
            if args.from_date and d < args.from_date:
                continue
            if args.to_date and d > args.to_date:
                continue
            if str(r.get("substage")) == args.substage:
                rows.append(r)
        for r in c["records"]:
            d = str(r.get("date"))
            if args.from_date and d < args.from_date:
                continue
            if args.to_date and d > args.to_date:
                continue
            rs_by_key[f"{r.get('ticker')}|{r.get('date')}"] = {
                "rs_rating": r.get("rs_rating"),
                "rs_score_3m": r.get("rs_score_3m"),
            }
        for d, per_h in c["baseline_by_date"].items():
            if args.from_date and d < args.from_date:
                continue
            if args.to_date and d > args.to_date:
                continue
            vals = [v for v in per_h.get(HORIZON, []) if v is not None]
            if vals:
                baseline[d] = statistics.mean(vals)
        del c

    if not rows:
        raise SystemExit(f"!! no {args.substage} records in range")

    def touched(r) -> bool:
        return int(r.get("resistance_touches") or 0) >= MIN_TOUCHES

    def loud(r) -> bool:
        v = r.get("breakout_volume_ratio")
        return isinstance(v, (int, float)) and v >= VOLUME_FLOOR

    groups = {
        "all of them": rows,
        f"cleared a tested base (>={MIN_TOUCHES} touches)": [r for r in rows if touched(r)],
        "  ... and no tested base": [r for r in rows if not touched(r)],
        f"volume >= {VOLUME_FLOOR:g}x on the break": [r for r in rows if loud(r)],
        "  ... and volume below it": [r for r in rows if not loud(r)],
        "BOTH: tested base and volume": [r for r in rows if touched(r) and loud(r)],
        "NEITHER": [r for r in rows if not touched(r) and not loud(r)],
    }

    span = (min(str(r["date"]) for r in rows), max(str(r["date"]) for r in rows))
    print(f"== {args.substage}: {len(rows):,} classifications, {span[0]} .. {span[1]}")
    print(f"== scored as {HORIZON} excess vs the mean of all liquid names on the same date\n")
    print(f"{'group':<44}{'n':>9}{'excess':>9}{'median':>9}{'beat%':>8}")
    for name, rs in groups.items():
        n, mean, med, win = _stats(rs, baseline)
        if n:
            print(f"{name:<44}{n:>9,}{mean:>+9.2f}{med:>+9.2f}{win:>8.1f}")
        else:
            print(f"{name:<44}{'-':>9}")

    both = _stats(groups["BOTH: tested base and volume"], baseline)
    neither = _stats(groups["NEITHER"], baseline)
    if both[0] and neither[0]:
        print(f"\n-- meeting both conditions is worth {both[1] - neither[1]:+.2f} points "
              f"against meeting neither ({both[0]:,} vs {neither[0]:,} signals)")

    # ---- the book's other named condition: RS turning positive on the break --
    joined = [r for r in rows if f"{r.get('ticker')}|{r.get('date')}" in rs_by_key]
    print(f"\n== relative strength on the breakout "
          f"({len(joined):,} of {len(rows):,} have a candidate row, "
          f"{_pctf(len(joined), len(rows))}) ==")
    if not joined:
        print("   no overlap - nothing to say")
        return 0

    def rs3(r):
        v = rs_by_key[f"{r.get('ticker')}|{r.get('date')}"]["rs_score_3m"]
        return v if isinstance(v, (int, float)) else None

    def rating(r):
        v = rs_by_key[f"{r.get('ticker')}|{r.get('date')}"]["rs_rating"]
        return v if isinstance(v, (int, float)) else None

    rs_groups = {
        "joined, all": joined,
        "Mansfield RS 3m > 0": [r for r in joined if (rs3(r) or -1) > 0],
        "  ... and RS 3m <= 0": [r for r in joined if rs3(r) is not None and rs3(r) <= 0],
        "RS rating >= 70": [r for r in joined if (rating(r) or -1) >= 70],
        "RS rating 40-69": [r for r in joined if rating(r) is not None and 40 <= rating(r) < 70],
        "RS rating < 40": [r for r in joined if rating(r) is not None and rating(r) < 40],
        "volume >= 2x AND RS 3m > 0": [r for r in joined if loud(r) and (rs3(r) or -1) > 0],
        "neither volume nor RS": [r for r in joined if not loud(r) and (rs3(r) or -1) <= 0],
    }
    print(f"{'group':<44}{'n':>9}{'excess':>9}{'median':>9}{'beat%':>8}")
    for name, rs in rs_groups.items():
        n, mean, med, win = _stats(rs, baseline)
        print(f"{name:<44}{n:>9,}{mean:>+9.2f}{med:>+9.2f}{win:>8.1f}" if n
              else f"{name:<44}{'-':>9}")

    pos = _stats(rs_groups["Mansfield RS 3m > 0"], baseline)
    neg = _stats(rs_groups["  ... and RS 3m <= 0"], baseline)
    if pos[0] and neg[0]:
        print(f"\n-- positive RS on the break is worth {pos[1] - neg[1]:+.2f} points "
              f"({pos[0]:,} vs {neg[0]:,} signals)")

    # ---- overhead supply: the last of the book's named conditions -----------
    if not args.overhead:
        return 0
    over: dict[str, dict] = {}
    for p in args.overhead:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            over.update(json.load(fh).get("overhead", {}))

    have = [r for r in rows if f"{r.get('ticker')}|{r.get('date')}" in over]
    print(f"\n== overhead supply ({len(have):,} of {len(rows):,} covered, "
          f"{_pctf(len(have), len(rows))}) ==")
    if not have:
        print("   no overlap - wrong overhead files for this cache?")
        return 0

    def od(r):
        return over[f"{r.get('ticker')}|{r.get('date')}"]

    def gap(r):
        v = od(r).get("overhead_pct")
        return v if isinstance(v, (int, float)) else None

    def mass(r):
        v = od(r).get("overhead_mass_pct")
        return v if isinstance(v, (int, float)) else None

    over_groups = {
        "clear blue sky (nothing above)": [r for r in have if gap(r) is None],
        "nearest high > 25% above": [r for r in have if (gap(r) or 0) > 25],
        "nearest high 10-25% above": [r for r in have if gap(r) is not None and 10 < gap(r) <= 25],
        "nearest high <= 10% above  (nearby)": [r for r in have if gap(r) is not None and gap(r) <= 10],
        "< 5% of 5y trade sits above": [r for r in have if (mass(r) if mass(r) is not None else 99) < 5],
        "5-25% above": [r for r in have if mass(r) is not None and 5 <= mass(r) < 25],
        ">= 25% of 5y trade above": [r for r in have if (mass(r) or 0) >= 25],
        "volume >= 2x AND clear blue sky": [r for r in have if loud(r) and gap(r) is None],
    }
    print(f"{'group':<44}{'n':>9}{'excess':>9}{'median':>9}{'beat%':>8}")
    for name, rs in over_groups.items():
        n, mean, med, win = _stats(rs, baseline)
        print(f"{name:<44}{n:>9,}{mean:>+9.2f}{med:>+9.2f}{win:>8.1f}" if n
              else f"{name:<44}{'-':>9}")

    clear = _stats(over_groups["clear blue sky (nothing above)"], baseline)
    near = _stats(over_groups["nearest high <= 10% above  (nearby)"], baseline)
    if clear[0] and near[0]:
        print(f"\n-- clear sky over nearby resistance: {clear[1] - near[1]:+.2f} points "
              f"({clear[0]:,} vs {near[0]:,} signals)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
