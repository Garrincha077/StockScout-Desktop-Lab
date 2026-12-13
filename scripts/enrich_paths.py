"""Attach each cached signal's forward price path, so exit rules become a replay.

The deep monthly pass cost 5h21m and stored only the endpoints — the close 21,
63 and 126 trading days later. A stop-loss needs what happened *between* those
points, and re-running the whole pass to get it would pay for the detectors
again, which are 91% of that cost and would produce byte-identical signals.

So this walks the caches that already exist and adds only what is missing. No
detectors, no scoring, no prefilter: read each ticker's closes once, slice
forward from every date that ticker produced a signal on. Measured 2026-07-27.

The paths go in their own files rather than into the signal caches:

  * the caches are validated and already replayed; rewriting them to add a
    field risks the one artifact five hours bought.
  * paths are bulky and most analysis does not want them, so `read_cache` stays
    cheap for everything that is not an exit study.

Convention is `scripts/backtest.py:_fwd_returns`, deliberately and exactly:
entry is the close at the bar at-or-before the signal date, `path[i]` is the
close `i+1` trading days later as a ratio to entry. Closes only.

    python scripts/enrich_paths.py reports_benchmark/deep_monthly/w*.json.gz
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

from stock_scout.backtest.exits import HORIZON_BARS
from stock_scout.backtest.signal_cache import read_cache
from stock_scout.config.loader import load_config

MAX_BARS = max(HORIZON_BARS.values())
PRICE_DECIMALS = 5  # 0.001% on a ratio - far finer than any stop level cares about


def _paths_for_ticker(
    daily: pd.DataFrame,
    dates: list[str],
) -> tuple[dict[str, list[float]], dict[str, float]]:
    """Forward close ratios for each signal date, and the entry they divide by."""
    if daily is None or daily.empty or "close" not in daily.columns:
        return {}, {}
    close = daily["close"]
    idx = daily.index
    out: dict[str, list[float]] = {}
    entries: dict[str, float] = {}
    for date in dates:
        pos = idx.get_indexer([pd.Timestamp(date)], method="ffill")[0]
        if pos < 0:
            continue
        entry = float(close.iloc[pos])
        if entry <= 0 or pd.isna(entry):
            continue
        window = close.iloc[pos + 1: pos + 1 + MAX_BARS]
        if window.empty:
            continue
        ratios = [round(float(v) / entry, PRICE_DECIMALS) for v in window.to_numpy()]
        # A NaN close would poison every comparison downstream; stop the path
        # there instead, and let the horizon rule drop what is now too short.
        clean: list[float] = []
        for r in ratios:
            if r != r or r <= 0:
                break
            clean.append(r)
        if clean:
            out[date] = clean
            entries[date] = round(entry, 4)
    return out, entries


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+", help="signal caches to enrich")
    ap.add_argument("--source", default="duckdb", choices=("duckdb", "parquet"))
    ap.add_argument("--provider", default="stooq")
    ap.add_argument("--history-years", type=float, default=0.0)
    ap.add_argument("--suffix", default=".paths.json.gz")
    ap.add_argument(
        "--config",
        help="config pointing at a copied store; omit to read the live one. "
             "The store is opened read-only either way, but the nightly writes "
             "to it, and a reader holding the file while it does is how the "
             "night of 2026-07-30 ended up with an unreplayable WAL.",
    )
    args = ap.parse_args()

    settings = load_config(args.config)
    source = _make_source(args.source, settings.project_root, settings, args.provider, args.history_years)
    if not source.available():
        print(f"!! no data at {source.describe()}")
        return 1
    print(f"== source: {args.source} ({source.basis})")

    for cache_path in args.cache:
        src = Path(cache_path)
        out_path = src.with_name(src.name.split(".json")[0] + args.suffix)
        t0 = time.time()

        # Raw features are dead weight here: only ticker/date are read. New
        # opportunity caches include non-triggered detector evaluations, whose
        # paths are required when a threshold is replayed into a new signal.
        cache = read_cache(src, keep_raw_features=set(), include_opportunities=True)
        by_ticker: dict[str, list[str]] = defaultdict(list)
        for rec in [*cache["records"], *cache["opportunities"]]:
            ticker, date = rec.get("ticker"), rec.get("date")
            if ticker and date:
                by_ticker[str(ticker)].append(str(date))
        del cache

        paths: dict[str, list[float]] = {}
        # The entry close in absolute terms. The paths are ratios to it, so
        # without this an absolute level - the 30-week average, which is the
        # stop the objective is defined against - cannot be placed on the path
        # at all. `weekly_close` in the weinstein block is not a substitute: it
        # is the last *completed* week, so it trails the signal date by up to a
        # week and differs from the entry by a median 0.51% (p90 4.0%).
        entries: dict[str, float] = {}
        missing_tickers = 0
        for n, (ticker, dates) in enumerate(sorted(by_ticker.items()), start=1):
            try:
                daily = source.daily(ticker)
            except Exception:
                daily = None
            if daily is None or daily.empty:
                missing_tickers += 1
                continue
            tkr_paths, tkr_entries = _paths_for_ticker(daily, sorted(set(dates)))
            for date, path in tkr_paths.items():
                paths[f"{ticker}|{date}"] = path
            for date, entry in tkr_entries.items():
                entries[f"{ticker}|{date}"] = entry
            if n % 250 == 0:
                print(f"   {src.name}: {n}/{len(by_ticker)} tickers, {len(paths):,} paths")

        requested_paths = sum(len(set(dates)) for dates in by_ticker.values())
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(
                {
                    "paths": paths,
                    "entries": entries,
                    "max_bars": MAX_BARS,
                    "source": args.source,
                },
                fh,
            )
        tmp.replace(out_path)

        mb = out_path.stat().st_size / (1024 * 1024)
        print(f"== {out_path.name}: {len(paths):,}/{requested_paths:,} opportunities have a path, "
              f"{missing_tickers} tickers missing, {mb:.1f} MB, {time.time() - t0:.0f}s")

    close = getattr(source, "close", None)
    if callable(close):
        close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
