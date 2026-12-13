# Pre-registration - tight-breakout replay pilot

Written 2026-08-01 before opening an opportunity cache or running this
experiment. This is a measurement of a detector threshold only. It cannot
change `headline_ranking`, `focus_blend`, or any production configuration.

## Hypothesis

The existing tight-breakout rule requires `ATR10 / ATR50 < 0.85`. The pilot
will replay a single, pre-committed relaxation to **`< 0.90`**, leaving every
other condition unchanged. The hypothesis is that the extra names may increase
coverage without losing path-based mean-R after controlling for same-date
relative strength. This is not a claim that the threshold improves the app.

## Frozen rule and population

- Setup: `tight_breakout`.
- Only parameter changed in replay: `atr_contraction_ratio = 0.90`.
- Population: every `(ticker, date)` that passed the ordinary liquid prefilter
  in the fixed pilot universe, including non-triggered setup evaluations.
- Extracted features, M&A assessment, pivot and levels are read from the
  opportunity cache. They are never recomputed during replay.
- The original cache classification is the **before** arm; the fixed replay is
  the **after** arm. There is no grid, choice of winning cell or OOS tuning.

## Pilot universe and execution

This is an end-to-end instrument pilot, not a claim about the full US universe.
Before this run, its execution population is fixed as the deterministic sample
selected by:

```text
scripts/backtest.py --source duckdb --cadence quarterly \
  --ticker-file config/liquid_backtest_tickers.txt --random-sample 100 \
  --sample-seed 17 --start 2016-01-01 --end 2025-12-31
```

The backtest points `--config` at an isolated byte-for-byte copy of the DuckDB
market store and writes only under `reports_benchmark/setup_lab_pilot/`. It
uses no notification flag or network provider. The resulting report is labelled
`pilot`, remains `detector` evidence, and cannot become a `validated_screen`
from this sample.

## Split and controls

- In-sample: dates through 2022-06-30.
- OOS: dates from 2023-01-01 onward.
- Purge: 200 calendar days before OOS; rows from 2022-06-15 through
  2022-12-31 are not used. This is longer than the maximum 126-trading-day
  forward path, so an IS position cannot overlap an OOS outcome path.
- Joins are on `(ticker, date)` only.
- For each selected name, control is one non-selected, eligible opportunity on
  the same date with the closest RS rating within 5 points, without replacement.
  A missing match is reported, never substituted by a different date or a
  wider tolerance.

## Outcome and reporting

For 3m (63 bars) and 6m (126 bars), entry and exit come from the forward path
sidecar keyed as `ticker|date`. The stop is the tight-breakout structural
invalidation level, clamped to the project-wide 1%-25% risk bounds. If a close
breaches the stop, R is realized at that breaching close; otherwise it is the
horizon close divided by initial risk. The report records mean R, mean-R excess
against the RS-matched control, coverage, stop-out rate, yearly cells and named
examples for both before and after arms.

## Decision rule

This pilot reports evidence only. No result, including a positive held-out
number, promotes the threshold into production or changes ranking. Any future
configuration change requires a separately recorded decision after reviewing
the JSON and Markdown reports.

## Prediction

The relaxed rule should materially raise coverage. I do not predict a positive
or negative OOS mean-R excess: the added cohort is exactly the marginal band
that was absent from the old signal cache, so its outcome is not observable
without this opportunity replay.
