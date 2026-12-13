# Pre-registration — MA Cluster RVOL Thrust event-day retrospective v2

Written 2026-08-08 before running the event-day study. This replaces the
quarter-end confirmation design, which is invalid for a one-bar thrust signal.
The earlier 100-ticker pilot exposed 2023–2025 outcomes; every ticker in that
pilot is therefore excluded from both signals and controls in this study.
The exclusion reproduces its frozen deterministic sample of 100 names from
`config/liquid_backtest_tickers.txt` with seed 17; it does not exclude the
entire larger ticker file.

This is an exploratory historical confirmation, not a production release. The
store has OHLCV for inactive symbols but no complete point-in-time security
master. The research universe therefore includes current scan securities,
historical symbols absent from the current security table, and non-ETF symbols
excluded only for exchange. Eligibility is recalculated from bars at each
signal date. Remaining survivorship and delisting-return uncertainty must be
reported and prevents an unconditional edge claim.

## Frozen signal

The primary cohort is the issuer-deduplicated union of daily and completed-weekly
events. Daily and weekly results are secondary attribution cells.

All bundle levels come from the bar immediately before the thrust. A crossed MA
requires `prior_close <= prior_MA` with no tolerance and
`signal_close > prior_MA * 1.0025`. The signal close must also exceed the prior
bundle top by 0.25%, close no more than 7% above that top, and satisfy:

| Tier | maximum bundle width | minimum RVOL | minimum MAs crossed | minimum close location |
|---|---:|---:|---:|---:|
| 1 | 6% | 2.00 | 4 | 0.65 |
| 2 | 8% | 1.50 | 3 | 0.55 |
| 3 | 10% | 1.25 | 3 | 0.50 |

Daily uses EMA10/20 and SMA50/150/200 with RVOL versus the preceding 20 daily
bars. Weekly uses EMA10/20 and SMA30/40/50 with RVOL versus the preceding ten
completed weeks. The research stop is exactly 1% below the pre-thrust bundle
bottom. It is never clamped or moved. Signals whose next-open risk is below 1%
or above 25%, or whose next open is at/below the stop, are ineligible for the
primary EV estimate; risk at most 10% is reported separately as the production
trade-readiness subset.

The point-in-time liquid gate requires at least 252 daily bars, price at least
$5, prior-50-day average volume at least 300,000, prior-50-day average dollar
volume at least $5 million, close above SMA50/150/200, within 30% of the
trailing 52-week high, and non-negative 6-month relative return versus SPY.
High-confidence point-in-time price-pin/M&A patterns are excluded; medium
confidence remains in the sample and is visible in the event record.

One event per issuer and signal date is retained (lower tier, then daily before
weekly). A 63-session issuer cooldown keeps the first event and suppresses
near-duplicate thrusts. Issuer aliases are frozen to GOOG/GOOGL, FOX/FOXA and
NWS/NWSA.

## Execution and outcomes

The signal is known only after its final OHLCV, so entry is the next available
session open. Base execution charges 10 bps adverse slippage on entry and exit;
25 bps per side is the preregistered stress case. A gap through the stop exits
at that day's open; otherwise a daily low touching the stop exits at the stop.
The signal's original stop is preserved. Outcomes are measured at 63 and 126
trading sessions from entry, with stopouts, gap losses, MAE, MFE, net return and
net R retained. Incomplete paths are never silently discarded: coverage and a
separate incomplete count are reported, and primary evidence fails closed below
90% paired coverage rather than imputing an outcome.

Controls are one-to-one, same signal date, without replacement, and must pass
the same point-in-time liquid gate without a Tier 1–3 event that day. They are
matched within five RS points, then on prior dollar volume and price. Pair IDs
are preserved. A control receives the selected trade's risk fraction, making
`R_pick - R_control` a paired estimand rather than comparing unrelated stop
geometries. Only pairs complete on both sides enter a horizon estimate.
Within the RS tolerance the frozen distance is `abs(RS difference) +
0.35 * abs(log ADV difference) + 0.15 * abs(log price difference)`.

IS ends 2022-06-30, OOS starts 2023-01-01, and the interval is purged. OOS is
the decision block; IS is descriptive. The primary estimand is paired net-R
excess for the Tier 1–3 daily/weekly union. Confidence intervals are calculated
separately with issuer-cluster and contiguous six-calendar-month moving-block
bootstrap; the more conservative lower bound is used. Six months matches the
longest overlapping outcome horizon.

## Fail-closed decision

OOS is informative only when both 3m and 6m have at least 100 complete pairs,
at least 12 signal dates, at least 50 issuers, at least 80% control-match
coverage, at least 90% paired path coverage, no date above 25% of observations,
and no issuer above 10%. Evidence passes only when selected mean net R and
paired mean net-R excess are positive at both horizons and both the issuer and
time-block 95% confidence lower bounds for paired excess exceed zero.

Tier, timeframe, risk <=10%, long-base, crash-base and clear-supply cells are
secondary and descriptive. They cannot rescue a failed primary union and are
not tuned from OOS. Long-base means the existing point-in-time long-base
detector reports at least 20 weekly base bars or 12 monthly base bars.
Crash-base means at least a 60% five-year drawdown and base age of 52 weeks.
Clear supply means no overhead weekly swing high within 20% and no more than
10% of five-year weekly closes above the signal close.

No result changes `headline_ranking`, `focus_blend`, production detectors,
trade-plan gating, or the tactical stop.
