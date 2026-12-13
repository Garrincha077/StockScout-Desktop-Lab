"""Benchmark data providers head-to-head on a fixed sample of tickers.

Measures: ms/ticker (median + p95), success rate, fetched bars per ticker,
NaN count. Writes a CSV table to `reports/provider_benchmark_<date>.csv`.

Usage:
    python scripts/benchmark_providers.py --tickers AAPL,MSFT,NVDA \\
        --providers yfinance,alpaca,tiingo --start 2024-01-01

By default uses the smoke universe (100 hand-picked tickers).
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.data.factory import build_provider

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--tickers",
        type=str,
        default=None,
        help="Comma-separated tickers. Default: load config/smoke_universe.json",
    )
    p.add_argument(
        "--providers",
        type=str,
        default="yfinance,alpaca,tiingo",
        help="Comma-separated provider names to benchmark",
    )
    p.add_argument(
        "--start",
        type=str,
        default=(date.today() - timedelta(days=365 * 2)).isoformat(),
        help="History start (ISO date). Default: 2 years ago.",
    )
    p.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output CSV path. Default: reports/provider_benchmark_<date>.csv",
    )
    return p.parse_args()


def _load_tickers(arg: str | None) -> list[str]:
    if arg:
        return [t.strip().upper() for t in arg.split(",") if t.strip()]
    smoke = PROJECT_ROOT / "config" / "smoke_universe.json"
    if not smoke.exists():
        raise SystemExit("No --tickers given and config/smoke_universe.json missing")
    data = json.loads(smoke.read_text(encoding="utf-8"))
    return [t.upper() for t in data["tickers"]]


def _bench_one(provider, ticker: str, start: date, end: date) -> dict:
    t0 = time.perf_counter()
    try:
        df = provider.get_daily_ohlcv(ticker, start, end)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if df is None or (isinstance(df, pd.DataFrame) and df.empty):
            return {"ok": False, "ms": elapsed_ms, "rows": 0, "nan": 0, "error": "empty"}
        nan_count = int(df.isna().sum().sum())
        return {
            "ok": True,
            "ms": elapsed_ms,
            "rows": len(df),
            "nan": nan_count,
            "error": "",
        }
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "ms": (time.perf_counter() - t0) * 1000,
            "rows": 0,
            "nan": 0,
            "error": str(e)[:120],
        }


def main() -> int:
    args = _parse_args()
    tickers = _load_tickers(args.tickers)
    provider_names = [p.strip() for p in args.providers.split(",")]
    start = date.fromisoformat(args.start)
    end = date.today()

    settings = load_config()
    rows: list[dict] = []

    for pname in provider_names:
        print(f"--- {pname} ({len(tickers)} tickers) ---")
        try:
            provider = build_provider(pname, settings)
        except Exception as e:  # noqa: BLE001
            print(f"  failed to build provider: {e}")
            continue

        per_ticker: list[dict] = []
        for tk in tickers:
            r = _bench_one(provider, tk, start, end)
            per_ticker.append(r)
            mark = "ok" if r["ok"] else f"FAIL({r['error']})"
            print(f"  {tk:6s} {mark:30s} {r['ms']:7.1f}ms rows={r['rows']}")

        ok_ms = [r["ms"] for r in per_ticker if r["ok"]]
        succ = sum(1 for r in per_ticker if r["ok"])
        rows.append(
            {
                "provider": pname,
                "tickers": len(tickers),
                "success": succ,
                "success_pct": round(100.0 * succ / max(1, len(tickers)), 2),
                "median_ms": round(statistics.median(ok_ms), 1) if ok_ms else None,
                "p95_ms": round(
                    sorted(ok_ms)[int(0.95 * len(ok_ms))] if ok_ms else 0, 1
                ),
                "total_seconds": round(sum(r["ms"] for r in per_ticker) / 1000.0, 1),
                "total_rows": sum(r["rows"] for r in per_ticker),
                "total_nan": sum(r["nan"] for r in per_ticker),
            }
        )

    out = args.out or (
        PROJECT_ROOT / "reports" / f"provider_benchmark_{date.today().isoformat()}.csv"
    )
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        if rows:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    print(f"\nWrote {out}")
    # Pretty-print summary table
    if rows:
        print("\nSummary:")
        for r in rows:
            print(
                f"  {r['provider']:10s} ok={r['success']}/{r['tickers']} "
                f"({r['success_pct']:.1f}%) "
                f"median={r['median_ms']}ms p95={r['p95_ms']}ms "
                f"total={r['total_seconds']}s rows={r['total_rows']} "
                f"nan={r['total_nan']}"
            )
    print(f"\nBenchmark complete at {datetime.now().isoformat(timespec='seconds')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
