# Pre-registration — MA Cluster RVOL Thrust pilot v1

Written 2026-08-08 before creating this pilot's opportunity cache or opening
any outcomes. This is detector evidence only. It cannot change
`headline_ranking`, `focus_blend`, a production detector threshold, or the
production tactical stop.

## Hypothesis

A tight moving-average bundle crossed with unusual demand may have positive
close-exit mean-R against same-date, relative-strength-matched liquid names.
The broader Tier 1–3 set is expected to have more observations and a lower
mean R than Tier 1 alone. No directional OOS outcome is predicted: this is the
first point-in-time measurement of this exact daily/weekly transcription.

## Frozen setup and tiers

At every point-in-time rebalance date, evaluate both frames independently:

- Daily bundle: EMA10, EMA20, SMA50, SMA150, SMA200; RVOL is current volume
  divided by the preceding 20 bars' average.
- Weekly bundle: EMA10, EMA20, SMA30, SMA40, SMA50; RVOL is current volume
  divided by the preceding 10 completed bars' average.
- A bar must close at least 0.25% above the bundle, cross the stated number of
  bundle averages from the preceding close, close in the stated fraction of
  its bar range, and be no more than 7% above the bundle.

| arm | bundle width | RVOL | crossed MAs | close location |
|---|---:|---:|---:|---:|
| Tier 1 | <= 6% | >= 2.00x | >= 4/5 | >= 0.65 |
| Tier 2 | <= 8% | >= 1.50x | >= 3/5 | >= 0.55 |
| Tier 3 | <= 10% | >= 1.25x | >= 3/5 | >= 0.50 |

The primary arm is the union of Tier 1–3. When both frames pass, retain the
lower numbered tier; ties use the fixed nearest-score ordering already shown
by Telegram. `research_stop_level` is a static 1% below that selected bundle's
low. It exists solely to price this experiment's close-path stop-out; it is
not a proposed application tactical stop.

## Population and execution

This is a fixed **pilot**, not a full-universe claim. The execution population
is the deterministic 100-name sample selected from
`config/liquid_backtest_tickers.txt` using seed 17. The backtest reads only the
isolated store at `reports_benchmark/setup_lab_pilot/store/market.duckdb` via
`reports_benchmark/setup_lab_pilot/pilot_config.yaml`.

```text
scripts/backtest.py --source duckdb --cadence quarterly \
  --ticker-file config/liquid_backtest_tickers.txt --random-sample 100 \
  --sample-seed 17 --start 2016-01-01 --end 2025-12-31 \
  --config reports_benchmark/setup_lab_pilot/pilot_config.yaml
```

The command writes only an opportunity cache and companion forward close paths
under `reports_benchmark/ma_cluster_rvol_thrust_pilot/`; no network provider,
scan, notification, report history or live market store is used.

## Split, outcome and controls

- In-sample: dates through 2022-06-30. OOS: dates from 2023-01-01.
- Purge: 200 calendar days before OOS. It exceeds the 126-trading-day maximum
  forward horizon.
- Entry is the as-of close. At each 3-month (63 bar) and 6-month (126 bar)
  horizon, a close at or below the static research stop exits at that breaching
  close; otherwise exit is the horizon close. `R = return / initial risk`.
  The risk is clamped to the project's 1%–25% bounds.
- Each selected `(ticker, date)` receives one non-selected, eligible control
  from the same date with closest RS rating within 5 points, without
  replacement. Missing controls are reported. Every join is on `(ticker,date)`.
- Report mean R, mean-R excess versus the RS-matched control, coverage,
  stop-out rate, yearly cells and named examples. No outcome is promoted on
  the basis of this 100-name pilot.

## Decision rule

The only decision this run may make is whether a larger, separately
pre-registered full-universe test is warranted. Positive or negative results
do not alter the app, rank candidates, or adopt `research_stop_level`.
