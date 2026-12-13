# Pre-registration — capacity-aware attribution of structural-stop signals

Written 2026-08-02 before implementing or running this attribution study.  The
purpose is diagnostic: identify which *already observable* signal conditions
and which portfolio-capacity states explain the realised results of the
existing `entry_ready` cohort.  It does not tune a stop, score, detector,
ranking, scan, or production screen.

The 2023--2025 OOS period has already been viewed in the raw-R and
position-aware tactical-stop studies.  It is therefore used only to **reject**
an IS-generated research hypothesis.  It cannot promote a filter or capacity
policy to production; any surviving hypothesis requires a separately
pre-registered fresh-period confirmation.

## Frozen population and execution

- Inputs are the immutable `n1.json.gz` and `n2.json.gz` signal caches for IS
  (2016--2022), and `n3.json.gz` for OOS (2023--2025), with their matching
  `*.paths.json.gz` sidecars under `reports_benchmark/deep_2026`.
- Identity and joins are exactly `(ticker, date)`.  Duplicate keys are fatal.
- The runner reuses the prior study's narrow replay: it restores only the
  archived `primary_setup` on an isolated, read-only DuckDB copy, confirms its
  saved raw features, and retains only `trade_plan.status == entry_ready`.
- The sole exit is the existing primary-detector structural invalidation.  A
  close at or below the raw level exits at that close less 20 bp.  Entry is the
  archived close plus 20 bp.  There is no stop buffer, fallback, minimum stop
  distance, rescore, detector replay beyond the recorded primary, or network
  request.
- The position-aware book is identical to
  `2026-08-02-position-aware-tactical-stops.md`: $10,000,000 initial NAV per
  block, 0.50% of pre-entry NAV risk budget, 10% maximum position, 10% of
  signal-date 50d average dollar volume, 100% gross NAV cap, no leverage,
  zero cash yield, no rebalance, and 40 bp round-trip costs.
- A point needs a finite structural level below entry with risk at most 10%, a
  finite 50d average dollar volume, and a complete 63/126-bar path.  The same
  strict cohort criteria apply to every segment in a given horizon.  Missing
  data is reported as an exclusion, never filled with a legacy level.

No `headline_ranking`, `focus_blend`, detector, setup configuration, scan,
historical report, production stop, or live market store is changed.

## Locked segment definitions

All values are measured using bars available through the signal date.  Segment
membership is fixed before forward outcomes are read.

### Pre-entry diagnostic and filter-eligible dimensions

1. **Primary setup** — the archived primary detector identity.  It is reported
   for attribution only; it is not eligible for a filter hypothesis because it
   is an app-internal selection label rather than a trader rule.
2. **Market regime** — `confirmed_uptrend`, `under_pressure`, `correction`, or
   `unknown` from the existing `compute_regime(SPY, QQQ)` using only daily bars
   through the signal date.  It is a descriptive historical replay; no market
   gate is enabled.
3. **Trigger extension** — raw `(entry - primary_trigger) / atr20`, bucketed as
   `0.00–0.10 ATR`, `0.10–0.30 ATR`, and `0.30–0.50 ATR`.  The entry-ready
   contract already prevents values above 0.50 ATR.
4. **Nearest existing MA-support extension** — choose the highest valid value
   below entry among the signal-date 50d, 150d and 200d SMAs and completed-week
   30w SMA.  Report `(entry - support) / atr20` in `<=1 ATR`, `1–3 ATR`, and
   `>3 ATR`; a missing support is reported separately.  This is an explanatory
   projection of existing indicators, not a new MA, band, or production
   indicator.
5. **Structural entry risk** — `<=3%`, `3–6%`, and `6–10%`, using the current
   raw structural-risk calculation.
6. **50d average dollar volume** — `$5–10m`, `$10–25m`, `$25–50m`, and
   `>= $50m`.

### Portfolio-state diagnostics only

The following labels are first determined in the **full all-signal structural
book** and then used to explain capacity pressure.  They are intentionally not
filter candidates: neither is knowable from a ticker alone before the book's
same-date demand is allocated.

7. **Individual-cap limited** — the risk-budget request was limited by the
   10%-of-NAV position cap or the 10%-of-ADV cap before same-date scaling.
8. **Same-date gross scaled** — the qualified request was pro-rated because
   remaining book cash/gross capacity was insufficient on that date.

Every labelled segment is also simulated as its own structural-stop book with
the same fixed NAV and constraints.  That gives valid segment-level return,
drawdown, tail and turnover metrics.  For the two portfolio-state dimensions,
the label still comes from the full book; the standalone result is explicitly a
capacity-conditional diagnostic, not an executable pre-entry filter.

## Reported outcomes

For every block, horizon, dimension and segment, report the standalone
capacity-aware book's:

- net return on initial NAV and ending NAV;
- realised trade expectancy (mean net P&L divided by actual entry cost);
- median daily portfolio return;
- maximum drawdown and 5th-percentile daily return (tail loss);
- gross turnover, completed trade count, entry-date count, and the shares
  individually capped or gross-scaled; and
- date-equal-weighted net EV: mean over entry dates of aggregate realised net
  P&L divided by the NAV just before that date's entries.

The full all-signal book is included as the common reference.  Named examples
for each dimension are deterministic, by `(ticker, date)`, and include the
largest gain/loss and one capacity-bound trade when available.

## Hypothesis nomination, fixed before the run

This study may nominate at most one **future filter hypothesis**, never a
production rule.  Only a removal filter based on one of the pre-entry,
filter-eligible dimensions above may be considered.  A candidate means
excluding exactly one named bucket while retaining every other qualified
signal; no ranking-based replacement is allowed.

For every eligible bucket, run the corresponding filtered structural book and
compare it with the all-signal structural book on 6m outcomes.  A bucket enters
the IS candidate set only if:

1. the removed bucket has at least 100 completed IS trades and 24 IS entry
   dates;
2. the filtered book has strictly positive date-equal-weighted net-EV delta;
3. a deterministic 10,000-replicate bootstrap over entry dates, seed
   `20260802`, has its full 95% interval above zero; and
4. the filtered book's maximum drawdown is no more than 1.00 percentage point
   worse than the all-signal book.

If multiple buckets qualify, choose only the bucket with the largest IS
date-equal weighted net-EV delta, breaking an exact tie by fixed dimension
order then lexicographic bucket label.  If none qualify, report no filter
hypothesis.  Primary setup and portfolio-state labels are excluded from this
selection by design.

The selected IS hypothesis is **rejected** if its 6m OOS filtered-book delta is
negative, its OOS maximum drawdown is more than 1.00 percentage point worse,
or its removed OOS bucket has fewer than 50 trades or 12 dates.  A non-rejected
hypothesis is labelled `future_confirmation_required`, not adopted.  OOS
metrics never select between candidates, change a bucket boundary, or create a
new capacity policy.

## Integrity checks and limits

- Record hashes for every cache, sidecar, configuration and copied DuckDB.
- Reject duplicate keys, invalid/missing segment values and incomplete paths;
  report counts by reason and by horizon.
- Confirm that the copied DuckDB hash is unchanged after the read-only run.
- Validate no segment can contain a trade outside the common structural cohort
  and that segment counts reconcile to the cohort for each dimension.
- Daily data cannot determine intraday stop execution.  The close-breach model
  and 40 bp cost are deliberately conservative but are not broker-fill claims.
- The historical regime is index-only and excludes the nightly breadth sample,
  which was not archived point-in-time for every historical signal.
- Segment results are associations, not causal explanations.  Multiple
  segments are descriptive; only the registered IS selection rule may nominate
  one future confirmation hypothesis.
