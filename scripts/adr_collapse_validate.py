"""Is a collapsed daily range evidence of a pending deal, or just a quiet stock?

The claim under test comes from the user: a name locked in a takeover stops
moving, so the ratio of its recent average daily range to its own earlier range
should fall through the floor. Measured on the run of 2026-07-28 it looked
excellent -- 0 of 500 healthy candidates below 0.50 against 16 of 47 flagged
M&A names -- but that is **one date**, and a single quiet week in one market
regime is not a false-positive rate.

This script measures the same ratio point-in-time across 120 month-end dates,
2016-2025, over every ticker that was liquid *on that date* by the same bar the
universe filter uses (price >= $5, 50-day average volume >= 300k, 50-day average
dollar volume >= $5M, at least 250 bars of history).

**The decisive column is not the count, it is the dispersion of what happens
next.** A real takeover target converges on the deal price: its forward return
is small and, far more tellingly, its *standard deviation* is small, because the
outcome is contractual rather than a market opinion. A stock that is merely
having a quiet quarter carries the full dispersion of an ordinary name. So if
the flagged group's forward standard deviation is not markedly below the
universe's, the rule is finding quiet stocks and would exclude live candidates.

Read-only against the store. Nothing here writes, and it does not touch `src/`,
so it is safe to run while a backtest holds a copy of the database.

    python scripts/adr_collapse_validate.py --out reports_benchmark/adr_collapse.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
import pandas as pd

# Windows for the ratio. `recent` is the same 20 bars `_has_price_pin` already
# reads. `prior` deliberately stops 60 bars back rather than running up to the
# present: a name pinned for months has a pinned recent past too, which is
# exactly how it defeats `_has_range_collapse` (atr20 now vs atr20 60 bars ago).
RECENT_BARS = 20
PRIOR_START = 150
PRIOR_END = 60

THRESHOLDS = (0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70)

# `_has_price_pin`'s own bar, reused so the ratio is judged alongside it.
PIN_MIN_IN_BAND = 0.80
PIN_MAX_ADR60 = 2.0

# Same bar as data/universe_filter.py, applied point-in-time instead of once.
MIN_PRICE = 5.0
MIN_AVG_VOL_50 = 300_000
MIN_AVG_DVOL_50 = 5_000_000
MIN_BARS = 250

SQL = f"""
WITH liquid_ever AS (
    SELECT ticker
    FROM ohlcv_daily
    WHERE date >= DATE '2013-06-01' AND close > 0 AND volume > 0
    GROUP BY ticker
    HAVING MAX(close * volume) >= {MIN_AVG_DVOL_50} AND COUNT(*) >= 400
),
-- Drop NASDAQ test issues and ETFs, and nothing else. Filtering on
-- `include_in_scan` would be the obvious move and it is the wrong one here: a
-- completed takeover *delists*, so the flag that keeps today's screen clean
-- removes exactly the population this measurement is trying to find. A ticker
-- absent from `securities` is kept for the same reason.
keep AS (
    SELECT l.ticker
    FROM liquid_ever l
    LEFT JOIN securities s USING (ticker)
    WHERE COALESCE(s.test_issue, FALSE) = FALSE
      AND COALESCE(s.etf, FALSE) = FALSE
),
bars AS (
    SELECT o.ticker, o.date, o.close, o.volume,
           (o.high - o.low) / NULLIF(o.close, 0) * 100.0 AS rng_pct,
           ROW_NUMBER() OVER (PARTITION BY o.ticker ORDER BY o.date) AS rn
    FROM ohlcv_daily o
    JOIN keep k USING (ticker)
    WHERE o.date >= DATE '2013-06-01' AND o.close > 0
),
w AS (
    SELECT ticker, date, close, volume, rng_pct, rn,
           AVG(rng_pct) OVER (
               PARTITION BY ticker ORDER BY date
               ROWS BETWEEN {RECENT_BARS - 1} PRECEDING AND CURRENT ROW
           ) AS adr_recent,
           AVG(rng_pct) OVER (
               PARTITION BY ticker ORDER BY date
               ROWS BETWEEN {PRIOR_START - 1} PRECEDING AND {PRIOR_END} PRECEDING
           ) AS adr_prior,
           AVG(volume) OVER (
               PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW
           ) AS avg_vol_50,
           AVG(close * volume) OVER (
               PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW
           ) AS avg_dvol_50,
           MIN(volume) OVER (
               PARTITION BY ticker ORDER BY date
               ROWS BETWEEN {RECENT_BARS - 1} PRECEDING AND CURRENT ROW
           ) AS min_vol_recent,
           COUNT(*) OVER (
               PARTITION BY ticker ORDER BY date ROWS UNBOUNDED PRECEDING
           ) AS bars_so_far,
           LEAD(close, 63) OVER (PARTITION BY ticker ORDER BY date) AS close_3m,
           LEAD(close, 126) OVER (PARTITION BY ticker ORDER BY date) AS close_6m
    FROM bars
),
reb AS (
    SELECT MAX(date) AS date
    FROM ohlcv_daily
    WHERE date BETWEEN DATE '2016-01-01' AND DATE '2025-12-31'
    GROUP BY date_trunc('month', date)
),
sel AS (
    SELECT w.ticker, w.date, w.close, w.rn, w.adr_recent, w.adr_prior,
           w.close_3m, w.close_6m
    FROM w
    JOIN reb r ON r.date = w.date
    WHERE w.bars_so_far >= {MIN_BARS}
      AND w.close >= {MIN_PRICE}
      AND w.avg_vol_50 >= {MIN_AVG_VOL_50}
      AND w.avg_dvol_50 >= {MIN_AVG_DVOL_50}
      AND w.adr_prior > 0
      AND w.adr_recent IS NOT NULL
      -- The guard the measurement itself argued for: INHD reported ADR 0.00
      -- against 17.18 prior, which is a halt or a bad bar, not a locked deal.
      AND w.adr_recent > 0
      AND w.min_vol_recent > 0
),
-- The pin conditions `_has_price_pin` already applies, recomputed here so the
-- ratio can be judged *in conjunction with* the live rule rather than instead
-- of it. The SPY correlation condition is omitted, which makes the pin wider
-- than production: any name this counts as pinned, production counts as pinned
-- or rejects on correlation, so the false-positive numbers below are an upper
-- bound on the conjunction's rate, never an understatement.
pin_level AS (
    SELECT s.ticker, s.date,
           median(b.close) AS lvl,
           AVG(b.rng_pct) AS adr60,
           COUNT(*) AS nb
    FROM sel s
    JOIN bars b ON b.ticker = s.ticker AND b.rn BETWEEN s.rn - 59 AND s.rn
    GROUP BY s.ticker, s.date
),
pin AS (
    SELECT p.ticker, p.date, p.adr60, p.nb,
           AVG(CASE WHEN ABS(b.close - p.lvl) / NULLIF(p.lvl, 0) * 100.0 <= 3.0
                    THEN 1.0 ELSE 0.0 END) AS in_band
    FROM pin_level p
    JOIN bars b ON b.ticker = p.ticker
    JOIN sel s ON s.ticker = p.ticker AND s.date = p.date
               AND b.rn BETWEEN s.rn - 59 AND s.rn
    WHERE p.lvl > 0
    GROUP BY p.ticker, p.date, p.adr60, p.nb
)
SELECT sel.ticker, sel.date, sel.close, sel.adr_recent, sel.adr_prior,
       sel.close_3m, sel.close_6m, pin.adr60, pin.in_band, pin.nb
FROM sel
LEFT JOIN pin ON pin.ticker = sel.ticker AND pin.date = sel.date
"""


def _excess(df: pd.DataFrame, col: str) -> pd.Series:
    """Forward return minus the same-date all-liquid mean, as everywhere else here."""
    fwd = (df[col] / df["close"] - 1.0) * 100.0
    return fwd - fwd.groupby(df["date"]).transform("mean")


def _describe(s: pd.Series) -> dict:
    s = s.dropna()
    if s.empty:
        return {"n": 0}
    return {
        "n": len(s),
        "mean": round(float(s.mean()), 2),
        "median": round(float(s.median()), 2),
        "std": round(float(s.std()), 2),
        "p10": round(float(s.quantile(0.10)), 2),
        "p90": round(float(s.quantile(0.90)), 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="data/market/market.duckdb")
    ap.add_argument("--threads", type=int, default=2,
                    help="kept low on purpose: a backtest may be using the cores")
    ap.add_argument("--out", default="reports_benchmark/adr_collapse.json")
    ap.add_argument("--dump", default="",
                    help="parquet path for the raw rows, so thresholds can be "
                         "re-cut without paying for the query again")
    args = ap.parse_args()

    con = duckdb.connect(args.db, read_only=True)
    con.execute(f"PRAGMA threads={args.threads}")
    print("== querying store (read-only) ...")
    df = con.execute(SQL).fetch_df()
    con.close()

    df["ratio"] = df["adr_recent"] / df["adr_prior"]
    df["exc_3m"] = _excess(df, "close_3m")
    df["exc_6m"] = _excess(df, "close_6m")
    df["fwd_3m"] = (df["close_3m"] / df["close"] - 1.0) * 100.0

    if args.dump:
        Path(args.dump).parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(args.dump, index=False)
        print(f"== dumped raw rows to {args.dump}")

    n_dates = df["date"].nunique()
    print(f"== {len(df):,} ticker-date rows over {n_dates} month-end dates, "
          f"{df['ticker'].nunique():,} distinct tickers")

    q = df["ratio"].quantile([0.001, 0.01, 0.05, 0.10, 0.25, 0.50]).round(3)
    print("\n-- ratio percentiles across the whole liquid universe")
    for k, v in q.items():
        print(f"   {k:>6.1%}  {v}")

    report: dict = {
        "rows": len(df),
        "dates": int(n_dates),
        "tickers": int(df["ticker"].nunique()),
        "ratio_percentiles": {str(k): float(v) for k, v in q.items()},
        "thresholds": {},
        "universe": {
            "exc_3m": _describe(df["exc_3m"]),
            "exc_6m": _describe(df["exc_6m"]),
            "fwd_3m": _describe(df["fwd_3m"]),
        },
    }

    print("\n-- how often would the rule fire, and what happened next")
    print(f"{'thresh':>7} {'flagged':>8} {'% univ':>7} {'exc3m':>7} {'exc6m':>7} "
          f"{'sd fwd3m':>9} {'univ sd':>8}")
    univ_sd = float(df["fwd_3m"].std())
    for t in THRESHOLDS:
        hit = df[df["ratio"] < t]
        share = 100.0 * len(hit) / len(df)
        d3, d6 = _describe(hit["exc_3m"]), _describe(hit["exc_6m"])
        sd = _describe(hit["fwd_3m"]).get("std")
        report["thresholds"][f"{t:.2f}"] = {
            "flagged": len(hit),
            "share_pct": round(share, 3),
            "exc_3m": d3,
            "exc_6m": d6,
            "fwd_3m_std": sd,
            "dates_with_any": int(hit["date"].nunique()),
        }
        print(f"{t:>7.2f} {len(hit):>8,} {share:>6.2f}% "
              f"{d3.get('mean')!s:>7} {d6.get('mean')!s:>7} "
              f"{sd!s:>9} {univ_sd:>8.1f}")

    # The conjunction that is actually on the table: the ratio is proposed as an
    # *addition* to `_has_price_pin`, not a replacement, so the standalone table
    # above answers only "may price alone reach high confidence".
    pinned = (
        (df["in_band"] >= PIN_MIN_IN_BAND)
        & (df["adr60"] < PIN_MAX_ADR60)
        & (df["nb"] >= 60)
    )
    print("\n-- the pin, and the pin with the ratio on top")
    print(f"{'cohort':<28} {'n':>7} {'% univ':>7} {'exc3m':>7} {'exc6m':>7} {'sd fwd3m':>9}")
    cohorts: dict[str, pd.Series] = {"price_pin (as shipped)": pinned}
    for t in (0.50, 0.30, 0.20):
        cohorts[f"pin AND ratio < {t:.2f}"] = pinned & (df["ratio"] < t)
    cohorts["ratio < 0.50, NOT pinned"] = (~pinned) & (df["ratio"] < 0.50)
    report["conjunction"] = {}
    for name, mask in cohorts.items():
        sub = df[mask]
        d3, d6 = _describe(sub["exc_3m"]), _describe(sub["exc_6m"])
        sd = _describe(sub["fwd_3m"]).get("std")
        report["conjunction"][name] = {
            "n": len(sub),
            "share_pct": round(100.0 * len(sub) / len(df), 3),
            "exc_3m": d3, "exc_6m": d6, "fwd_3m_std": sd,
        }
        print(f"{name:<28} {len(sub):>7,} {100.0*len(sub)/len(df):>6.2f}% "
              f"{d3.get('mean')!s:>7} {d6.get('mean')!s:>7} {sd!s:>9}")

    # Per-year firing counts: a rule that fires in bursts is reading a market
    # regime (a volatility crush), not a corporate action.
    print("\n-- rows below 0.50 by year")
    hit = df[df["ratio"] < 0.50].copy()
    if not hit.empty:
        by_year = hit.groupby(pd.to_datetime(hit["date"]).dt.year).size()
        tot_year = df.groupby(pd.to_datetime(df["date"]).dt.year).size()
        report["by_year"] = {}
        for y in sorted(tot_year.index):
            c = int(by_year.get(y, 0))
            report["by_year"][str(y)] = {"flagged": c, "universe": int(tot_year[y])}
            print(f"   {y}  {c:>5,} / {tot_year[y]:>7,}  ({100.0*c/tot_year[y]:.2f}%)")

        print("\n-- the ten most extreme collapses, for eyeballing")
        cols = ["ticker", "date", "ratio", "adr_recent", "adr_prior", "exc_3m"]
        top = hit.nsmallest(10, "ratio")[cols]
        print(top.to_string(index=False,
                            formatters={"ratio": "{:.3f}".format,
                                        "adr_recent": "{:.2f}".format,
                                        "adr_prior": "{:.2f}".format,
                                        "exc_3m": "{:.1f}".format}))
        report["examples"] = json.loads(
            top.assign(date=top["date"].astype(str)).to_json(orient="records")
        )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"\n== wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
