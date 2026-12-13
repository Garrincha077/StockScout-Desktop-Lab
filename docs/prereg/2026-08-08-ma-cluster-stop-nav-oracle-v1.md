# MA-cluster thrust position-aware stop oracle v1

Status: frozen before running the position-aware grid on 2026-08-08.

This is a deliberately ex-post extension of `ma_cluster_stop_oracle_v1`.  The
1.5% full-sample mean-R winner and its heavy-tailed result were already visible
before this extension was specified.  Consequently, every result here is a
descriptive curve-fit and cannot validate a production stop.

The stop grid, input-event SHA-256, entries, OHLC stop handling, horizons, and
10/25 bps costs are unchanged.  Add the previously accepted portfolio defaults:

- initial NAV: $10,000,000;
- risk budget: 0.50% of NAV per trade;
- maximum position: 10% of NAV;
- capacity limit: 10% of the event's prior 50-session average dollar volume;
- no leverage for the standalone sizing calculation.

For each event independently, allocate the minimum of risk-budget size,
position cap, ADV cap, and NAV.  Report mean contribution to NAV per trade.
This is not a concurrent portfolio simulation: it does not compound NAV or
resolve overlapping positions.  It exists to stop a tiny price-risk denominator
from masquerading as the best deployable result.

Select and chart the >=90%-coverage rule with the highest full-sample mean 6m
NAV contribution.  Also report R-distribution concentration, years, IS/OOS,
cost stress, and the original mean-R winner.  No production change follows.
