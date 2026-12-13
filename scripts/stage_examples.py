"""Print a named stock's stage history so a human can check it against the chart.

Distribution tables cannot tell you whether a label is *right*. Only a chart can,
and this is the bridge to one: for each rebalance date it prints what the
classifier said before a change and after it, beside the evidence it used - MA
direction and slope, position in the range, distance from the MA, and the quality
score.

Built for the three questions the audit left open:

  * do market leaders sit in stage 2, where the book puts them, rather than in
    the topping bucket they used to be filed under;
  * do names that moved 3 -> 2 look like advances rather than tops;
  * does a genuine top - a 30-week MA rolling over while price churns through
    it - still come out stage 3.

    python scripts/stage_examples.py --before OLD.json.gz --after NEW.json.gz IBKR EQIX
    python scripts/stage_examples.py --before ... --after ... --movers 8
"""
from __future__ import annotations

import argparse
import io
import random
import sys
from collections import defaultdict

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.signal_cache import read_cache


def _load(paths, from_date=None):
    rows = {}
    for p in paths:
        c = read_cache(p, keep_raw_features=set())
        for r in c["stage_records"]:
            d = str(r.get("date"))
            if from_date and d < from_date:
                continue
            rows[f"{r.get('ticker')}|{d}"] = r
        del c
    return rows


def _fmt(v, width=7, dec=2):
    if isinstance(v, (int, float)):
        return f"{v:>{width}.{dec}f}"
    return f"{'-':>{width}}"


def _timeline(ticker: str, old: dict, new: dict, limit: int | None = None) -> None:
    keys = sorted(k for k in new if k.startswith(f"{ticker}|"))
    if not keys:
        print(f"\n### {ticker}: not in the cache")
        return
    if limit:
        keys = keys[-limit:]
    print(f"\n### {ticker}   ({len(keys)} dates shown)")
    print(f"{'date':<12}{'was':>5}{'now':>5}  {'substage (now)':<26}"
          f"{'MA':>8}{'slope':>7}{'ext%':>7}{'rng':>6}{'qual':>6}")
    for k in keys:
        n = new[k]
        o = old.get(k)
        was = str(o.get("stage")) if o else "."
        now = str(n.get("stage"))
        mark = "  <<" if o and o.get("stage") != n.get("stage") else ""
        print(f"{k.split('|')[1]:<12}{was:>5}{now:>5}  {str(n.get('substage'))[:25]:<26}"
              f"{str(n.get('ma_direction'))[:7]:>8}{_fmt(n.get('slope_pct'), 7, 1)}"
              f"{_fmt(n.get('ext_pct'), 7, 1)}{_fmt(n.get('range_pos'), 6, 2)}"
              f"{_fmt(n.get('stage_quality_score'), 6, 0)}{mark}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--before", nargs="+", required=True)
    ap.add_argument("--after", nargs="+", required=True)
    ap.add_argument("--from-date", default=None)
    ap.add_argument("--limit", type=int, default=14, help="most recent N dates per name")
    ap.add_argument("--movers", type=int, default=0,
                    help="also sample N names that changed stage, chosen deterministically")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    old = _load(args.before, args.from_date)
    new = _load(args.after, args.from_date)

    names = list(args.tickers)
    if args.movers:
        by_ticker = defaultdict(int)
        for k in set(old) & set(new):
            if old[k].get("stage") != new[k].get("stage"):
                by_ticker[k.split("|")[0]] += 1
        pool = sorted(t for t, n in by_ticker.items() if n >= 3)
        random.Random(args.seed).shuffle(pool)
        picked = [t for t in pool[: args.movers] if t not in names]
        print(f"== {len(by_ticker):,} names changed stage at least once; "
              f"{len(pool):,} changed on 3+ dates; showing {len(picked)}")
        names += picked

    if not names:
        raise SystemExit("!! give some tickers, or --movers N")

    for t in names:
        _timeline(t.upper(), old, new, args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
