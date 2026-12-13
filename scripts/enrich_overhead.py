"""Measure the overhead supply sitting above each cached signal.

Weinstein names it alongside volume when he lists what a good breakout looks
like: a long base completed, impressive volume, **no nearby resistance
overhead**, and RS turning positive (p. 128, the American Barrick and Korea Fund
examples). The classifier checks none of it — `broke_resistance` only asks
whether price cleared the highest close of the past 35 weeks, which says nothing
about the wall of old buyers waiting further up.

The idea is simple and the reason it matters is mechanical: everyone who bought
at a higher price during the last decline is waiting to sell at break-even. A
breakout into thin air runs; one into a shelf of trapped supply stalls.

So for each (ticker, date) already in a signal cache this records:

  * `overhead_pct`   — distance to the nearest weekly swing high **above** the
    current price, as a percentage. `None` when there is nothing above, which is
    the strongest case: clear blue sky.
  * `overhead_mass_pct` — share of the lookback's weekly closes that sit above
    the current price. A single spike overhead is not the same as two years of
    trading up there, and the nearest-high figure alone cannot tell them apart.

Follows `scripts/enrich_paths.py`: walks the caches that already exist rather
than re-running a scan, because the expensive part of a scan is the detectors
and they are not involved in this.

    python scripts/enrich_overhead.py reports_benchmark/deep_monthly/w*.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd
from backtest import _make_source

from stock_scout.backtest.signal_cache import read_cache
from stock_scout.config.loader import load_config

LOOKBACK_WEEKS = 260        # five years - far enough back to hold real trapped supply
SWING_WINDOW = 3            # a weekly high with `SWING_WINDOW` lower closes each side


def _weekly_closes(daily: pd.DataFrame) -> pd.Series | None:
    if daily is None or daily.empty or "close" not in daily.columns:
        return None
    weekly = daily["close"].resample("W-FRI").last().dropna()
    return weekly if len(weekly) > SWING_WINDOW * 2 + 5 else None


def _overhead(weekly: pd.Series, date: pd.Timestamp) -> dict | None:
    """Nearest swing high above today's close, and how much trade sits above it."""
    hist = weekly.loc[:date]
    if len(hist) < SWING_WINDOW * 2 + 5:
        return None
    hist = hist.iloc[-LOOKBACK_WEEKS:]
    price = float(hist.iloc[-1])
    if price <= 0:
        return None

    values = hist.to_numpy()
    highs = []
    for i in range(SWING_WINDOW, len(values) - SWING_WINDOW):
        window = values[i - SWING_WINDOW: i + SWING_WINDOW + 1]
        if values[i] == window.max() and values[i] > price:
            highs.append(float(values[i]))

    nearest = min(highs) if highs else None
    above = int((values > price).sum())
    return {
        "overhead_pct": round((nearest / price - 1.0) * 100.0, 2) if nearest else None,
        "overhead_mass_pct": round(100.0 * above / len(values), 1),
        "overhead_highs": len(highs),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+")
    ap.add_argument("--source", default="duckdb", choices=("duckdb", "parquet"))
    ap.add_argument("--provider", default="stooq")
    ap.add_argument("--history-years", type=float, default=0.0)
    ap.add_argument("--suffix", default=".overhead.json.gz")
    args = ap.parse_args()

    settings = load_config()
    source = _make_source(args.source, settings.project_root, settings,
                          args.provider, args.history_years)
    if not source.available():
        print(f"!! no data at {source.describe()}")
        return 1
    print(f"== source: {args.source} ({source.basis})")

    for cache_path in args.cache:
        src = Path(cache_path)
        out_path = src.with_name(src.name.split(".json")[0] + args.suffix)
        t0 = time.time()

        cache = read_cache(src, keep_raw_features=set())
        by_ticker: dict[str, set] = defaultdict(set)
        for rec in cache["stage_records"]:
            t, d = rec.get("ticker"), rec.get("date")
            if t and d:
                by_ticker[str(t)].add(str(d))
        del cache

        out: dict[str, dict] = {}
        missing = 0
        for n, (ticker, dates) in enumerate(sorted(by_ticker.items()), start=1):
            try:
                daily = source.daily(ticker)
            except Exception:
                daily = None
            weekly = _weekly_closes(daily) if daily is not None else None
            if weekly is None:
                missing += 1
                continue
            for date in sorted(dates):
                got = _overhead(weekly, pd.Timestamp(date))
                if got:
                    out[f"{ticker}|{date}"] = got
            if n % 500 == 0:
                print(f"   {src.name}: {n}/{len(by_ticker)} tickers, {len(out):,} rows")

        total = sum(len(v) for v in by_ticker.values())
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump({"overhead": out, "lookback_weeks": LOOKBACK_WEEKS,
                       "swing_window": SWING_WINDOW}, fh)
        tmp.replace(out_path)

        mb = out_path.stat().st_size / (1024 * 1024)
        print(f"== {out_path.name}: {len(out):,}/{total:,} rows, {missing} tickers missing, "
              f"{mb:.1f} MB, {time.time() - t0:.0f}s")

    close = getattr(source, "close", None)
    if callable(close):
        close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
