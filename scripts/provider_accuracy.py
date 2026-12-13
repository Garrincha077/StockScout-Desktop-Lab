"""Measure which price provider is the OUTLIER vs cross-provider consensus.

For each ticker, fetch recent daily bars from every provider, align on the most
recent COMMON trading date, and compare closes. Per provider we report mean
absolute % deviation from the cross-provider median (lower = more in agreement
with the official consolidated close). Read-only.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta

from stock_scout.config.loader import load_config
from stock_scout.data.factory import build_provider

PROVIDERS = ["alpaca", "tiingo", "stooq", "twelvedata", "yfinance"]
SAMPLE = [
    # liquid large caps
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "JPM",
    # mid / sector
    "WMT", "XOM", "SLB", "CAT", "KO",
    # lower-price / less-liquid (where IEX-only diverges most)
    "AMPX", "ASTS", "AR", "AAL", "F", "PLUG", "SOFI", "RIG", "NIO",
]


def last_close_by_provider(provs: dict, ticker: str) -> dict[str, tuple[str, float]]:
    end = date.today()
    start = end - timedelta(days=15)
    out: dict[str, tuple[str, float]] = {}
    for name, p in provs.items():
        try:
            df = p.get_daily_ohlcv(ticker, start, end)
            if df is None or df.empty:
                continue
            d = df.index[-1]
            out[name] = (str(d.date()) if hasattr(d, "date") else str(d), float(df["close"].iloc[-1]))
        except Exception:
            continue
    return out


def main() -> None:
    s = load_config()
    provs = {}
    for n in PROVIDERS:
        try:
            provs[n] = build_provider(n, s)
        except Exception as e:
            print(f"skip {n}: {e}")
    dev_acc: dict[str, list[float]] = {n: [] for n in provs}
    outlier_count: dict[str, int] = {n: 0 for n in provs}
    print(f"{'ticker':7} " + " ".join(f"{n:>10}" for n in provs) + "   median  maxdev%")
    for tk in SAMPLE:
        closes = last_close_by_provider(provs, tk)
        # align: only providers whose latest date == the most common latest date
        if len(closes) < 2:
            continue
        dates = [v[0] for v in closes.values()]
        common = statistics.mode(dates)
        aligned = {n: v[1] for n, v in closes.items() if v[0] == common}
        if len(aligned) < 2:
            continue
        med = statistics.median(aligned.values())
        row = f"{tk:7} "
        worst = (None, 0.0)
        for n in provs:
            if n in aligned:
                dev = abs(aligned[n] - med) / med * 100.0
                dev_acc[n].append(dev)
                row += f"{aligned[n]:>10.2f}"
                if dev > worst[1]:
                    worst = (n, dev)
            else:
                row += f"{'-':>10}"
        if worst[0] and worst[1] > 0.5:
            outlier_count[worst[0]] += 1
        row += f"   {med:7.2f}  {worst[1]:5.2f}({worst[0] or '-'})"
        print(row)
    print("\n=== mean abs deviation from consensus median (lower = better) ===")
    for n in provs:
        vals = dev_acc[n]
        if vals:
            print(f"  {n:11} n={len(vals):2}  mean_dev={statistics.mean(vals):.3f}%  max={max(vals):.2f}%  times_worst_outlier={outlier_count[n]}")


if __name__ == "__main__":
    main()
