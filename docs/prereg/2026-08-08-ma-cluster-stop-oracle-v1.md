# MA-cluster thrust stop oracle v1

Status: frozen before executing the stop grid on 2026-08-08.

## Question

For the 2,407 already matched MA-cluster/RVOL thrust events in
`ma_cluster_rvol_thrust_event_v2`, which single, consistently executable stop
rule would have produced the best historical realized R over 2016-2025?

This is intentionally an ex-post optimization.  The full sample may select the
winner and the result is an exploratory historical upper bound, not an OOS edge
claim and not authorization to change the production tactical stop.  IS/OOS,
year, and 25 bps stress slices are diagnostics of fragility only.

## Frozen execution model

- Reuse the exact event records from the SHA-256-pinned v2 result; do not rerun
  or alter the detector, matching, ranking, or event dates.
- Enter at the next session open, with 10 bps slippage per side (25 bps stress).
- Detect gap and intraday stop hits from daily OHLC; exit at 63 and 126 sessions
  when no stop is hit.
- A stop is eligible only when it is below the slipped entry and its initial
  risk is between 1% and 25%.  Reject invalid observations; never clamp a level.
- Every market-derived level uses only bars available through the signal close.

## Frozen grid

- Baseline and bundle bottom buffers: 0%, 0.5%, 1%, 2%, 3%, 5%.
- Fixed entry risk: 1% through 25% in 0.5 percentage-point increments.
- ATR20 distance below the signal close: 0.5 through 5.0 ATR in 0.25 steps.
- Signal-bar low, most recent confirmed 2-left/2-right swing low, and trailing
  3/5/10/20/40/63-session lows, each with 0/0.1/0.25/0.5 ATR buffer.
- EMA10, EMA20, and SMA50, each with 0/0.1/0.25/0.5 ATR buffer.
- `nearest_structural`: the highest valid pre-entry structural level below the
  signal close (bundle bottom, signal low, confirmed swing, EMA10/20, SMA50).

ATR20 is the 20-session simple average true range through the signal bar.

## Frozen summaries

Report separate full-sample winners for mean 3m R, mean 6m R, the maximin
(`min(mean_3m_R, mean_6m_R)`) balanced score, and mean 6m net return.  A rule is
eligible for the main winner table only if it retains at least 90% of the
baseline's complete paths in both horizons.  Also report the unconstrained
winner with its coverage so sparse rules cannot win silently.

Report the impossible per-event oracle (best stop after seeing each future
path) only as a labelled clairvoyant ceiling.  It is never a tradable rule.

## Interpretation

The full-sample winner answers the user's counterfactual question, “what would
have been ideal?”  It must be labelled curve-fit.  No production or ranking
change follows from this run.  Any later promotion requires a new untouched
holdout or walk-forward experiment preregistered separately.
