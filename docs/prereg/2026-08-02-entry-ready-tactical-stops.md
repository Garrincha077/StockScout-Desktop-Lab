# Pre-registration — entry-ready tactical-stop comparison

Written 2026-08-02, **before opening the `deep_2026` signal caches or running
this comparison**. This is a stop-selection measurement only. It does not
change detectors, `headline_ranking`, `focus_blend`, scan reports, or the
production `tactical_stop_level`.

## Question and hypothesis

For historical setups that would satisfy the current `trade_plan` contract as
`entry_ready`, compare four fixed stop definitions:

1. **Structural invalidation** — the raw `invalidation_level` from the
   archived primary detector result. This is the incumbent reference, not the
   clamped legacy headline level.
2. **Confirmed swing-low** — the most recent daily low that is strictly lower
   than the two preceding and two following daily lows, with both following
   bars available on or before the signal date. The stop is that low; no
   percentage buffer is added.
3. **Trigger-candle low** — the low of the signal-date daily candle: this is
   the candle that first qualifies as a fresh, post-trigger entry under the
   historical snapshot. The stop is that low; no percentage buffer is added.
4. **MA/support** — the highest valid support below the entry among the
   signal-date 50-day SMA and completed-week 30-week SMA. This is deliberately
   a deterministic nearest-below-support rule, not a search over moving-average
   periods or offsets.

The hypothesis is intentionally directional but not promotional: a nearer
stop may improve capital efficiency only if its greater stop-out frequency is
more than offset by realized R. I expect no alternative to clear the decision
bar reliably enough to replace structural invalidation, because close-only
paths under-count intraday stop touches and tight stops have already shown a
large sensitivity to realistic breach exits.

## Frozen data and execution

- Signal population: point-in-time `reports_benchmark/deep_2026/n1.json.gz`,
  `n2.json.gz`, and `n3.json.gz`, paired respectively with their immutable
  `*.paths.json.gz` sidecars. Signal identity is exactly `(ticker, date)`.
- Historical OHLC context: a byte-for-byte **copy** of the DuckDB market store,
  selected only through a dedicated `--config` file. The runner rejects a
  config resolving to the live `data/market/market.duckdb` path. It opens the
  copy read-only and does not run a scan, backfill, detector, or network call.
- Blocks: the existing lock is retained: IS = `n1` + `n2` (2016–2022) and OOS
  = `n3` (2023–2025). No threshold, definition, rank, or decision is selected
  from OOS.
- Price basis: entry and all forward outcomes come from the path sidecar; stop
  levels and as-of features come from the copied store. A record is rejected if
  the copied-store close on `(ticker, date)` materially disagrees with the
  sidecar entry, rather than silently mixing price bases.
- The runner must reject duplicate `(ticker, date)` keys across windows,
  missing/short paths, absent primary detector structure, or a non-read-only
  copied-store configuration. Such rows are reported as exclusions, never
  repaired with legacy headline levels or the current price.

## Entry-ready cohort and comparability

For each cached historical signal, the runner reconstructs only the archived
primary detector result and calls `calculate_trade_plan` with:

- the path-sidecar entry close as price;
- `atr20` calculated on bars available through the signal date;
- the archived raw primary trigger and structural invalidation.

Only `trade_plan.status == "entry_ready"` is eligible. Its existing 10% entry
risk and 0.5-ATR freshness gates are therefore retained; no new entry filter is
introduced. A missing historical primary result is `insufficient_data`, not an
invitation to choose a different setup or use a legacy bounded stop.

The main comparison is a **paired common cohort**: an entry-ready record is in
the headline table only when all four stops are finite, strictly below entry,
and each has initial risk above zero and no more than the existing 10%
actionability limit. The report
also shows each variant's standalone valid count and exclusion reasons, so
common-cohort fairness cannot conceal an impractical stop definition.

No detector output, ranking weight, score or primary selection is changed or
re-optimized. The archived setup identity is read as evidence only.

## Outcome, fixed before the run

For each stop variant and each record, initial risk is
`(entry - stop) / entry`. At 3m (63 bars) and 6m (126 bars):

- if a **daily close** first reaches or falls below the stop, exit at that
  breaching close and compute `R = (exit / entry - 1) / risk`;
- otherwise exit at the horizon close in the path sidecar using the same
  formula;
- paths shorter than the horizon have no outcome at that horizon.

This is a close-only result: intraday stop touches are unavailable and are
therefore under-counted. The implementation must not substitute the idealized
`R = -1` fill convention.

For every variant/block/horizon, report:

- number of valid trades and number with a complete outcome;
- mean R and median R;
- win rate (`R > 0`);
- stop-out rate;
- median MAE and MFE in R, measured from entry through the realized exit bar
  (or through the horizon for survivors); and
- named examples, chosen deterministically by `(ticker, date)`: one largest
  gain, one largest loss, and one first stop-out where available. Their entry,
  stop, risk, exit date/bar and realized R must be included.

The report also gives paired deltas versus structural invalidation for the
common cohort. Date-level aggregation is displayed alongside pooled trades;
the latter is descriptive, while the decision rule below uses the former.

## Decision rule

No production stop changes in this run. An alternative is merely eligible for a
future decision if, on the **6m common OOS cohort**, all conditions hold:

1. at least 200 completed `(ticker, date)` trades and at least 24 distinct
   rebalance dates;
2. its date-equal-weighted mean R exceeds structural invalidation by at least
   0.10 R; and
3. a deterministic 10,000-replicate bootstrap over rebalance dates (seed
   `20260802`) has a 95% interval for the paired date-mean-R delta wholly above
   zero.

If no alternative meets every condition, the result is **no clear winner** and
structural invalidation remains the production tactical stop. Even if one does
meet them, this experiment only proposes it for a separate implementation
review; it does not promote a stop automatically. If more than one alternative
meets every condition, that is likewise **no single clear winner** for this
study: retain structural invalidation rather than selecting one by a new,
unregistered tie-breaker.

## Non-goals and integrity checks

- No ranking, screen, detector, feature, config or report rewrites.
- No parameter grid, alternate MA period, stop buffer, horizon, split, or
  after-the-fact cohort selection.
- Cache/path records and the copied DuckDB are read-only inputs; generated
  result JSON/Markdown is written under `reports_benchmark/` and is evidence,
  not a runtime scan artifact.
- Every cache/path pair is validated on `(ticker, date)` before outcomes are
  calculated. The report records source file hashes and copied-store path/hash
  so the result can be replayed exactly.

---

## Schema addendum — archived levels are absent

Recorded 2026-08-02 after inspecting the cache **schema only**, before reading
any return/path outcome or computing a result. Cache version 1 preserves the
archived `primary_setup`, `triggered_setups` and raw-feature snapshots, but not
the primary setup's `trigger_level` or `invalidation_level`. The original plan
therefore cannot be derived from cache fields alone.

The frozen remedy is narrowly read-only: for each archived `(ticker, date)`,
replay **only its already-recorded primary detector** against bars through that
date from the copied DuckDB. Do not run the other detectors, scorer, primary
selection, prefilter, scan, provider or network call. Its identity continues
to be the cache's `primary_setup`; the replay only restores the two detector
structure levels that the cache schema omitted.

The runner must confirm that this one detector is still triggered where the
cache lists it in `triggered_setups`, and must compare the replayed raw-feature
keys that appear in the archived primary snapshot. A mismatch, missing primary
raw block or replay exception excludes the record with an explicit reason.
It may not choose another setup, reuse the legacy headline level, or derive a
level from future bars. This addendum leaves the four stop definitions,
population, split, outcome and decision rule above unchanged.

## Contract correction — no invented minimum risk gate

Recorded 2026-08-02 before calculating an outcome. The first wording of the
common-cohort condition incorrectly described a 1%–10% actionable range.
`trade_plan.calculate_trade_plan` currently defines an `entry_ready` setup with
a structural risk **at or below 10%**; it has no 1% minimum. The 1% legacy
clamp belongs to a different presentation/risk-level helper and must not be
silently introduced into this measurement.

Accordingly, the common cohort and standalone variants require only a finite
stop strictly below entry and `0 < initial_risk <= 10%`. This is a correction
to match the production readiness contract, not a stop parameter, and it does
not change any level, outcome, split or decision threshold.
