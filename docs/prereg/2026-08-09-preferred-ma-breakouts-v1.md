# Pre-registration — Preferred MA Breakouts v1 scan-time audit

Written before the scan-time score was measured. This is a retrospective
preference-fit audit, not a new untouched holdout: the 2023–2025 outcomes were
already inspected while the six descriptive thresholds were developed.

## Frozen point-in-time score

Every metric uses only bars through the signal close. Entry-open data is never
an input. Pattern risk is measured from `signal high * 1.001` to the unchanged
research stop at `prior bundle bottom * 0.99`. The prior 252-bar high, ATR20,
average volume50 and up-volume20 windows all end one bar before the signal.
Daily and weekly events use their own timeframe bars.

One point is awarded for each condition: pattern risk ≤8.06%, MA width ≤5.21%,
distance to the prior 252-bar high ≤−9.42%, signal range ≤1.66 prior ATR20,
signal volume ≤1.47 times prior average volume50, and prior up-volume share
≥50.5%. The 0–100 display value is points / 6. A score is unavailable unless
all six inputs exist. Distance below −25% is a warning, not a score change.

## Audit

The frozen 2,407 matched event/control pairs are joined on ticker and signal
date to the exported point-in-time OHLCV bundle. Report score buckets for IS,
OOS, daily, weekly, calendar year and a SPY 200-day trend regime sourced from
the copied research DuckDB. For base and stress execution report sample, mean
pick R, paired excess R and monster rate at 3m/6m. Report issuer-cluster and
six-calendar-month block bootstrap intervals, date/issuer concentration, and
the share of positive 6m R contributed by the top 1% of selected events.

No result changes `headline_ranking`, `focus_blend`, any detector, trade-plan
gating or tactical stops. The UI and Telegram must label this score as
experimental preference fit even if retrospective results are positive.
