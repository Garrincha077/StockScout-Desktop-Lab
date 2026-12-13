# Pre-registration — position-aware tactical-stop comparison

Written 2026-08-02, before implementing or running this measurement.  The
question is not which stop has the fewest stop-outs.  It is whether a stop
definition has a higher *net, capacity-constrained expected return on
capital* once every trade is sized and an entire overlapping portfolio is
simulated.

This is a secondary analysis of the same archived signal population used by
`2026-08-02-entry-ready-tactical-stops.md`.  The prior study's raw-R OOS
results have been seen.  Therefore the 2023--2025 block can reject an
alternative under the rules below, but it is **not fresh independent evidence
for promoting one**.  A passing alternative is at most a candidate for a
separate, future untouched-period confirmation; no production stop changes in
this study.

## Fixed question and population

Compare exactly these four static levels, with no buffers or fallbacks:

1. raw primary-detector structural invalidation;
2. most recent two-left/two-right confirmed daily swing low;
3. trigger-date daily candle low; and
4. highest support below entry among the signal-date 50d SMA and completed-week
   30w SMA.

The source population is unchanged:

- `reports_benchmark/deep_2026/n1.json.gz` and `n2.json.gz`: IS, signal dates
  2016--2022;
- `reports_benchmark/deep_2026/n3.json.gz`: OOS, signal dates 2023--2025; and
- their paired immutable `*.paths.json.gz` sidecars, keyed solely by
  `(ticker, date)`.

For each archived record, replay only its archived primary detector against a
read-only copy of DuckDB, as specified in the prior preregistration.  A record
must have matching raw primary features, a matching sidecar/copy entry basis,
`trade_plan.status == entry_ready`, a complete path for the measured horizon,
and all four finite stops below its entry with `0 < risk <= 10%`.  This paired
common cohort prevents one stop gaining an apparent advantage merely because a
different population was eligible.  No ranking, detector, setup identity,
prefilter, score, `headline_ranking`, `focus_blend`, scan report, or historical
report is rewritten or re-run.

## Locked implementation assumptions

The user confirmed these values before this grid:

| Item | Locked value |
|---|---:|
| Initial NAV per block | $10,000,000 |
| Risk budget per trade | 0.50% of pre-entry NAV |
| Maximum position | 10.0% of pre-entry NAV |
| Liquidity maximum | 10.0% of signal-date 50d average dollar volume |
| Portfolio gross cap | 100% of current NAV; no leverage or borrowing |
| Entry slippage/cost | 20 bp, paid on every buy |
| Exit slippage/cost | 20 bp, paid on every sell |
| Main horizon | 6m / 126 trading bars |
| Supporting horizon | 3m / 63 trading bars |
| OOS max-drawdown tolerance | no more than 1.00 percentage point worse than structural |

No minimum stop-distance or minimum risk filter is introduced.  A very narrow
stop may therefore be valid, but its risk-budget size is naturally bounded by
the 10% position cap, the 10%-of-ADV capacity cap, and the 100% gross cap.  It
cannot manufacture unlimited capital efficiency through a tiny R denominator.

### Fill, sizing, and daily book rules

- A signal enters at its archived close multiplied by `1.002`.  The static
  stop *level* is unchanged.
- A stop triggers only when the next observed daily close is at or below that
  raw level.  The sale fills at that observed close multiplied by `0.998`.
  A survivor sells at the horizon close multiplied by `0.998`.  This retains
  the existing conservative close-breach convention while charging both sides
  of the trade.
- Before gross scaling, risk size is
  `0.005 * pre_entry_NAV / (entry_fill - stop_level * 0.998)`.  Desired buy
  notional is that share count times `entry_fill`, bounded by the smaller of
  `0.10 * pre_entry_NAV` and `0.10 * avg_dollar_volume_50d`.
- On each signal date, existing positions are first marked or closed at that
  date's close.  New positions receive their bounded desired amounts, then are
  proportionally scaled only if their aggregate cost exceeds remaining cash.
  This preserves every qualified signal without a ranking-based replacement.
- The book is marked on the union of available US trading dates.  Cash earns
  zero.  There is no re-entry, rebalancing of open positions, borrowing,
  interest, dividends, or corporate-action adjustment beyond the archived
  split-only price basis.

The report separates (a) a trade constrained by its own position or liquidity
cap from (b) a trade reduced because same-date requests exceeded book cash.
Both are capacity facts, but only (a) is the requested size-capped rate.

## Outcomes and reporting

Each stop/block/horizon reports, from its daily simulated equity curve:

- net return on initial NAV and net ending NAV;
- trade expectancy: mean realised net P&L divided by the actual entry cost of
  each completed trade;
- median daily portfolio return;
- maximum drawdown from daily closing equity;
- 5th-percentile daily portfolio return as tail loss;
- gross turnover, defined as total entry plus exit cash notional divided by
  initial NAV;
- completed trade count, individual-cap-limited rate, liquidity-cap-limited
  rate, and same-date gross-scaling rate; and
- deterministic named examples with entry, stop, actual allocated dollars,
  exit, net P&L, and the binding constraint where present.

For the decision, each entry date contributes its aggregate realised net P&L
as a fraction of the NAV immediately before that date's entries.  These date
returns are compared pairwise to structural invalidation on the common cohort.
The report displays both pooled trade metrics and the date-equal-weighted
delta; the latter alone controls the decision.

## Decision rule

An alternative can only be marked a **research candidate** when, on the 6m OOS
common cohort, all of the following hold:

1. at least 200 completed `(ticker, date)` trades and at least 24 entry dates;
2. date-equal-weighted net-EV delta versus structural invalidation is strictly
   positive;
3. a deterministic 10,000-replicate bootstrap over entry dates, seed
   `20260802`, has its full 95% interval above zero; and
4. its daily maximum drawdown is no worse than structural's by more than 1.00
   percentage point.

If no alternative satisfies every condition, retain structural invalidation.
If multiple alternatives satisfy them, retain structural invalidation because
no tie-breaker is registered.  Even if exactly one passes, do not change the
production tactical stop: document it as a candidate for a fresh untouched
period and separate implementation review.

## Integrity checks and limitations

- The runner must reject live DuckDB, duplicate `(ticker, date)` records,
  missing or mismatched replay context, missing `avg_dollar_volume_50d`, and
  incomplete paths.  It records exclusion reasons and SHA-256 hashes for every
  input.
- The original DuckDB and all source cache/path reports remain untouched; the
  test uses only a dedicated `--config` copy and writes a new report stem.
- Daily OHLC data cannot establish an intraday execution price.  The result is
  intentionally a close-breach, 40 bp round-trip estimate, not a claim about
  broker fills or live capacity.
- Because this is a follow-on to a viewed raw-R OOS study, its OOS evidence is
  useful for rejection and robustness reporting but insufficient by itself for
  production promotion.
