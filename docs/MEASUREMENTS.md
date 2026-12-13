# Measurement log

**This file is the archive.** It was `docs/PRODUCTION_GOAL.md` from 2026-07-25
to 2026-07-28, and it grew by accretion: every measurement, pre-registration,
result and retraction was appended in the order it happened. That made it the
project's evidence base and, at 1,665 lines, useless as the thing an autonomous
session reads to find out what to do next.

So it split. **[PRODUCTION_GOAL.md](PRODUCTION_GOAL.md) now carries the goal,
the current state and the backlog**; this file keeps the derivations, in
chronological order, unedited. Nothing here was deleted or reworded — when the
new file says a thing is established, the run that established it is below.

Read this file when you need to know *why* something is believed, or when a
result looks worth re-litigating; the failed predictions and retracted
recommendations are kept deliberately, because they are the cheapest way to
avoid proposing the same wrong thing twice.

---

Single-user, end-of-day stock screener. The bar is the class of Deepvue /
MarketSurge / Minervini SEPA tooling, narrowed to what this user actually
trades. Written 2026-07-25 to survive context loss: an autonomous session
should be able to read this file cold and know what to do next.

## Non-goals

- Real-time or intraday data. EOD only.
- Multi-user, cloud deployment, mobile.
- **Growth fundamentals (EPS/sales growth, acceleration, surprise history).**
  Deferred by the user on 2026-07-25 — "nisu bitni za sad". They need a paid
  source (Stooq carries none), so they are a money decision, not a code one.
  What already exists stays: insider buying, float, short interest, earnings
  proximity.

## Goal status, 2026-07-26

The user's `/goal`: **`marketdata verify` green, full nightly under 20 minutes,
seven consecutive unattended nights.**

| condition | state | evidence |
|---|---|---|
| `marketdata verify` green | **met** | `verify exit=0 elapsed=16.1s` in the stopwatch run; green again after the bundle import, after the UI-triggered import, and in both unattended runs of 2026-07-26 |
| full cycle under 20 min | **met** | **903.2 s = 15.05 min**, stopwatch, eligible universe of 2,438. Was 40.4 min the same evening |
| 7 consecutive unattended nights | **not met — streak 0** | `scout report nights --required 7` |

The third cannot be closed in a day. It needs seven trading sessions, and until
2026-07-26 it could not accumulate at all: nothing was scheduled. The
`Stock Scout Nightly` task now exists — 22:30 daily plus a logon trigger,
`-Scheduled`, this working copy, no limit, `PowerAction None`, catch-up for
missed days, no second instance.

### The first two unattended runs, 2026-07-26

**Run 1, 00:01:38 — failed, and not for a data reason.** `verify` green over
27,148,312 bars, `readiness` ready, and the scan exited cleanly after 12.7
minutes. Then the script could not append that command's output to its own log
("the process cannot access the file ... because it is being used by another
process"), and because the append sat *before* the exit-code check, a sharing
violation became "the command failed". The retry re-ran the same 12-minute
scan and died the same way. 26 minutes of work discarded, a false FAILED alert
sent, streak still 0. Both complete reports survive in
`reports_pending/20260726_000138/`.

**Run 2, 09:17:51 — succeeded, unattended.** Fired by the logon trigger,
1405.9 s, `verify` green, promoted `2026-07-24 (1)`,
`manual_intervention: false`. The first genuine night in the ledger.

**The streak still reads 0, and the reason is worth knowing.** The most recent
`as_of` in the ledger is **2026-07-25 — a Saturday**, written before
`today_as_of()` was changed to use `last_trading_day()`. It records an
operator-launched dry run with `-Limit 25`. `current_streak` counts back from
the most recent session, hits that attended record, and stops — so a phantom
session from a fixed bug is currently discarding a night that was legitimately
earned. Two honest ways out: leave it and let the streak restart from Monday's
session, or append a correcting record marking that run what it actually was, a
rehearsal. **The ledger has not been touched; this is the user's call.**

Runs an operator started are marked `manual_intervention: true` on purpose:
counting them would put the streak at seven without a single unattended night
in it, which is the exact number the criterion exists to measure.

## Acceptance criteria

Each one is checkable. Do not mark the goal met on impression.

**Reliability — the night runs itself or fails loudly**

1. `marketdata verify` is green at the end of every nightly run.
2. No silently partial data. If the network delta cannot finish, the run says
   exactly which tickers were deferred and `readiness` reflects it.
3. Seven consecutive unattended nightly runs with no manual intervention.
4. Every integrity check that can abort the nightly emits ticker+date samples,
   not just a count. (A count alone cost an hour of ad-hoc SQL on 2026-07-25.)

**Speed — the measured bottleneck is the network, not DuckDB**

5. Full cycle (refresh → verify → readiness → liquidity → run → promote) under
   **20 min** wall clock over the eligible universe.
6. `bulk_prewarm` under **60 s** — i.e. the store is fresh enough that no
   network fallback is needed.

**Analytical honesty**

7. No fabricated windows. Every long-horizon field is either real or
   explicitly null. Done for the stage classifier's range windows on
   2026-07-25; the rest of the pipeline has not been audited for the same
   `tail(min(N, len))` pattern.
8. The three-arm backtest exists and has been run — baseline (parquet,
   dividend-adjusted, 10y) / basis-only (DuckDB split-only, same 10y window) /
   deep (DuckDB split-only, full history) — so that setup threshold retuning
   is evidence-based rather than guessed. `scripts/backtest.py` still
   hardcodes parquet at line 93.

**Frontend — the app is usable, not just the data correct**

9. `npm run build` succeeds and `npx tsc --noEmit` is clean. The production
   build is the gate, not the dev server: `/runs/[date]/[ticker]` 404s under
   Turbopack dev while working in prod, so dev-only checks prove nothing.
10. Every route reachable from the sidebar renders against a promoted run with
    **zero console errors** — dashboard, stages, candidates, launch,
    accumulation, crash-bases, groups, ETFs, IPOs, macro, watchlist, alerts,
    screener, settings, ticker detail.
11. The ticker chart renders at every range including 20Y and Max, with the RS
    overlay on and off.
12. No dead end when the backend is down or a run is missing: every view shows
    a stated error or empty state, never an indefinite spinner or a blank page.
13. Every mutating control in Settings reports its outcome — a scan, an archive
    import or a rebuild must end in a visible success or a visible failure with
    the reason, never in silence. (The archive import returned `null` on
    success until 2026-07-25 because rich wrapped the JSON.)

**Workflow — the loop the user actually lives in**

14. The nightly ends with a promoted run and a digest that reaches the user;
    a failed night reaches them too, with the failing step named.
15. A forgotten Stooq download degrades, never breaks: the archive is skipped,
    bundles and the network delta cover what they can, and `readiness` says how
    stale things are.
16. Nothing the app does reaches the outside world unless the user asked for
    it. `--no-notify` exists for exactly this and any new send path must route
    through `send_message`.

**Interactivity**

17. A screener filter change re-queries the live store rather than the nightly
    artifact, under 1 s for the full eligible universe.

**Hygiene**

18. Unit tests green. Ruff no worse than HEAD. `npx tsc --noEmit` clean. No
    runtime `data/` artifacts committed.

## Phase 2 goal: make the app better, in a way that can be checked

Added 2026-07-26 at the user's request. "Better" is unfalsifiable on its own,
and today it was twice the reason a plan was wrong — narrowing the delta was
going to make refresh finish (it did not) and the SQL prefilter was going to
cut the scan (it would have bought 5 %). So this is written as three stages
that each end in a number or a check.

### 2z. Landed 2026-07-26: the night survives its own logging

Ahead of 2a, because run 1 above showed the night could be killed by something
that had nothing to do with the app's data.

* `scripts/lib/nightly_log.ps1` — `Add-LogText` retries a locked file five
  times with backoff, opens `FileShare::ReadWrite` so tailing the log cannot
  break the run either, writes UTF-8 without a BOM from both call sites, and
  **never throws**. Separate file so it can be tested; 17 assertions in
  `scripts/tests/test_nightly_log.ps1`, including that it emits nothing to the
  pipeline — the failure mode that made `Tee-Object` null every JSON the
  automation parsed.
* `Invoke-Scout` settles the exit code *before* logging. Whether the command
  worked and whether we could write about it are now different questions.
* **A rehearsal is no longer mistaken for a night.** A dry run or `-Limit` run
  marked its session covered, so `should_run` cancelled that evening's real
  run — the automation disabling itself with its own smoke test — and, because
  records are last-write-wins per session, a hand-launched rehearsal overwrote
  a genuine unattended night. Both had already happened. Rehearsals are now
  flagged and dropped in `_clean`: kept in the file, deciding nothing.
* The "session already covered" exit no longer records a night. It did no work,
  and the logon trigger reaches it on every boot.
* A run that aborted because another was active no longer deletes that run's
  lock — which had turned "someone else is working" into "and nothing is
  guarding it".

Proof, not inference: the nightly ran to completion with `EXIT=0` while a
second process grabbed its log four times mid-run, including during the scan's
own output write. Full suite 524 passed; the one failure is
`tests/integration/test_providers_health.py::test_tiingo_spy_daily`, a live
Tiingo 429 caused by that morning's repair step exhausting the quota. Ruff
unchanged on every file touched (35 → 35).

### 2a. Verify the frontend claims nobody has checked — **done 2026-07-26**

Criteria 9–13 had never been run. Now they have, against the promoted
`2026-07-24 (1)`, in the production build rather than the dev server.

| criterion | result |
|---|---|
| 9 — build + types | `npm run build` exit 0 in 31 s, `npx tsc --noEmit` clean |
| 10 — every route, zero console errors | 15/15 routes render, **no console errors anywhere**: `/`, `/settings`, and under `/runs/2026-07-24 (1)/`: index, dashboard, stages, launch, accumulation, crash-bases, groups, etfs, ipos, macro, watchlist, alerts, help, `[ticker]` |
| 11 — chart at every range | 1Y/3Y/5Y/10Y daily, 20Y weekly, Max monthly, RS overlay on and off, all 200. IBM `Max` returns 775 monthly bars — back to 1962, which is the Stooq depth actually reaching the chart |
| 12 — backend down | API stopped: dashboard shows "API unreachable at http://127.0.0.1:8765", ETFs shows "API disconnected · not reachable. Start Scout with start.bat", Settings shows "API offline". Every one names the cause and offers Retry. No spinner, no blank page |
| 13 — Settings reports outcomes | Bundle import with a bad path → `400 Bad Request: {"detail":"Not found: ..."}` in an error toast, with the reason |

**The ETF 404 is fixed and verified.** `FLKR` — the exact ticker from the bug
report — returns 200 and its detail page renders stage, RS and chart. So do
BWET, DECO, ARMH, SPY, QQQ, XLK. `TQQQ` still 404s, correctly: leveraged
products are excluded from the store and unreachable from the ETF tab.

**One real bug found, fixed, verified.** Five views printed the raw route
param in their header, so the Dashboard read `2026-07-24%20(1)`. A versioned
run id contains a space; the API calls pass the encoded value through happily,
which is why nothing failed and nobody noticed. `displayRunLabel` already
existed and was already used by TopBar. Now Dashboard, Accumulation, Crash
bases, Launch and Help use it too.

Two things noted, not fixed, neither a criterion failure:

* The Settings status panel renders a stale rich-formatted traceback from an
  old UI-triggered scan while the status line says `idle` and every field
  reads `-`.
* A failed mutation reports only through a 3.2 s toast, while a successful one
  also leaves a persistent stats block. Nothing is silent, but an error with a
  long file path in it is gone before it can be read. (This cost me a wrong
  conclusion: I first recorded criterion 13 as failing, because the toast had
  already faded between my tool calls.)

### 2b. Earn the right to tune, with the three-arm backtest

Both arms of `scripts/backtest.py` work; neither has been run for real. Until
they are, any threshold change is a guess dressed as a decision.

Done when all three arms have run over the full universe and many rebalance
dates — baseline (parquet, split_div) / basis-only (`--source duckdb
--history-years 10`) / deep (`--source duckdb`) — and the results say whether
the deeper history bought forward-return edge or only a nicer label.

The sharpest single question, and the one worth answering first: does the
cohort `stage == 1 AND substage == "1C_pre_breakout" AND long_term_context ==
"secular_recovery"` — an screen that could not fire at all before the migration
— carry real forward edge? If it does not, depth bought a better label and no
alpha, and that is far better learned before anything is tuned around it.

### 2c. Then setup-recognition quality

The user's own sequencing. Only after 2a and 2b, because tuning a detector
against an unverified frontend and unmeasured edge measures neither.

### 2b: the backtest is now sustainable — landed 2026-07-26

Was ~120 hours of compute for three arms at monthly cadence, and it threw the
result away when the process exited. Three changes, in the order they mattered.

**Profiled first, and one assumption was wrong.** 30 tickers × 10 dates:
detectors are **91.2 %** of the loop and five of them are 81 % —
LongBaseLaunch 100 ms/call, AccumulationBase 88, Guppy 77, EMAStackLaunch 64,
RWBSqueezeThrust 58. `compute_indicators` is 3.6 % because it is already
amortised per ticker. `classify_stage` is 2.9 %. **Slicing `.loc[:date]`, which
the plan flagged as suspicious, is 0.2 %**, and `latest_features` + `prefilter`
together are 0.25 %. That last number is what makes a sampled run honest: the
cross-sectional RS pass can cover the full universe for almost nothing while
only the detectors run on a sample.

**A signal cache, so the scan is paid for once.**
`src/stock_scout/backtest/signal_cache.py` + `backtest.py --signal-cache` +
`scripts/recalibrate.py`. Every grid in `calibration.py` already read the
finished records and nothing else — no store, no detectors, no pandas — so the
tuning was always a millisecond replay wearing a multi-hour scan as a costume.
Verified end to end: 30 calibration keys identical between the direct report
and the replay, 26 s of scanning against **1.49 s** of replay.

JSON gzipped rather than parquet on purpose. Parquet coerces `None` to NaN and
int to float in transit, which changes an aggregate without changing a line of
analysis; the round-trip test asserts the finished report is identical, since
that is the artifact decisions come from.

`recalibrate.py --holdout 0.3` splits rebalance dates **by time, never
randomly**. The grids try 360 combinations and report the best; signals days
apart share most of their forward window, so a randomly held-out date is
visible from its neighbours in the tuning set. Before this, all tuning was
in-sample, and `MIN_RELEASE_SAMPLE` guards against a small sample but not
against picking a winner out of noise.

**Processes, not threads: 4.8× measured.** 228 tickers × 6 dates, scan phase
**217 s → 45 s**. Better than the ~3× projected, because four processes each
open their own DuckDB connection where the serial path funnels every read
through one connection under an RLock. Output is identical — same tickers, same
526 signals, same 526 stage records, every calibration key equal at both 60 and
250 ticker scale. Structural rather than lucky: `_scan_ticker` is the single
body, and `--workers 1` and `--workers N` are two schedulers over it.

**Two gaps found on the way, both real:**

* Only four setups had their `raw_features` persisted, so eight could not have
  a threshold retuned without a fresh scan. All twelve do now.
* **The backtest ran eleven detectors while the scan runs twelve.**
  `crash_base_stage1` — which has its own UI tab and was vectorised the same
  morning — had never been backtested and could not be. Parity is now 12 on 12.
* The parquet cache holds **5 years, not 10** (SPY from 2021-07-06), so the
  "baseline, dividend-adjusted, 10y" arm described above was never possible
  with it. The three-arm comparison uses the window all three actually share.

### The three arms, run 2026-07-26

Same 800-ticker sample, same 18 quarterly dates 2021-09-30 → 2025-12-31, in all
three — otherwise the comparison measures the universe, not the basis. That
window is what the arms actually share: **the parquet cache holds five years,
not ten**, so the "baseline, 10y" arm this document used to describe was never
possible with it.

| arm | tickers | signals | scan |
|---|---|---|---|
| baseline — parquet, `split_div` | 738 | 3,711 | 198 s |
| basis-only — duckdb, `split_only`, 5y | 724 | 3,361 | 236 s |
| deep — duckdb, `split_only`, full history | 724 | **4,308** | 298 s |

**The basis change did nothing, and that is the answer to the migration's own
risk.** On the 3,337 (ticker, date) pairs all three produced, 3-month excess
return vs SPY: **−1.63 % / −1.64 % / −1.64 %**, win rate 41.4 / 41.2 / 41.2. A
hundredth of a point. The split-only rebuild neither bought nor cost edge.

**Depth added signals, and the added ones are better.** The deep arm produced
948 pairs the 5-year arm could not see at all: **−0.93 % excess at 46.0 % win**,
against −1.64 % at 41.2 % for the pairs both saw. So the deeper history is not
merely a nicer label — the screens it unlocks are above the average of the ones
already there.

**A trap worth recording, because I nearly reported the opposite.** The deep
arm's all-liquid baseline looks far worse — 1.13 % mean against 2.85 % — which
reads as "depth destroyed the edge". It is a selection effect: with full
history, 25 % more names clear `prefilter.min_history_days` (4,835 vs 3,873),
and the marginal names are weaker. Only the like-for-like pair comparison above
answers the question that was asked.

**What the setups are actually worth**, deep arm, 3-month excess vs SPY,
measured against the all-liquid baseline of −1.70 % on the same dates:

| setup | n | excess | vs baseline |
|---|---|---|---|
| minervini | 301 | −0.32 % | **+1.38** |
| high_rs | 123 | −0.95 % | **+0.75** |
| ema_stack_launch | 2,071 | −1.18 % | **+0.52** |
| *all signals* | 4,308 | −1.53 % | +0.17 |
| **actionable_now** | 770 | −1.66 % | **+0.04** |
| guppy | 738 | −1.74 % | −0.04 |
| accumulation_base | 297 | −1.86 % | −0.16 |
| weinstein | 371 | −2.16 % | −0.46 |
| crash_base_stage1 | 222 | −2.91 % | **−1.21** |
| ema_cross | 102 | −4.26 % | **−2.56** |

The line that should sting: **`actionable_now` — the bucket the whole app
points at — beat "any liquid name that passed prefilter" by 0.04 percentage
points.** Three setups carry the lift; `ema_cross` and `crash_base_stage1`
subtract from it. That is the first evidence-based target list this project has
had.

**Read it with the caveats, all of which shrink it:**

* One regime. 2021-2025 only, because that is where the parquet arm can go.
* Every arm is negative against SPY because the sample is 800 random liquid
  names — equal-weighted mid-caps lost badly to a mega-cap-led index in that
  window. The **vs baseline** column is the meaningful one, not the level.
* In-sample. No holdout was applied to these numbers.
* Survivorship: the universe is today's liquid names, scanned backwards.
* `high_rs` and `ema_cross` are near `MIN_RELEASE_SAMPLE`, so they are noisy.

### Pass B: the deep monthly cache, run 2026-07-26

The artifact all future tuning replays from. Monthly cadence, full history, all
2,438 liquid names, split into six date windows because the machine cannot hold
the result in one piece.

| window | period | dates | signals | wall |
|---|---|---|---|---|
| w1 | 2005-02-28 → 2008-12-31 | 47 | 29,796 | 28 min |
| w2 | 2009-01-30 → 2012-12-31 | 48 | 38,785 | 39 min |
| w3 | 2013-01-31 → 2016-12-30 | 48 | 48,564 | 49 min |
| w4 | 2017-01-31 → 2020-12-31 | 48 | 59,132 | 79 min |
| w5 | 2021-01-29 → 2023-12-29 | 36 | 51,250 | 62 min |
| w6 | 2024-01-31 → 2025-12-31 | 24 | 42,358 | 64 min |
| **total** | **2005 → 2025** | **251** | **269,885** | **5h 21m** |

Cost per rebalance date climbs from 35 s to ~130 s across the windows, and the
reason is not a regression: in 2005 few names clear `min_history_days`, by 2020
nearly all 2,438 do, and every slice of history is longer than the last.

**Splitting by date is safe, and that is not an accident.** The only
cross-ticker step in the scan is the RS percentile, which is computed *within* a
date — so a window boundary cannot change any signal's rating. Free RAM after
each window stayed between 1.9 and 3.7 GB, i.e. nothing leaked across windows.

**The pass could not be read back, at first.** Measured on w1: 18.1 MB of Python
heap per 1000 records, so 269,885 records is ~4.9 GB against 7.9 GB of RAM. Five
hours of compute that would not load. Measured where the weight was —
`*_raw_features` are **88.5 %** of a record's serialised bytes
(`setup_raw_features` alone 60.1 %), and `build_calibration_report` reads
exactly one of them, `guppy_raw_features`
([calibration.py:438](src/stock_scout/backtest/calibration.py:438)). Those
blocks were written by step 2 for tuning that has not happened yet.

So `read_cache` gained `keep_raw_features`: name the blocks you read, the rest
are dropped on load. **18.08 → 6.90 MB per 1000 records, 4.9 GB → 1.86 GB.** The
file on disk is untouched, so tuning a threshold inside a dropped block is still
a replay away rather than another scan away — `--keep-all-raw-features` loads
them when that day comes. The default keeps everything: a caller that has not
thought about it loses nothing.

### The first holdout, 2026-07-26 — and it retracts the three-arm result

251 dates split by time: **tune on 2005-02-28 → 2019-09-30** (176 dates, 157,295
signals), **hold out 2019-10-31 → 2025-12-31** (75 dates, 112,590 signals). The
grids never saw the second block.

Read `excess_vs_baseline`, never a difference of overall means: a screen that
fires mostly in bad months looks bad on the second measure even when it beat
every name available on those same days. The baseline is every liquid name on
the same date — **+2.92 % in-sample, +3.88 % out-of-sample** at 3 months. That
is a high bar; twenty bull-heavy years of an equal-weighted liquid basket.

**Any triggered setup**, 3-month excess vs the same-date baseline:

| setup | IS n | IS mean | IS med | OOS n | OOS mean | OOS med |
|---|---|---|---|---|---|---|
| crash_base_stage1 | 18,287 | −0.63 | −1.35 | 11,799 | **+1.61** | −2.13 |
| minervini | 27,555 | −0.00 | −0.58 | 17,004 | +0.52 | −0.78 |
| ema_cross | 13,880 | −0.50 | −0.94 | 9,804 | +0.22 | −1.93 |
| long_base_launch | 11,664 | +0.18 | −0.36 | 6,845 | −0.20 | −2.04 |
| ema_stack_launch | 146,146 | −0.14 | −0.42 | 102,269 | −0.30 | −1.59 |
| high_rs | 79,186 | +0.01 | −0.30 | 39,496 | −0.48 | −1.06 |
| weinstein | 70,662 | −0.08 | −0.35 | 43,829 | −0.55 | −1.53 |
| accumulation_base | 115,865 | −0.13 | −0.43 | 70,211 | −0.76 | −1.60 |
| guppy | 38,447 | −0.29 | −0.51 | 24,976 | −0.77 | −1.96 |
| glb | 41,791 | −0.17 | −0.46 | 24,759 | −1.03 | −1.80 |
| rwb_squeeze_thrust | 35,476 | −0.29 | −0.39 | 18,746 | −1.31 | −1.83 |

**The three-arm target list did not survive.** On 4,308 signals in one regime,
minervini looked worth +1.38, high_rs +0.75, ema_stack_launch +0.52. On 269,885
signals across four regimes they are −0.00/+0.52, +0.01/−0.48, −0.14/−0.30. The
caveats recorded with those numbers — one regime, in-sample, small sample — were
the right caveats, and they were fatal. Treat the pass A table as superseded.

**`actionable_now` does not beat the baseline**: −0.11 in-sample, −0.32
out-of-sample, medians −0.37 and −1.78. Pass A put it at +0.04, which was
already indistinguishable from zero. With 63× the data it is slightly negative.

**Mean and median disagree everywhere, and that is the most useful line in the
table.** Almost every setup has a median well below its mean — crash_base_stage1
out-of-sample is +1.61 mean against −2.13 median. That is a right-skewed
outcome: most signals underperform the same-date baseline while a few large
winners carry the average. It is the distribution a breakout system is *supposed*
to produce, and it is invisible to anything that looks only at means.

**Which makes the harness's own limit important.** This backtest holds every
signal for a fixed 1/3/6 months with **no stop and no exit rule**. A system whose
edge lives in cutting losers early and letting winners run cannot show that edge
here — the losers are held to term. The negative medians are consistent with
setups that would need an exit rule to be tradeable, and this measurement cannot
distinguish that from setups with no edge at all.

**No threshold survived either.** The grids, per split:

| grid | in-sample | out-of-sample |
|---|---|---|
| focus | `insufficient_edge`, rs_quality, obj −0.185 | `candidate`, balanced_rs_quality, obj 3.3 |
| accumulation | `candidate`, score≥70 / footprint≥45 / events≥4 / dryup / transition_or_ready, obj **0.7** | `insufficient_edge`, score≥45 / footprint≥55 / events≥3 / no dryup / all_phases, obj **−1.025** |
| guppy | `insufficient_edge`, obj −0.2 | `insufficient_edge`, obj −0.44 |

Each half picks different winners. Nothing is stable enough to promote.

**One thing did hold**, in `by_primary_setup` — where the setup was the dominant
one, not merely triggered:

| primary setup | IS n | IS mean | OOS n | OOS mean |
|---|---|---|---|---|
| minervini | 11,856 | **+0.20** | 8,516 | **+1.20** |
| tight_breakout | 337 | +1.56 | 317 | +1.11 |
| long_base_launch | 590 | +1.21 | 585 | +0.45 |

Only minervini has the sample to mean anything; the other two are near
`MIN_RELEASE_SAMPLE` and their medians are deeply negative.

**A gap in the harness, found by using it — now closed.** `recalibrate.py
--holdout` built a *fresh* report on the held-out dates, so the out-of-sample
grid picked its own winner. That answers "is the choice stable"; it does not
answer "what does the in-sample winner earn on data it never saw", which is the
rule this document promotes thresholds by. `apply_tuned_params` now takes the
in-sample winner unchanged and scores it on the unseen block, reusing the very
selection functions the grids select with.

### The strict holdout, 2026-07-27 — the accumulation threshold was overfit

| grid | in-sample | on dates it never saw | verdict |
|---|---|---|---|
| accumulation | **`candidate`, obj +0.70** | **−1.845** (n=1,307) | **fails** |
| guppy | `insufficient_edge`, −0.20 | −1.46 (n=16,946) | no candidate to test |
| focus | `insufficient_edge`, −0.185 | +1.75 (n=1,875) | no candidate to test |

**The one threshold the grid was willing to call a candidate loses 1.845 points
on data it was not chosen on.** Not "is smaller than hoped" — negative, against
a baseline of every liquid name on the same dates. Had the loose holdout been
trusted, this is the threshold that would have shipped.

`focus` scoring +1.75 on unseen dates is **not** a validated edge and must not be
read as one: the in-sample grid reported `insufficient_edge`, so it never chose
that blend — it reported the least-bad of a bad field. A parameter set that was
never a candidate landing positive on one block is a coin that came up heads.
The verdict logic was corrected to say so rather than print "HOLDS", which is
what it did the first time this ran.

### RS stops selecting the stage — measured 2026-07-27

The change: price above a **rising** 30-week MA is stage 2 regardless of
Mansfield RS, and in an ambiguous range the position decides rather than RS
overriding it with an `or`. Validated with `--stages-only` (120 monthly dates,
2,438 names, **587 s** against 5h21m for a full pass) and compared on the 165,538
(ticker, date) pairs both runs produced.

**3.2 % of labels moved, and every one of them out of stage 3:**

| | before | after |
|---|---|---|
| stage 1 | 23.1 % | 23.3 % |
| stage 2 | 25.4 % | **28.4 %** |
| stage 3 | **34.0 %** | **30.8 %** |
| stage 4 | 17.6 % | 17.6 % |

5,008 went 3→2, 255 went 3→1, and nothing else moved at all — stages 1, 2 and 4
are untouched, which is the regression gate this needed.

**Both predictions I made were wrong, and the reason matters.**

I said the fix would *raise* stage 2's numbers. It lowers them: the movers earn
**+0.14**, against **+1.17** for names that were always stage 2 and **−0.46** for
those that stayed in stage 3. I had also set a bar before looking — the movers
should land nearer stage 2 than stage 3 — and by that bar they fail, sitting 1.03
from stage 2 and 0.60 from stage 3.

**What the quality score says — with a correction I owe it.** I first wrote that
nobody tuned this score for the question and that it therefore confirms the
reading independently. That was wrong. Stage 2's quality formula contains
`if mansfield_sign > 0: quality += 8` — and the movers have negative RS *by
construction*, since that is why they were stage 3. So five to eight of the
ten-point gap is the RS term itself, restated. The score agrees, but it is not
independent evidence, and I presented it as if it were:

| | n | mean `stage_quality_score` |
|---|---|---|
| 3→2 relabelled | 5,008 | **54.8** |
| always stage 2 | 41,983 | **65.1** |

Ten points lower. And their substage mix is 87.6 % `2B_healthy_advance` with
**no fresh breakouts at all** — names in the middle of an advance that lag the
index, exactly the population the rule describes.

So the relabelling is right for a reason that is not performance: **these stocks
are not topping.** They are weak stage 2, and the system now says so — stage 2
with a low quality score, rather than a stage 3 that was never true. The stage
describes where a stock is; RS says how good an example it is.

Which reframes the two numbers:

* **Stage 2's +1.17 was flattered** by exiling its weakest members into the
  topping bucket. The honest figure for the real population is **+1.06**.
* **Stage 3 became a cleaner avoid signal**, from −0.42 mixed to **−0.46** once
  the names that were not tops left it.

### The named examples say the fix reached the wrong branch, 2026-07-27

Distribution tables cannot tell you whether a label is *right*. Four names,
printed month by month with the evidence behind each call
(`scripts/stage_examples.py`):

| name | date | label | MA | slope | ext % | range pos |
|---|---|---|---|---|---|---|
| **MAR** | 2025-11-28 | `3A_early_distribution` | **rising** | **+3.7** | **+12.8** | **1.00** |
| **MAR** | 2025-12-31 | `3A_early_distribution` | **rising** | +2.7 | **+14.5** | **1.00** |
| **MNST** | 2025-09-30 | `3A_early_distribution` | rising | +3.8 | +7.0 | 1.00 |
| **IBKR** | 2025-11-28 | `3A_early_distribution` | rising | **+7.4** | +6.2 | 0.84 |

A stock at **1.00 of its range** — new highs — sitting **14.5 % above a rising
30-week MA**, labelled early distribution. There is no reading of the book that
supports that; it is stage 2.

EQIX is the control and it is right: flat-to-falling MA, price below it, range
position 0.13-0.58, stage 3 throughout. The classifier gets a real top correct.

**So the RS fix reached a real branch but not the main one.** Rising-MA stage 3
fell only from 54.7 % to **50.1 %** — 26,126 classifications remain. The bulk
comes from the branch I identified and deliberately left alone for minimality:
`_detect_main_stage` returns stage 3 the moment price is inside a range and
`stage_origin == "from_advance"`, **with no test of the MA at all**. I wrote here
that minimality had been the wrong call; the section below prices that branch and
shows minimality was right. What the named examples found was the branch, not a
defect in it.

**What the book actually licenses here.** Earlier I retracted this critique
because my "clearly rising" threshold of 2 % was invented. That retraction stands
for the threshold and not for the direction: the book starts a top when the MA
*loses its upward slope and flattens*, and the classifier already owns a
non-invented boundary for that — `flat_slope_threshold_pct = 1.0`, which is what
`ma_direction` is derived from. Requiring `ma_direction != "rising"` before stage
3 uses the project's own definition rather than one of mine.

That is a larger change than the approved plan covers, so it is written down
here as the next candidate rather than made.

### The next candidate, priced and rejected — 2026-07-27

The candidate above was sized on the existing cache before being built, over
2016+, w3–w6, 165,538 stage records across 120 dates. It is **not going in.**

The door is wide. Of 56,202 stage 3 classifications, the `inside_range` +
`from_advance` branch supplies 38,246, and 46.1 % of those have a rising MA.
Requiring `ma_direction != "rising"` there moves **14,766 classifications across
1,478 distinct names** — 26 % of every stage 3 label the screener produces.

They are not stage 2. Excess over the same-day universe:

| bucket | n | names | 1m | 3m | 6m |
|---|---|---|---|---|---|
| stage 3 → would become stage 2 | 14,766 | 1,478 | −0.24 | −0.39 | −0.66 |
| stage 3 that would stay | 41,436 | 2,134 | −0.17 | −0.43 | −1.14 |
| stage 2 today | 41,983 | 2,218 | **+0.37** | **+1.17** | **+2.10** |
| stage 2 after the change | 56,749 | 2,238 | +0.21 | +0.76 | +1.38 |

The movers earn what stage 3 earns, so folding them in costs **a third of stage
2's edge** — 1.17 → 0.76 at 3m, 2.10 → 1.38 at 6m — on the one bucket that has
ever held a holdout. Both time blocks agree (3m: −0.48 early, +0.01 late); no
slice by extension or slope rescues it.

**So MAR is a misfiled individual, not a broken branch.** Four names read off a
chart said the branch was wrong; 1,478 names say the branch is right on average.
The named examples were still worth running — they are what found the branch —
but an eye-check on four names does not generalise to a rule, and this is the
second time in this project that a change which looked obviously correct was
negative when priced.

**One thing did survive, pre-registered.** Before running the slice I wrote down
the test: if MAR is misfiled because it sits pinned at the top of its range above
a rising MA, position in the range must separate the bucket monotonically *in
both blocks*. It does — 3m by `range_pos`: −2.46 (n=37), −1.10, −0.60, −0.12.
And the same slice on stage 3 records **without** the rising MA runs the other
way: −0.93, −0.19, −0.11, **−0.73**, with the top bin worst at 6m (−1.98).

High in the range is bearish for a top whose MA has rolled over, and neutral for
one whose MA is still rising. That is a real interaction and it is opposite-
signed, but the best it buys is **neutral, not stage 2** (−0.12 at 3m). It is
therefore a quality/bias distinction, never a stage one — which is exactly where
the project's own rule already puts structure and RS. Left as a measurement, not
yet wired in: it was found on the same data it would be tuned on, and the two
changes that died here both died that way.

### Step 5: the split RS rule, measured — 2026-07-27

The plan pre-committed the test and the retraction: stage 2's excess had to rise
above +1.17 at 3m and +2.10 at 6m, or change 3b came out. Measured on a fresh
`--stages-only` pass (757 s, 196,859 records), joined to the original full pass
on the 165,528 `(ticker, date)` pairs both produced:

| bucket | n before | n after | 3m before | 3m after | 6m before | 6m after |
|---|---|---|---|---|---|---|
| stage 2 | 41,982 | 43,934 | +1.17 | **+1.18** | +2.10 | **+2.23** |
| stage 3 | 56,196 | 53,983 | −0.42 | −0.47 | −1.01 | −1.20 |
| stage 4 | 29,088 | 29,077 | −0.47 | −0.47 | −0.75 | −0.74 |
| 2B_healthy_advance | 14,675 | 16,523 | +0.75 | +0.81 | +1.24 | **+1.59** |
| 3A_early_distribution | 24,201 | 22,741 | −0.51 | −0.61 | −0.66 | −1.06 |

**It clears the bar, and the 3m margin is not worth defending.** +0.01 at 3m is
noise, and it does not hold in both blocks (+0.05 early, −0.08 late). The real
result is at 6m (+0.13) and in the separation between the bucket you buy and the
bucket you avoid: **1.59 → 1.65 at 3m and 3.11 → 3.43 at 6m**. The split rule
also moves less than half as many names as the version it replaced — 2,343
against 5,263.

**The movers are the ones the rule predicts.** Decomposed, `trend / ambiguous`
is gone entirely and `trend / from_decline` survives at 1,947 pairs over 880
names, now +1.97 / +6.42 at 3m/6m and positive in both blocks. 2,208 movers sit
in the two intended groups against 2,201 predicted from the code alone; the
remaining 135 are drift from the nightly refresh, which grew the scanned
universe from 2,438 tickers to 5,382.

**A measurement bug found while doing this, worth keeping in mind.** The
comparison script merged both caches' baselines, letting the second one win.
Because the baseline is the mean forward return of every liquid name on a date,
a larger universe moves it — and stage 2's *before* column read +1.17 in one run
and +1.91 in the next from identical input files. Deltas were unaffected;
absolute levels were not comparable to anything measured earlier. The before
cache now defines the yardstick and the script prints a warning when the two
universes differ by more than 10% on any date. Any figure in this document from
a before/after run predating 2026-07-27 23:20 should be read as a delta only.

### Structure: the label says "breakout" and means "35-week high" — 2026-07-27

The method rests on two events: price clearing the top of a base that has been
tested repeatedly, and price losing the floor of one. The MA confirms; the base
is the trigger. So the audit asks whether there is a tested base behind each
label at all, counted as `support_touches + resistance_touches > 0`:

| stage | with a base | no base | % with |
|---|---|---|---|
| 1 | 33,185 | 9,383 | 78.0% |
| 2 | 1,302 | 48,836 | **2.6%** |
| 3 | 42,770 | 14,892 | 74.2% |
| 4 | 1,218 | 45,273 | **2.6%** |

Most of that gap is not a defect. Stages 1 and 3 *are* the range branches, and a
stock in a sustained advance has left its base behind — having no range is the
correct reading of it. The finding is narrower and sharper:

**Of 7,318 `2A_fresh_breakout` labels, 6,553 — 89.5% — cleared no tested
resistance.** A fresh breakout is the one moment a base must be visible, and
nine times in ten there is none. The cause is the fallback in
`_detect_main_stage`: when `_best_range` finds nothing, `broke_resistance` takes
over, and that is `max(close over 35 weeks, excluding the last 5)` — a rolling
high. The fallback then **hardcodes the state string** `"breaking_out"`.

Measured directly: of 19,479 records labelled `stage_range_state ==
"breaking_out"`, **18,177 (93.3%) have no tested base**. The mirror image is
exact — of 1,218 labelled `"breaking_down"`, **0% lack one**, because breakdowns
only ever come from the real range branch.

So the field does not mean what its name says, and the asymmetry means a reader
comparing breakouts to breakdowns is comparing two different kinds of evidence.

**And the faithful version does not pay.** This confirms on a fresh pass, with
time blocks, what was measured once before:

| group | n | 1m | 3m | 6m | 3m early | 3m late |
|---|---|---|---|---|---|---|
| stage 2, tested base | 1,302 | +0.23 | +0.60 | +1.45 | −0.36 | +2.54 |
| stage 2, rolling high | 48,836 | +0.42 | **+1.23** | **+2.13** | +1.11 | +1.45 |
| 2A, cleared tested resistance | 765 | −0.18 | −0.40 | +0.04 | −1.65 | +2.13 |
| 2A, cleared rolling high | 6,553 | +0.03 | **+0.48** | **+0.66** | +0.55 | +0.48 |

The structured subsets are small (1,302 and 765) and flip sign between blocks,
so the honest statement is not "structure hurts" but **"the structured subset is
small, unstable, and shows no advantage"** — while the rolling-high group is
larger and steady in both blocks. Gating stage 2 on a tested base stays off the
table; that is now two independent measurements agreeing.

**What follows is a naming fix, not a scoring one.** Returns say leave the
behaviour alone. Honesty says a screener must not tell someone a stock "broke
out of a base" when it made a 35-week high and no base was ever found. Those are
separable, and only the second is worth doing: carry the distinction in the
record so the UI can say which one it saw. Not built yet.

### M&A names were riding tightness to the top — fixed 2026-07-28

A stock with an agreed buyout stops moving. Its daily range collapses, so
`range_contraction_10_50` collapses, so **tightness scores 100** — and since the
report started ranking by `rs_quality`, those names surfaced near the top while
being dead money until the deal closes.

A filter for this already existed and **had never once fired**: over 2,124
candidates it produced 4 `medium` and **0 `high`**, and only `high` excludes.
Five reasons, each measured rather than assumed:

1. `_has_flat_cap` required volume to have **dried up** below half its baseline.
   Merger arbitrage does the opposite — 0.98x, 1.66x, 2.21x on the three
   clearest pins. The most diagnostic signal available, price inside a 2% band
   on every one of the last 20 days, was being vetoed by the crowd that shows up
   *because* of the deal.
2. The gap search covered only bars 80–20 back, a window a pending deal outgrows
   in about four months. Deals take 6–12.
3. `_has_range_collapse` compares ATR now against ATR 60 bars ago. Pinned for
   months, a stock's own past is pinned too, so the ratio normalises to ~1.
4. `high` required `gap_then_flat` **and** something else — the first goes blind,
   the second was vetoed. Hence 0 of 2,124.
5. `detect_m_and_a_from_news` and `combine_signals` were **dead code**, never
   called from anywhere.

**What separates a pin from an honest tight base.** No single condition works;
three together separated cleanly:

| | corr SPY | daily range % | in ±3% band | 60d return |
|---|---|---|---|---|
| CPRX | 0.03 | 0.99 | 88% | +13.8 |
| TBPH | −0.15 | 1.69 | 85% | +1.1 |
| CRNX | −0.08 | 3.75 | 28% | **+118.1** |
| controls (8) | 0.12–0.57 | 6.9–12.6 | 0–15% | — |

CRNX is why all three must hold: it is uncorrelated because it doubled, not
because it stopped trading.

**Price alone can no longer exclude anything.** Widening the gap window
immediately pushed a mortgage REIT and an industrial to `high` on price alone —
the old rule was not correct, it was *inert*, and widening exposed it. A pinned
price is indistinguishable from a dormant one: the pin test fires on 36 names,
of which **27 are simply low-volatility** utilities, REITs and big pharma that
belong in the screen. So price now tops out at `medium`, and only a recent
headline about *this company being bought* reaches `high`.

**The news layer needed three guards, each added after it convicted something.**
yfinance nests under `content`, so the flat key read nothing at all. Roughly half
the raw keyword hits were the company **doing the buying** — "DigitalBridge to
Acquire ArcLight", "Global Net Lease Buys Modiv" — so a single acquirer phrase
now vetoes the ticker. And a keyword must sit near the company's name, not
merely somewhere in a round-up that lists it. Also: `acquir` does **not** match
`acquisition` (the word is spelled acquis-), which alone was letting a $55bn
take-private through.

**Result on the same 2,124 candidates:** 36 pinned → 36 news reads → **9
excluded**, every one verified against its headlines — AVB, CPRX, EA, EQR, PEN,
TALK, TBPH, TWO, TXNM. CPRX was ranked #2. Tightness is also zeroed for any
pinned name, so one that news does not confirm stays visible but stops being
carried up by a number that means something different for it than for everything
around it.

**Known miss, stated rather than hidden:** ACA is being acquired by CRH in an
$8.5bn all-cash deal and is **not** excluded — its price has not converged yet
(28% in band, 2.38% daily range), so the pin does not fire and the news gate is
never reached. Loosening the pin to catch it would pull in the 27 low-volatility
names the pin currently spares. Left as-is deliberately.

### The book's breakout conditions, held out — 2026-07-27

Weinstein names four things that make a breakout trustworthy (pp. 104, 128): a
completed base cleared on **volume of at least 2x**, **no nearby overhead
resistance**, and **RS turning positive**. None had ever been tested here. All
four now have been, on `2A_fresh_breakout`, scored as 3-month excess against
every liquid name on the same date.

**Tested base — measured, and it hurts.** Breakouts clearing a base with ≥2
touches: **−0.71**. Those clearing none: **+0.02** (2016+). Tightening stage 2
to require real structure would have made it worse. This is the single most
counter-intuitive result in the study and it is why the gate was never added.

**RS — already satisfied, so it cannot filter.** RS 3m > 0 scores −0.03 against
−0.70 for RS ≤ 0, which reads as +0.66. But **96.7 % of breakouts already have
positive RS**, so the gate excludes 3.3 % of names, and stacked on volume it adds
0.06. A number that passes a threshold while filtering nothing is not a rule.

Worth keeping for scoring rather than staging: the **middle** RS band beats the
strongest one — rating 40-69 at **+0.46**, rating ≥70 at **−0.17**. The most
extended names at breakout do worst, which is the book's own warning.

**Overhead supply — nothing, in either form.** Clear sky over nearby resistance
is worth **−0.09**, and the mass of five years' trade sitting above shows no
pattern. Both measures were built (`scripts/enrich_overhead.py`, 201,304 rows,
100 % coverage) precisely so the answer would not be a guess.

**Volume — and this is the one that mattered.** On the full 2016+ window it
looked like the one condition that worked: **+0.58 with volume, −0.18 without**.
Split by time, it disappears:

| | tune 2016-2022 | held out 2023-2025 |
|---|---|---|
| volume ≥ 2x | **+1.36** (n=704) | **−0.71** (n=425) |
| volume ≥ 2x **and** clear sky | **+2.11**, median +1.09 | **−0.44** |

The aggregate +0.58 was the average of a strong earlier block and a negative
later one. **The combination that looked like the best cell in the whole study —
+2.11 excess on a positive median — is the earlier block talking.**

**So: not one of the four conditions survives an honest holdout on this data.**
That is a thin result, and it is worth more than four rules of which three do not
work. It also cost nothing to find, because the caches were already on disk.

The measurement's own limits, stated rather than buried: 36 held-out monthly
dates with overlapping 3-month windows is nearer a dozen independent quarters,
and the cells are small (n=425 for volume, 174 for the combination). This is
"no evidence it works out of sample", not "proof it cannot".

### Stage conformance audit, 2026-07-27 — stages 2 and 4 are right, 1 and 3 are not

Everything before this asked whether a stage *earns*. This asks whether the
label means what Weinstein says it means, checking all 269,885 classifications
against conditions taken from the book itself (`scripts/stage_conformance.py`).

| stage | condition | holds |
|---|---|---|
| 2 | MA rising or flat, never falling | **99.9 %** |
| 2 | price above the MA | **100.0 %** |
| 4 | MA falling or flat, never rising | **99.7 %** |
| 4 | price below the MA | 80.4 % |
| **3** | **MA not clearly rising** | **66.5 %** |
| 3 | reached from an advance | 68.7 % |
| 3 | high in the multi-year range | 72.0 % |
| **1** | **low in the multi-year range** | **44.1 %** |
| 1 | reached from a decline | 86.8 % |

**The trends are clean and the transitions are not** — which is exactly where the
book says the difficulty lies, and exactly what this project already believed
about itself without ever checking.

**Stage 3 is the serious one.** It holds **34.0 % of the universe**, and **54.7 %
of it sits on a rising 30-week MA** — 50,260 classifications. The book is
unambiguous: a stage 3 top begins when the MA *loses its upward slope and starts
to flatten*, and price then tiptoes below and above it. A clearly rising MA is
never a top.

The substage detail says the same thing more sharply:

| substage | n | median slope | % rising MA | median range position |
|---|---|---|---|---|
| **3A_early_distribution** | 41,943 | **+2.12 %** | **84.1 %** | 0.87 |
| 3B_confirmed_distribution | 49,875 | +0.24 % | 30.1 % | 0.53 |
| **1C_pre_breakout** | 26,208 | **+2.54 %** | **76.9 %** | **0.90** |
| 1B_mature_base | 33,053 | −0.67 % | 22.3 % | 0.36 |
| 2C_extended_advance | 32,697 | +6.12 % | 99.2 % | 0.95 |

`3A_early_distribution` is a name in an advance near its highs on a rising MA.
That is stage 2. `1C_pre_breakout` sits at 0.90 of its range on a rising MA,
which is not a base by any reading.

**The cause is in the routing, not the thresholds.** `_detect_main_stage`
returns stage 3 as soon as price is inside a range and `stage_origin ==
"from_advance"`, with **no test of the MA slope at all**. And where the origin is
ambiguous, stage 3 is selected by `mansfield_sign > 0` — relative strength
choosing the stage, which this project's own rule says it must never do.

**The breakout volume rule is measured and then ignored.** All 11,539
`2A_fresh_breakout` records carry a `breakout_volume_ratio`; the median is
**1.40×** and only **17.1 %** reach the 2× floor the book names. The number is
computed and never gates anything except one narrow recovery path.

**This costs measured performance rather than merely being untidy.** Real stage 2
names are being labelled `3A` and `1C`, so the stage 2 edge reported above is
diluted by having its best members filed elsewhere — and `3A`'s −0.33
out-of-sample is a blend of tops and misfiled advances. Correcting the routing
should *raise* stage 2's numbers, which is a prediction this audit makes and the
next run can check.

### 2016+ holdout, 2026-07-27 — the first thing that has ever passed

Tune on 84 dates 2016-01-29 → 2022-12-30 (104,700 signals), hold out 36 dates
2023-01-31 → 2025-12-31 (60,838). Same strict test as before: the in-sample
winner, unchanged, scored on dates it never saw.

| grid | in-sample | on dates it never saw | verdict |
|---|---|---|---|
| **focus** | **`candidate`, +0.81** | **+2.96** (360 positions) | **HOLDS** |
| accumulation | `insufficient_edge`, −0.155 | −2.31 | no candidate |
| guppy | `insufficient_edge`, −0.435 | −0.395 | no candidate |

The winner is the **`rs_quality` blend** — `score 0.35 / rs_rating 0.30 /
setup_quality 0.25 / actionability 0.10` — taken as a **top-10 monthly**
portfolio:

| horizon | mean | excess vs baseline | win |
|---|---|---|---|
| 1m | +2.07 % | +1.10 | 58.3 % |
| 3m | +5.74 % | **+1.96** | 69.4 % |
| 6m | +12.43 % | **+3.96** | 75.0 % |

On the full 2005-2025 range this same blend was `insufficient_edge` at −0.185
and the only candidate was accumulation, which failed at −1.845. Dropping the
decade the data cannot describe reverses the verdict.

**Two caveats, and neither is small.** The 36 held-out dates carry overlapping
3-month windows, so the effective independent sample is nearer a dozen quarters
than 36 — encouraging, not established. And the 2016 cut-off was chosen after
seeing the yearly decile table; the survivorship measurement supports it
independently, but the year itself was not picked blind.

**Setups reshuffle on 2016+.** Positive in both blocks: `crash_base_stage1`
(+0.94 / **+1.30**, n≈7,000 each) and `minervini` (+0.02 / +0.77). In pass A,
`crash_base_stage1` was the *worst* setup on the board at −1.21.

**`actionable_now` still does not beat the baseline** — −0.28 in both blocks. The
bucket the app points at does not work; the *ranking* does.

### Weinstein stage, out-of-sample, 2026-07-27 — stage 2 is the whole story

Now that the report builds the stage breakdown, 3-month excess vs the same-date
baseline:

| substage | IS n | IS | OOS n | OOS |
|---|---|---|---|---|
| **2C_extended_advance** | 13,642 | **+1.34** | 6,647 | **+3.05** |
| **2B_healthy_advance** | 9,192 | **+0.68** | 5,483 | **+0.85** |
| 4B_decline | 11,616 | −0.47 | 6,295 | +0.08 |
| 3A_early_distribution | 17,253 | −0.59 | 6,950 | −0.33 |
| 2A_fresh_breakout | 4,519 | +0.12 | 2,500 | −0.37 |
| 3B_confirmed_distribution | 20,920 | −0.18 | 11,079 | −0.67 |
| 1C_pre_breakout | 7,551 | −0.06 | 5,803 | −0.69 |
| 1A_early_base | 3,117 | −0.19 | 2,449 | −0.89 |
| 4C_weak_rally | 6,473 | −0.22 | 3,856 | −1.31 |
| **1B_mature_base** | 9,824 | **−1.03** | 9,519 | **−2.35** |
| **4A_fresh_breakdown** | 593 | −2.26 | 257 | **−4.20** |

**Only the stage 2 substages are positive in both blocks**, and they are the two
with real advance behind them rather than a fresh breakout. That is Weinstein as
written, holding on data the grids never saw.

The reliable losers are `1B_mature_base` — a base going nowhere, and a large
sample at −1.03 / −2.35 — and `4A_fresh_breakdown`.

**And the stage does not merely restate the score.** `4B_decline` is roughly flat
unconditionally (−0.47 / +0.08), but *within* the bottom focus-score decile it
is −1.54. The two carry different information, so the score is doing work beyond
the stage label and the bottom decile is not circular.

### What this changes about the app

The first product changes in this project with held-out evidence behind them:

1. **Rank by the `rs_quality` blend and surface a top-10.** Validated
   out-of-sample; the current headline does not have that support.
2. **Favour stage 2B/2C.** The only substages positive in both blocks.
3. **Flag `1B_mature_base` and `4A_fresh_breakdown` as avoid.** Consistently
   negative, and `1B` has the sample to mean it.
4. **Stop treating `actionable_now` as the headline bucket.** It is −0.28 in
   both blocks; it is a state, not an edge.

### Survivorship, measured 2026-07-27 — the early sample is not a market

This was a caveat in every table above. It is now a number, and it is worse than
the caveat suggested.

| year | tickers with bars in the store | of those, in today's scan universe | survivor share |
|---|---|---|---|
| 2005 | 2,196 | 1,968 | **89.6 %** |
| 2010 | 2,978 | 2,311 | 77.6 % |
| 2015 | 4,108 | 2,951 | 71.8 % |
| 2020 | 6,131 | 3,946 | 64.4 % |
| 2025 | 10,776 | 5,614 | **52.1 %** |

The store holds 13,294 securities, 5,975 of them in the scan universe, so
delisted and illiquid names *are* kept — that part is not the problem. The
problem is what existed to be kept: **the store knows 2,196 tickers trading in
2005, against a real US market of well over 5,000.** Roughly nine in ten of the
names the backtest can see in 2005 are companies still liquid twenty years
later. A 2005 "edge" measured on that is largely a measurement of survival.

**Two independent lines now point at the same cut-off**, which is worth more
than either alone:

* *empirical* — the focus score's top-minus-bottom decile spread is positive in
  9 of 10 years from 2016 (median **+1.47**) and in 4 of 11 years before it
  (median **−0.52**).
* *structural* — before 2016 the sample covers under half of today's universe
  and is over 70 % survivors.

The conclusion is not "the scoring improved in 2016". It is that **pre-2016 is
not evidence either way**, and every verdict above that leaned on it — including
"nothing beats the baseline" — was mostly measuring a decade the data cannot
describe. `recalibrate.py --from-date` exists to stop that.

### Does the score rank at all? 2026-07-27

The bucket question ("does `actionable_now` beat the baseline") and the ranking
question ("does a higher score mean a better outcome") are different, and only
the second says whether the scoring carries information. A screener is read from
the top down.

Focus-score deciles, formed within each rebalance date, 3-month excess vs the
same-date all-liquid baseline:

| block | D1 | D10 | D1 − D10 | monotone steps |
|---|---|---|---|---|
| in-sample 2005-2019 | −0.30 | −0.15 | **−0.15** | 3/9 |
| out-of-sample 2019-2025 | +0.42 | −2.02 | **+2.44** | 7/9 |

The leaderboard the app actually shows moves the same way: top-10 is **−0.75**
in-sample and **+1.41** out-of-sample.

**And the information sits at the bottom, not the top.** Over 2017-2025 the top
decile averages **+0.43** excess while the bottom decile averages **−1.48**. The
score is far better at identifying what to avoid than what to buy — which the
app currently does nothing with.

Regime state explains none of it: `confirmed_uptrend`, `correction` and
`under_pressure` all sit between −0.00 and −0.36 in-sample and −0.10 and −0.35
out-of-sample.

### Exit rules, 2026-07-27 — the hypothesis was mine, and it was wrong

The holdout showed medians far below means, and I proposed exit rules because I
thought a fixed hold with no stop was hiding the edge. All 269,885 signals, all
251 dates, 2005-2025, every rule replayed over the same stored close paths:

| rule | mean | median | stdev | win % | mean/stdev |
|---|---|---|---|---|---|
| **hold to horizon** | **+3.06** | **+2.63** | 19.52 | **57.6** | **0.157** |
| stop 10% | +2.03 | −0.61 | 16.99 | 49.0 | 0.119 |
| trail 15% | +2.06 | +0.50 | 16.13 | 51.3 | 0.127 |
| stop 8% + trail 20% | +1.77 | −3.24 | 15.50 | 45.2 | 0.114 |

**Holding wins on mean, on median, on win rate — and on return per unit of
volatility.** Stops do buy real volatility reduction, 19.52 down to 15.50, and
it is not enough: mean/stdev falls from 0.157 to 0.114. The result holds for
**every one of the twelve setups and every actionability bucket**, without a
single exception, which is not what a marginal effect looks like.

The mechanism is visible in the medians: a 10% stop takes the median signal from
+2.63 to −0.61. Names dip through the stop and recover inside the window, and
the rule books the loss.

**Which also settles what the negative medians in the holdout were.** They were
in *excess vs baseline*, not in raw return — raw returns are healthy, median
+2.63. So the shape is: the typical signal underperforms the typical liquid
name, while a few large winners drag the mean excess back to about zero. An exit
rule does not touch that, and these numbers say it makes it worse.

**What this does not say.** The measurement exits to cash and never re-enters, so
it prices "stop out and sit" rather than "stop out and rotate into the next
signal" — a real book redeploys that capital. Stops are close-based, with no
intraday touch. And per-position volatility is not portfolio drawdown. The
finding is specific and worth having anyway: inside the framework this backtest
actually measures, cutting losers costs more than it saves.

### Superseded: the pre-pool cost estimate, 2026-07-26

The three-arm backtest as written is not an overnight job. **Every rebalance
date costs a full scan**: 862.6 s measured on `reports/2026-07-24 (1)`. SPY in
the store runs 2005-02-25 → 2026-07-24, which gives:

| cadence | last 10y | full history |
|---|---|---|
| monthly | 121 dates | 258 |
| quarterly | 41 | 87 |

So three arms at monthly = 121 + 121 + 258 = 500 dates ≈ **120 hours**.
Quarterly = 41 + 41 + 87 = 169 dates ≈ **41 hours**. A direct two-date probe
was killed after 40 minutes — already past the 29 the scan cost implies — so
treat those as floors.

**The threads are worse than useless.** The old note said four workers deliver
about one core. Measured, 300 tickers, same store, same universe:

| workers | `local-only` | `local-first-yfinance` (what the nightly runs) |
|---|---|---|
| 1 | **124.5 s** | 179.8 s |
| 2 | — | 175.0 s |
| 4 | **139.9 s** | 180.9 s |

Four threads are *slower* than one on the local path, and indistinguishable
from one in the nightly's own mode. There is no free win in retuning
`max_workers`; the work is CPU-bound pandas behind the GIL and is effectively
serial today. That is what makes a process pool worth the refactor rather than
merely attractive: on 4 cores the headroom is real, and it pays twice — the
nightly scan and every one of the backtest's rebalance dates.

The refactor is narrower than feared. `_process_one` touches only
`self.settings`, `self.market_store`, `self.sector_map`, `self.detectors`,
`self._stage_row` and `self._fetch_with_fallback`, and mutates no shared state
— the parent loop does all the accumulating. So each process can build its own
context from `settings` in a pool initializer.

Acceptance, using the check this project already trusts: same universe count,
same prefilter passed/failed, same RS cohort size, and all twelve setup trigger
counts identical to the unit — the evidence that the EMA and vectorisation work
preserved behaviour on real data.

### Stage 3 stops accepting a climbing MA, 2026-07-28 — one prediction wrong, one trigger fired

`_detect_main_stage` returned stage 3 the moment price sat `inside_range` from
an advance, with **no test of the MA slope at all**. That branch held 39,718 of
the 2016+ classifications and 28.6 % of them were on an MA climbing at more than
twice the flat band. Weinstein pp.36-37 is unambiguous — a top begins when the
MA *loses its upward slope* — so those were advances filed as tops.

`_is_rolling_over` now gates it: slope at or under
`flat_slope_threshold_pct × topping_max_slope_mult` (2.0) **and** not
steepening. Both readings were already in `_StageContext`; neither cost a new
computation. The multiple is not a fresh magic number, it is the boundary this
project had already written down for a rolling-over MA.

Measured on two `--stages-only` passes over the same 120 dates and the same
universe, joined on `(ticker, date)`: **14,554 pairs moved, 7.39 %.**

| pre-registered in the plan | outcome |
|---|---|
| **A** rising-MA share of stage 3 drops below 15 % | **failed** — 53.6 % → 37.9 % |
| **B** stage 3's 6m excess falls in both blocks (cleaner avoid) | **holds** — IS −0.38 → −0.48, OOS −0.37 → **−1.02** |
| **C** stage 2's OOS 6m must not fall, or revert | **fired** — 3.51 → 3.13 |

**A failed and the mistake was mine.** I predicted under 15 % without checking
where the *rest* of the rising-MA stage 3 comes from. Most of the remainder is
the split RS rule from `b341dbd`, which routes `rising + ambiguous + negative
Mansfield` to stage 3 and was measured to earn, plus the ambiguous-origin branch
this change deliberately leaves alone (1,183 records, IS −0.95 / OOS +0.71 — too
weak and too small to move on). The prediction was arithmetic I never did.

**C fired, and the rule was badly written — also mine.** "Stage 2's aggregate
must not fall" rejects adding *any* cohort weaker than stage 2's existing
+3.51, a bar **2B itself fails** at +1.95. It forbids admitting anything but the
very best names, which is not a guardrail, it is a ratchet.

What the trigger was actually protecting — the buckets the report promotes — is
untouched, and that is why the moved names got their own substage instead of
being folded into 2C:

| substage | IS 3m/6m | OOS 3m/6m | n |
|---|---|---|---|
| 2B_healthy_advance | +0.85 / +1.13 | +0.81 / +1.95 | unchanged |
| 2C_extended_advance | +1.46 / +2.02 | +2.35 / +5.25 | unchanged |
| **2D_advance_consolidation** (new) | −0.19 / −0.08 | +1.28 / +1.62 | 14,554 |

`2D` is roughly 2B-quality held out and flat in sample, so it is **not** in
`STAGE_FAVOURED` — that list means positive in both blocks. It earns a name, not
a promotion.

The user was shown the failed prediction and the fired trigger and chose to keep
the change: the book is unambiguous, guardrail B holds at the horizon they
named, and nothing is hidden or dropped from the report.

`slope_prior_pct` is now written into the stage record. The deceleration half of
the rule has never been measurable because nothing recorded it; the next pass
can price it. Worth knowing already: on all six named examples the MA *was*
decelerating (TTD 12.7 against 13.7 prior) and still far above the ceiling — so
deceleration alone would have caught none of them, and the ceiling is doing the
work.

### Pre-registration: the ranking grid, written 2026-07-28 before it was run

Today's exploration found that RS-heavy rankings beat the incumbent `rs_quality`
blend out-of-sample by a wide margin, and that the *stage-restricted* variant
(top-25 by RS inside 2B/2C) was the most stable thing measured. But that variant
was **chosen by looking**, not by a grid, and the user's instruction was
explicit: run the real grid first, decide after. This section is written and
committed **before** the grid runs, so the criteria cannot move afterwards.

**Search space** — 131 weight vectors over
`(score, rs_rating, setup_quality, actionability)` on a 0.1 lattice, crossed
with five stage restrictions (`none`, `stage 2`, `2B/2C`, `stages 1-2`,
`exclude STAGE_AVOID`) and four portfolio sizes (10, 15, 25, 50). **2,620
cells.**

**Data** — `w4/w5/w6`, 152,740 scored records, 108 monthly dates 2017-01-31 to
2025-12-31. Tune on dates ≤ 2022-12-31, hold out the rest. Excess is measured
against the same-date all-liquid baseline, as everywhere else here.

**Objective** — mean of the 3m and 6m excess, i.e. `_objective` unchanged. A
cell must hold positions on at least 80 % of its block's dates to be eligible.

**Decision rules, fixed now:**

1. **Primary.** The in-sample winner, unchanged, scored on the held-out dates.
   It is adopted only if it beats the incumbent `rs_quality` at K=10, which
   scores **+2.96** out-of-sample (**+1.96** at 3m, **+3.96** at 6m).
2. **Stability, reported either way.** The median held-out score of the ten best
   in-sample cells. A search this wide degrades at its argmax — already observed
   today, where pure RS went +13.07 in-sample to +6.18 out — so the median says
   whether the region is real or the winner was a lucky cell.
3. **Retraction.** If the primary fails, nothing changes and the incumbent
   stands. If the primary passes but the stability median is below the
   incumbent's +2.96, the result is reported as a single lucky cell and still
   does not ship.

**Known limitation, stated in advance.** These caches were written 2026-07-26,
before the classifier changes now in flight, so the stage-restricted arms read
substage labels that are about to move. Whatever this grid selects is therefore
**provisional** and must be re-run on the fresh 2016+ cache before it reaches
the product.

### The ranking grid, run 2026-07-28 — and it says drop the scoring from the ranking

Rules from the section above, unchanged. 2,620 cells, all eligible.

| | in-sample | held out | 3m | 6m |
|---|---|---|---|---|
| **winner: `rs_rating` alone, no stage restriction, K=10** | **+13.07** | **+6.18** | +1.39 | +10.98 |
| incumbent `rs_quality`, K=10 | +2.19 | +2.96 | +1.96 | +3.96 |
| stability: median of the ten best in-sample cells | — | **+5.96** | | |

**Rule 1 passes** (+6.18 against +2.96) and **rule 3 passes** (+5.96 against
+2.96). The ten best in-sample cells land between +5.46 and +8.77 held out —
every one of them above the incumbent — so this is a region, not a lucky cell.

**Three things this says that I did not expect, and one I had wrong.**

*I had it wrong.* Before the grid I proposed top-25 by RS **inside 2B/2C** as
the pick, on the grounds that it looked steadiest and is Weinstein's own rule.
The grid does not support it: `stage2` and `2B/2C` score **+5.65** held out
against **+6.18** for no restriction at all. The stage filter costs a little
rather than adding. The user's instruction to grid it first is the only reason
that did not ship on my reading of a table.

*The restriction is redundant, not wrong.* `none` and `no-avoid` are identical
to two decimals, because an RS-ranked top ten never contains a `1B`/`4A` name
anyway — the same thing the avoid-penalty measurement found from the other side.

*The gain is entirely at six months.* At 3m the incumbent is **better**, +1.96
against +1.39. At 6m it is +3.96 against +10.98. So this is not "a better
ranking" flatly; it is a ranking for someone holding a position for two quarters
rather than one — which is the horizon the user named.

**What is not established.** That the *score* is worthless — only that it does
not help *rank the top ten*. The score's measured strength has always been at
the bottom (bottom decile −1.48), and nothing here touches that.

**The pre-registered caveat does not bite.** The worry was that these caches
predate the classifier work, so stage-restricted arms read labels about to move.
The selected cell carries **no stage restriction**, and `rs_rating` is computed
from trailing price against the benchmark, so the classifier cannot change it.
The winner survives the fix by construction; the runner-up arms still need the
re-run.

Checked before believing any of it: `rs_rating` is a percentile of
`rs_score_6m`, taken from `enriched.loc[:date]` — strictly trailing, no
lookahead. And the names it picks are liquid and real (2025-01-31: QBTS, RGTI,
LUNR, RKLB, APP, KC, SRRK, CAPR, OPFI, HSAI), not a microcap artefact — though
they are plainly a high-beta momentum basket, which is a fact about what this
ranking *is*, not a defect in the measurement.

### The ADR collapse, held out — 2026-07-29. The rule I proposed fails; a narrower one passes

The user's hypothesis was that a takeover target stops moving, so the ratio of
its recent daily range to its own earlier range should fall through the floor.
On the run of 2026-07-28 that looked decisive — 0 of 500 healthy candidates
below 0.50 against 16 of 47 flagged names — and on that basis I proposed
`ratio < 0.50` as a standalone route to high confidence.

**That proposal is wrong, and one date is why it looked right.** Measured
point-in-time across 120 month-end dates, 2016-2025, over 198,086 ticker-dates
and 3,430 tickers that were liquid *on the date* by the universe filter's own
bar (`scripts/adr_collapse_validate.py`, read-only against a copy of the store):

| `ratio <` | fires | % of universe | sd of fwd 3m |
|---|---|---|---|
| 0.50 | 1,795 | **0.91 %** | **23.41** |
| 0.30 | 89 | 0.04 % | 14.02 |
| 0.20 | 44 | 0.02 % | 12.73 |
| 0.10 | 5 | 0.00 % | 1.79 |
| *(universe)* | 198,086 | 100 % | *24.0* |

Two things kill the 0.50 threshold. It fires on **0.91 %** of everything, not
0 %; and in 2020 alone it fires on **5.60 %** of the universe, which is a
volatility crush after March, not a wave of takeovers. The dispersion column
says the same thing more sharply: **23.41 against the universe's 24.0.** The
1,628 rows that trip 0.50 *without* also being pinned have a forward standard
deviation of **24.06** — they are, to two decimals, ordinary stocks.

**Why dispersion is the right column and not excess return.** A real target
converges on a contracted price, so its outcome is small *and low-variance*
because it is written in an agreement rather than argued in a market. A stock
merely having a quiet quarter keeps the full dispersion of an ordinary name. So
the test is not "did the flagged group underperform" but "did it stop behaving
like a stock".

**What the shipped pin already does, and where it fails.** `_has_price_pin`
(60 bars, ±3 % band, ADR < 2 %) selects 5.68 % of the universe at sd **11.66** —
it works. But it misses ACA, the $8.5bn all-cash deal that started this whole
thread, because ACA's 60-bar window *still contains the pre-announcement price*:
in-band 20.0 %, ADR-60 2.23. Its 20-bar range has already collapsed — 0.43 %
against 3.03 % prior, ratio 0.143. **The two tests catch different phases of the
same event**, which is why adding the ratio to the 60-bar pin (sd 12.46 at
`< 0.50`, no better than the pin alone) is not the answer either.

**The rule that passes is a 20-bar pin: an absolute floor *and* the ratio.**
Selection on in-sample dates only, objective = lowest forward-3m standard
deviation, floor of 10 firings and 5 distinct tickers:

| | n | tickers | sd fwd 3m | universe sd |
|---|---|---|---|---|
| **IS winner** `adr20 < 1.0 %` **and** `ratio < 0.25` | 19 | 9 | **6.34** | 22.9 |
| **applied unchanged to 2023-2025** | 32 | 14 | **8.15** | 25.8 |
| stability: median of the ten best IS cells, held out | — | — | **8.09** | |

All ten best cells land between 7.6 and 8.7 held out, so this is a region rather
than one lucky cell. Out-of-sample the flagged names return under **+4.3 %** at
the 90th percentile over three months — dead money, which is the complaint that
started this.

**The names are the strongest evidence in the whole measurement.** 43 firings
over ten years are only **18 distinct tickers**, and essentially every one is a
real announced deal or take-private: FOR (D.R. Horton 2017), UPBD (Vintage
2018, terminated), TXNM (Avangrid 2020 terminated, Blackstone 2025), SPWH (Great
Outdoors 2021, terminated), ROG (DuPont 2021, terminated), TSEM (Intel 2022),
CPRI (Tapestry 2023, blocked), CCRN, PRA, GTLS, EA, IMXI, HOLX, BHF, EXAS, SEMR,
CFLT, TASK — all 2025. Only MIR and CMBT are ambiguous.

**And it rejects what defeated the absolute-ADR approach.** The utilities that
put 27 of 36 pinned names into the screen fail the 0.75-1.0 % floor outright:
SO 1.79, O 1.58, ED 1.87. Their ratios are 1.11, 1.03 and 1.01 — no collapse at
all. ACA passes on both conditions.

**Three caveats, none of them small.**

1. **18 events, not 43.** GTLS appears five times, TXNM six. The effective
   sample is eighteen situations over ten years.
2. **The sign of the excess return does not hold; the dispersion does.** IS is
   **+2.21** at 3m and OOS is **−4.83**, because the in-sample block is full of
   deals that *broke* — UPBD, ROG, TXNM/Avangrid all terminated, and the stock
   popped. So the claim this rule supports is "the outcome here is contractual,
   not technical", **not** "this name will fall". That is enough to justify
   taking it out of a stage-analysis screen, and it is not a short signal.
3. **The grid bounds were set after an exploratory pass.** The winner was chosen
   on in-sample dates only, which is the strict test, but the ranges searched
   were not picked blind. The ten-cell stability median is the mitigation.

**A deal older than ~150 bars still defeats this**, exactly as it defeats every
other detector here, because the comparison window is its own recent past.

**The "before" number, computed on the run of 2026-07-28 while the code change
was still blocked.** Applying the held-out thresholds offline to all 2,125 rows
of that run (2,113 candidates + 12 excluded), `short_pin` fires 13 times:

| | tickers |
|---|---|
| already excluded, independently confirmed | GBTG, RAMP, TALK, TBPH, TWO |
| **new exclusions** | **ACA, AES, APGE, AVNS, OGN, PAYO, SLP, TECH** |

**Every one of the eight already carries `m_and_a_medium_confidence`.** The
change is therefore `medium → high` on eight names and nothing else — it does
not promote a single name the pipeline currently considers clean. That is the
property to re-check after the code lands, because it is what bounds the blast
radius, and it is an observation about today's run rather than a guarantee.

The eight are the top of the medium group by score — APGE 83.0, ACA 82.9,
PAYO 77.1, TECH 77.0 — which is the same complaint that started the M&A work:
the screen was leading with dead money. AVNS is corroborated independently: its
last bar is 2026-07-24 and it sits in the nightly's deferred-ticker list with a
"possibly delisted" error, which is what a closed deal looks like from the data
side. GTLS, PRA and CPRX are in that same deferred list, and all three are on
the historical list above.

This offline computation is also the implementation check: once `_has_short_pin`
exists, a rerun must reproduce exactly these 13 names. A different set means the
code and the measurement do not agree, and the measurement is the one that was
held out.

**Landed 2026-07-29, and the check passes exactly.** Running the real
`detect_m_and_a_from_price` over 848,337 bars for all 2,125 tickers of that run:
13 firings, **no name missing and no name extra**. All 13 reach `high`.

A third line of evidence fell out of the detail strings, and it was not looked
for. **Every one of the 13 also carries `gap_then_flat`**, with gaps of 13.7 %
to 69.5 % — APGE 46.7 %, AVNS 69.5 %, GBTG 57.5 %. So each is literally "gapped
hard, then stopped moving", which is the announcement signature written in two
independent detectors that were built at different times from different
evidence. `gap_then_flat` alone could not be trusted with an exclusion — it also
fires on a biotech that had one 10 % day and then a quiet month — but its
agreement here is worth recording.

`combine_signals` needed no change: it only ever raises a reading, so a
price-side `high` survives it. That matters for ACA specifically, whose deal
headline is months old and outside the 400-day news window — the price layer now
excludes it without needing news at all.

One existing test changed meaning rather than being made to pass.
`test_accumulation_excludes_ma_flatline` asserted that its fixture stops at
`m_and_a_medium`, on the stated reasoning that price alone cannot separate a
locked deal from a utility in a 1 % band. But that fixture gaps 7.0 → 9.0
(**+28.6 %**) and then sits for 45 bars at a 0.4 % range against 3.0 % before —
ratio **0.13**, within a hair of ACA's 0.143. It is a takeover, and it now
excludes. The reasoning the old comment protected is real, so it became its own
test with a fixture that actually represents it: a permanently quiet stock,
1.8 % range from start to finish, which must not be touched.

### One risk vocabulary, and the duplicate flags were worse than duplicates — 2026-07-29

`risk_level` (`none | elevated | excluded`) and `risk_reasons` are now derived
once in `scoring/risk.py` and carried on `Candidate`, so the UI, the markdown
report and Telegram cannot drift apart on what "risky" means.

**Why not `Flag.severity`.** It is the obvious filter and it cannot carry the
meaning: 1,245 of a run's flags are `warning` and almost all are ordinary
commentary — `glb:extended_*` 291, `stage4_short_context_not_standalone` 333.
The field defaults to `"warning"` in the model, so it marks "not silent", not
"risky", and filtering the screen on it would hide half the screen.

**The 528 duplicates, measured.** Six detectors each ran their own
`detect_m_and_a_from_price` and restated the answer as a top-level
`<setup>:m_and_a_medium` flag. On the run of 2026-07-28 that is **528 flags,
16.5 % of every flag emitted**, so a single cause looked like six.

**And then the interesting part, which came out of a failing test.** Collapsing
them looked like it would lose information, because the scorer's escalation loop
reads `disqualifiers` while all six detectors write `m_and_a_medium` to
`warning_flags` — a branch that has never once fired. The obvious fix was to
escalate from `warning_flags` too. **That fix is wrong, and the data says so:**

40 candidates carried a per-setup `m_and_a_medium` with **no** central verdict —
AEE, AVA, CNP, DUK (utilities), BCAT, CLM, CRF, DSL, ECAT (closed-end funds),
CIM, DX (mortgage REITs). Escalating would have hidden all forty.

The cause is a real asymmetry, not noise. The orchestrator calls
`detect_m_and_a_from_price(..., spy_returns=benchmark_close.pct_change())`; the
detectors call it **without a benchmark**, and `_has_price_pin` drops its
correlation condition when the benchmark is missing rather than failing it. So
the detectors' verdict is computed with strictly less information, and it
systematically flags exactly the low-volatility, market-correlated names the
correlation condition exists to protect.

So the per-setup flags are not duplicates of the central verdict — they are a
**worse** verdict, and dropping them is more right than it first appeared. The
unreachable branch stays unreachable, now with the reason written next to it.
Which setups saw what is still recoverable from `SetupSummary.warning_flags`.

**Also removed:** `assess()` used to take `data_quality_issues`. That field is
declared on `Candidate` and **nothing has ever written to it**, so the branch had
never run on a real input — and it stringified whole `Flag` models instead of
reading their codes, so its first real input would have been its first test.

612 unit tests green; ruff unchanged (the one finding in `scorer.py` is at HEAD,
in a tightness calculation, untouched).

### Known work that is ready when wanted

Measured, not speculation:
* `ema()` is still the single largest profile entry, 12.8 s of 42.3 s.
* The parquet cache is still read and written every run — 436 MB, redundant
  with DuckDB — and can retire once 2b no longer needs the parquet arm.
* The `tail(min(N, len))` fabrication was fixed in the stage classifier's range
  windows; the rest of the pipeline has never been audited for the same shape.
* Criterion 17: the screener still filters the nightly artifact rather than
  querying the live store.

## Explicitly after this, not during

Setup-recognition quality — retuning thresholds, adding or removing detectors,
tuning the scorer, judging which setups actually carry edge. The user's own
sequencing, 2026-07-25: *"Nakon što imamo super app koji dobro skenira i bekend
i frontend rade kako spada + pouzdan workflow, možemo raditi na kvaliteti
prepoznavanja setupa."*

The reason this ordering is right and not just a preference: tuning a detector
against a pipeline that silently drops bars, fabricates long-horizon windows or
half-finishes its data refresh measures the bugs, not the setup. Item 8 is the
bridge — the three-arm backtest is what makes the later tuning evidence-based
rather than a second round of guessing.

## Measured state, 2026-07-25

Store: ~27.15 M bars, 1962-01-02 → 2026-07-24, 100 % `split_only`,
`marketdata verify` green.

**Nightly, stopwatch, eligible universe of 2,438: 15.05 min** — refresh 23.4 s,
verify 16.1 s, readiness 5.3 s, liquidity 7.7 s, scan 850.7 s. Started the day
at 40.4 min. Acceptance criteria 1, 5 and 6 are met and measured; criterion 3
(seven consecutive unattended nights) is by definition not something a single
day can close.

Nightly, replayed on the rebuilt store (eligible universe, 2,444 tickers):

| Step | Time | Note |
|---|---|---|
| `marketdata refresh --mode auto` | 1002 s | budget-capped, only 830 of 5,877 tickers |
| `marketdata verify` | 11 s | |
| `marketdata readiness` | 4.5 s | |
| `universe liquidity-refresh` | 4.9 s | was ~45 s |
| `run --no-ai` | 2620 s | `bulk_prewarm` 2115 s + `scan` 358 s |

Baseline for comparison, `reports/2026-07-22 (1)`, 5,878 tickers,
provider-chain: `bulk_prewarm` 1004 s, `scan` 2031 s.

Per ticker the scan phase went 0.35 s → 0.15 s (2.4× better). `bulk_prewarm`
went 0.17 s → 0.87 s (5× worse) because `refresh` ran out of budget, left the
store stale, and the prewarm fell back to the network for 2,135 of 2,444
tickers — the same network work, done twice, against a yfinance that was
returning `curl (28)` timeouts.

## Ordered backlog

1. ~~A `run` that sends nothing.~~ **Done 2026-07-25.** `run --no-notify`, or
   `STOCK_SCOUT_NO_NOTIFY=1` for a subprocess. The guard sits inside
   `send_message`, the single choke point every path reaches, so a send site
   added later is covered without anyone wiring it up. Suppressed runs do not
   consume the dedupe ledgers, so the real nightly still fires.
2. ~~Scope the network delta to the eligible universe.~~ **Half done
   2026-07-25.** `marketdata.refresh_scope` defaults to `eligible`;
   `marketdata refresh --scope` overrides. Measured on the live store: the
   scope went 5,910 → 2,516 tickers and the implied work 5,226 → 2,197 stale
   fetches (**58 % less**), and resolving the scope itself went 14.9 s → 0.08 s
   because it no longer fetches the 13,057-row universe over the network.

   **It did not make `refresh` finish**, and the claim that it would was
   wrong. A 60 s smoke run over the narrowed scope closed 2 of 2,195 stale
   tickers. The dominant term is the per-fetch cost, not the ticker count:
   2026-07-25 managed 830 fetches in 998 s ≈ 1.2 s each, against a yfinance
   returning 10 s `curl (28)` timeouts. Narrowing is necessary but not
   sufficient — see item 3.
3. ~~Find out why the network delta costs ~1.2 s per ticker.~~ **Answered
   2026-07-25, and the answer changes the plan.** Measured, not guessed:

   | batch size | tickers | seconds | s/ticker | frames returned |
   |---|---|---|---|---|
   | 25 | 25 | 27.0 | 1.079 | 22 |
   | 50 | 50 | 29.1 | 0.582 | 47 |
   | 100 | 100 | 54.5 | 0.545 | 99 |
   | 200 | 200 | 114.8 | 0.574 | 196 |

   Flat at ~0.55 s/ticker above batch 50 — `yf.download` is not bulk at the
   HTTP level, it is one request per ticker with internal threading, so batch
   size is not a lever. Grouping by start date adds only 1.5× (34 requests vs
   22), so that is not it either.

   Concurrency is not a lever, and this is the important part:

   | workers | tickers | wall s | s/ticker | frames returned |
   |---|---|---|---|---|
   | 1 | 50 | 27.2 | 0.544 | **50** |
   | 2 | 100 | 34.6 | 0.346 | **50** |
   | 4 | 200 | 29.0 | 0.145 | **0** |

   Concurrency only "speeds up" by failing. Yahoo sheds load by **answering
   with nothing** — no exception, no error status, just empty frames. That is
   the same mechanism that wrote 2,166 closeless bars on 2026-07-25.

   **Consequence for the 20-minute target:** 2,195 stale tickers × 0.55 s
   ≈ 20 min for the delta alone. The network cannot be made faster; the app
   has to need it less. The Stooq archive is the authority and covers the
   whole universe, so the lever is archive currency, not fetch tuning. See
   item 4.

   Landed from this: `max_empty_batches` now defaults to 3 instead of 0 (the
   guard existed but was switched off), and `bulk_empty_action` defaults to
   `stop-partial` whenever the caller passes `allow_partial` — a caller that
   accepts partial results should not be handed an exception for the partial
   case. A throttle now stops the delta and reports deferred tickers instead
   of grinding through every batch storing nothing and reporting success.

4. ~~Make the nightly prefer the archive over the network.~~ **Done
   2026-07-25.** Two defects, one of them silent for as long as the feature has
   existed.

   `auto` compared the archive against **the store's newest bar**. That date
   moves every night from the network delta, so after the first delta
   "archive newer than store" is false permanently and a freshly downloaded
   archive is never imported again — the store drifts onto network-sourced
   data and the archive quietly stops being the authority the split-only basis
   depends on. The gate now compares against the **import watermark**
   (`stooq_archive_state`), which is what the question was actually about. Two
   tests pin both directions, including the exact case that was broken: a
   fresh archive the network has already overtaken.

   `auto` also never imported anything — it set `archive_import_required` and
   printed "run it yourself". The nightly script now acts on that flag:
   rebuild from the archive, then re-run the delta for the days the archive
   does not carry. The rebuild verifies before it swaps and keeps the old
   file, so a bad dump leaves the running store untouched.

   Budget, measured: archive parse 154 s, full rebuild-and-swap 645 s, scan
   358 s, verify 11 s, readiness 4.5 s, liquidity 4.9 s — **≈ 17.5 min**,
   inside the 20-minute target. The network-first night cannot get there:
   the delta alone is ~20 min and is not tunable.

   Fixed in passing: `tests/unit/test_marketdata_refresh.py` assigned
   `MarketDataStore.from_settings` directly instead of via `monkeypatch`, so
   its stub leaked into every test that ran after it.

5. ~~Replace the network delta with Stooq's daily bundle.~~ **Done
   2026-07-25**, and it changes the ceiling more than anything else so far.

   Stooq publishes a one-day, all-symbols file next to the full archive. The
   real one, `20260723_d.txt`: 11,729 US symbols, 698 KB, one row each, PER=D,
   one date, no bad prices. It is the same day the network delta assembles at
   ~0.55 s per ticker.

   Measured on the live store: importing two bundles wrote 22,081 rows in
   **3.96 s** and took the eligible universe from **2,195 stale tickers to
   40**. The network delta needs about 20 minutes for that work.

   `marketdata import-bundle <file|dir>...`, `--dry-run` to inspect first.

   Bundles are identified by **content, never by name** — this is the crux.
   The world bundle is also `YYYYMMDD_d.txt`, and `20260724_dh5.txt` turned out
   to be three feeds in one file: 22,258 rows at PER=5 and 1,957 at PER=60
   (world indices) wrapped around 11,711 US daily rows. Selecting on
   `.US` + `PER=D` extracted exactly the right slice from a file whose name
   promised nothing.

   The first run put **697 leveraged/inverse ETFs** back into a store that had
   been cleaned of them — a bundle carries every US symbol, and the exclusion
   lived only in the archive importer. `marketdata verify` caught it and the
   ticker samples named them immediately. Now filtered via
   `store.excluded_etf_tickers()`, with a test.

   Split exposure is unchanged from the delta it replaces: a bundle appends one
   day to history the archive established, so a split in between would splice
   post- onto pre-split prices exactly as a yfinance delta would. The periodic
   full archive import rewrites every ticker's whole series, and that is what
   corrects it.

6. ~~Prove the short night end to end.~~ **Measured 2026-07-25, and it failed
   the target — 40.4 min.** Stopwatch on one run, `--no-notify`, nothing sent:

   | step | time |
   |---|---|
   | `marketdata refresh --mode auto` | 17.2 s |
   | `marketdata verify` | 14.4 s |
   | `marketdata readiness` | 5.5 s |
   | `universe liquidity-refresh` | 8.6 s |
   | `run --no-ai --no-notify` | **2379.7 s** |
   | **total** | **2425.4 s = 40.4 min** |

   Everything before the scan takes 45.7 s together. `bulk_prewarm` was 7.14 s
   against 2115 s in the morning — criterion 6 met, and the bundle work is why.
   The scan is 98 % of the night.

   **The earlier 358 s scan was never a real number.** That run had the store
   stale for 2,135 of 2,444 tickers, so the prefilter dropped them as
   incomplete: 280 passed, 2,164 failed. With current data 2,133 pass and go
   through the full detector chain. Per passing candidate the cost actually
   improved, 1.28 s → 1.07 s. The scan did not get slower; it started doing
   the work.

7. **Cut the per-ticker scan cost.** Profiled rather than guessed, and the
   guess was wrong: store read + `compute_indicators` + prefilter together are
   47 ms/ticker (115 s for the universe), so the SQL-prefilter idea would have
   bought almost nothing. The real cost was elsewhere.

   | | ms/ticker | implied for 2,438 |
   |---|---|---|
   | before | 1,314 | 3,204 s |
   | after both fixes below | **705** | **1,719 s** |

   * `guppy_state` recomputed twelve full-series EMAs per call, and
     `ema_stack_launch.measure` called it once per candidate bar while the
     same EMA frame already sat in scope — 455 `ema()` calls per ticker.
     `guppy_state_at` reads the precomputed frame. Exact, not approximate:
     `ewm(adjust=False)` is causal, so a full-series EMA at bar i equals the
     prefix EMA at its last bar. Five tests pin that equality.
   * `crash_base_stage1._trendline_info` scanned for trendline touches with
     `work["high"].iloc[pos]` inside a triple-nested loop — ~200k scalar
     pandas lookups per ticker, 42 % of the whole per-ticker cost. Vectorised
     to numpy. Same for `_resistance_attempts`.

   Remaining: `ema()` is still the top entry at 12.8 s / 42.3 s. The scan is
   also thread-parallel over CPU-bound pandas, so 4 workers deliver ~1 core —
   a process pool is the next lever if one is needed.

9. **Run the three arms for real.** Both arms are now exercised on smoke
   samples — parquet (split_div) and duckdb (split_only, 10y) each produce a
   report and a labelled JSON. Nothing has been concluded from them: 30 random
   tickers over 2 rebalance dates is a plumbing check, and the two arms do not
   even scan the same universe (parquet reads whatever the cache holds, duckdb
   reads the scan universe). The smoke runs disagreed sharply on the all-liquid
   3m baseline, -0.68 % against +11.02 %, which is exactly the kind of number
   that would be tempting and wrong to read as a finding at n=24.

   The real run needs the full universe, many rebalance dates, and all three
   arms: baseline / basis-only (`--source duckdb --history-years 10`) / deep
   (`--source duckdb`).

10. ~~Re-run the stopwatch nightly.~~ **Done 2026-07-25: 15.05 min, under the
   20-minute target.**

   | step | 40-min run | after the fixes |
   |---|---|---|
   | `marketdata refresh --mode auto` | 17.2 s | 23.4 s |
   | `marketdata verify` | 14.4 s | 16.1 s (green) |
   | `marketdata readiness` | 5.5 s | 5.3 s |
   | `universe liquidity-refresh` | 8.6 s | 7.7 s |
   | `run --no-ai --no-notify` | 2379.7 s | **850.7 s** |
   | **total** | **2425.4 s = 40.4 min** | **903.2 s = 15.05 min** |

   Internal `timings_seconds.scan`: 2284.73 → 816.49, i.e. 2.8×.

   **The output is byte-for-byte the same decision set.** Same store, same
   universe of 2,438; prefilter 2,133 passed / 305 failed in both; RS cohort
   2,424 in both; and all twelve setup trigger counts identical to the unit —
   accumulation_base 1457, ema_stack_launch 1822, weinstein 900, and so on.
   That is the evidence that the EMA and vectorisation work preserved
   behaviour on real data, not merely in unit tests.

   Nothing was sent outward in either run.

   The user relaxed the target on 2026-07-25 ("može malo više"); it turned out
   not to be needed.

9. ~~Wire bundles into `refresh --mode auto`.~~ **Done 2026-07-25.**
   `marketdata.stooq_bundle_dirs` (default `DATA_Stooq/d_us_txt/data/daily/us`
   and `DATA_Stooq/bundles`) is scanned before the network delta, and consumed
   bundles are recorded in `stooq_bundle_state`.

   Verified live end to end: `refresh --mode auto` skipped the already-imported
   archive, imported the bundles itself (22,081 rows), and the network delta
   then found 2,476 of 2,516 tickers already current — 40 left to fetch. Whole
   thing in **22.8 s**, against ~20 min for the delta alone before. A second
   run wrote 0 rows and reported both bundles skipped.

   The consumed-marker is path + size + mtime, not path alone: Stooq reuses
   filenames, so a corrected re-download has to be picked up again. `--dry-run`
   deliberately does not mark anything consumed, or inspecting a bundle would
   make the real import skip it. Three tests cover those.

   A bad bundle is caught and logged rather than raised — it must not stop the
   night, since the network delta can still cover the day.
8. `scripts/backtest.py --source {parquet,duckdb}` + the three-arm run.
9. Prefilter in SQL before `compute_indicators` — the largest remaining
   compute item, but only worth doing after the night is archive-first.
10. Retire the parquet cache from the scan path (436 MB read and written every
   run, redundant with DuckDB). Blocked on 8.
11. Audit the pipeline for other `tail(min(N, len))` fabrications.
12. Setup threshold retuning — blocked on 8 by design.

## Criterion 3: seven consecutive unattended nights

Two things blocked this from ever being satisfiable, found 2026-07-25:

1. **Nothing is scheduled.** The only Stock Scout entry in Task Scheduler is
   `Stock Scout Wake Smoke`, and it is **Disabled**, points at
   `Desktop\Tralala\scripts\...` — the *original* folder, not this working
   copy — and runs `-Limit 1 -TelegramDryRun`. That is a smoke test, not a
   nightly. Nights cannot accumulate while nothing runs. **Enabling or creating
   a scheduled task is a system settings change and needs the user's explicit
   go-ahead; it has not been done.**

2. **Nothing recorded the outcome.** A successful night left a report behind
   and a failed one left nothing, so a week later there was no way to tell a
   clean streak from four good nights and three silent failures.

The second is fixed: `logs/nightly_runs.jsonl` gets one line per night, written
in the script's `finally` block so a night that failed early is recorded too.
`scout report nights --required 7` prints the streak and exits non-zero until
it is met.

A night counts only if it succeeded, `verify` was green, and nobody touched it.

Telling those apart needed a third fix. The ledger could not distinguish a
scheduled night from one someone started by hand, so the first script-written
record came out as `manual_intervention: false` for a run I had launched
myself, with `-Limit 25` and in dry-run. Left alone, the streak would have
reached seven without a single unattended night in it. The script now takes a
`-Scheduled` switch — passed by the scheduled task and by nothing else — and
records a night as attended unless it was scheduled, unlimited and not a dry
run. A dry run sends nothing and a limited run skips promotion, so neither is
evidence the automation works on its own.

**When the scheduled task is created it must pass `-Scheduled`**, or nothing
will ever count.

Both of 2026-07-25's runs are recorded as attended: the 15.05-minute stopwatch
run is evidence for criterion 5, and the dry run is evidence the orchestration
works. Neither is evidence for this criterion. The streak stands at **0**.

## What time should the nightly run

**Answered 2026-07-25 from Stooq's own download page**, which the user sent as
a screenshot. The publication times are in the table: every historical daily
file is stamped **12:00 CET/CEST**, and only the current day's carries a later
evening stamp (21:20).

That fits what was measured independently: the file published at 21:20 on
2026-07-25 held **zero `.US` rows** — world indices and money-market symbols
only — because 21:20 CEST is *before* the 22:00 US close. **The US portion of a
session's bundle lands around 12:00 CET the following day.**

So:

| schedule | what it finds |
|---|---|
| 22:00 or 01:30 | no bundle for that session → network delta, ~20 min |
| **~13:00** | bundle for the previous session → **15 min, no network** |

13:00 also lands before the 15:30 CEST US open, so the previous session's
analysis is ready in time to trade on it. The earlier 01:30 suggestion was
wrong and is superseded.

What was known before, and still holds:

* **22:00 local is the NYSE close, year-round.** 16:00 ET maps to 22:00 in
  Croatia in both summer and winter, because the two zones shift together. A
  job at 22:00 starts at the closing bell.
* `_completed_reference_date` flips to "today is complete" the moment
  `now_ny >= market_close`, so a 22:00 run immediately targets a session whose
  EOD files cannot exist yet. It would not crash — the delta reports partial
  and `readiness` reports stale — but every night would sit a day behind.
* **Stooq's publication time is not known.** Not assumed, not guessed.

The nightly ledger records every outcome and `readiness` records staleness, so
a few days of evidence will confirm 13:00 rather than leaving it an assumption.

## Rules for autonomous sessions

- **Never send anything outward.** No Telegram, no email, no publishing.
  Always pass `--no-notify` to `run`. It is opt-in, so forgetting it means a
  scan on the last trading day of the week messages the user — which is
  exactly what happened on 2026-07-25 before the flag existed.
- **Never delete** `DATA_Stooq/`, `data/market/*.bak`, or the reports history.
- Commit locally on the working branch. **Never push.**
- Never start a scan while another is running (`logs/ui_scan.pid.json`).
- Never use `scout.exe`. Always `.venv\Scripts\python.exe -m stock_scout.cli`
  with `PYTHONPATH` set to this folder's `src`.
- No new npm dependencies. Read `web/node_modules/next/dist/docs/` before
  writing Next.js code.
- **Measure before and after.** No performance claim without both numbers.
  The 2026-07-25 run is the cautionary example: the plan predicted 10×, the
  measurement showed the cost had simply moved.
