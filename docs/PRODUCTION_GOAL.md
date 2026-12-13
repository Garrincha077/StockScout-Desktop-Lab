# Production goal

Single-user, end-of-day stock screener. The bar is the class of Deepvue /
MarketSurge / Minervini SEPA tooling, narrowed to what this user actually
trades — Weinstein stage analysis on a weekly chart, held for a quarter or two,
not day-traded.

**Rewritten 2026-07-28.** The previous version of this file was the running
measurement log; it is now [MEASUREMENTS.md](MEASUREMENTS.md), unedited, and
every number below traces to a dated section there. This file answers three
questions and nothing else: *where does the project stand, what is actually
known, and what is next.*

An autonomous session should be able to read this file cold and start working.

---

## Non-goals

- Real-time or intraday data. EOD only.
- Multi-user, cloud deployment, mobile.
- **Growth fundamentals** (EPS/sales growth, acceleration, surprise history).
  Deferred by the user 2026-07-25 — *"nisu bitni za sad"*. They need a paid
  source; Stooq carries none. That is a money decision, not a code one. What
  already exists stays: insider buying, float, short interest, earnings
  proximity.
- Removing detectors. A detector that fails its holdout stops contributing to
  the score and stays as context. Deleting one is a separate, explicit decision.

---

## Where the project stands, 2026-07-28

### The user's `/goal`, condition by condition

| condition | state | evidence |
|---|---|---|
| `marketdata verify` green | **met** | green on both unattended nights of 27. and 28.07., 13 s |
| full nightly cycle under 20 min | **not met** | last three unattended nights **23.4 / 26.0 / 31.6 min**. The 15.05-min stopwatch run of 2026-07-25 is the only measurement that ever cleared the bar |
| seven consecutive unattended nights | **not met, streak 3** | `report nights --required 7` → `current_streak: 3` |

The middle row was marked *met* in the old file on the strength of one stopwatch
run. Real nights have never been under 20 minutes, and the gap is not drift.

### A4: the timeout was never the defect

The backlog said to raise `MarketDataTimeoutSeconds` once a clean night had been
measured. The clean night arrived — 2026-07-31 — and it says the opposite.

| night | total | refresh step |
|---|---|---|
| 2026-07-28 | 2,019 s | 378 s |
| 2026-07-29 | 2,084 s | — |
| 2026-07-30 | 2,102 s | **killed at 1,080 s** |
| **2026-07-31** (first without Codex) | **1,294 s** | **422 s** |

422 s against a 1,080 s timeout is a 2.6× margin. Raising it would have been
solving a problem that does not exist — **so the number is left alone.**

**What the log actually shows.** On 2026-07-30 the refresh was started with
`--time-budget-seconds 900` at 22:28:22 and killed by the script's external
1,080 s timeout at 22:46:25. It ran **1,080 seconds under a 900 second budget**.

The budget was not ignored; it was consulted, at the only two places it ever
is — between bulk batches and between tickers. Neither binds *while* a unit of
work is running, and that night individual fetches were failing with
`curl: (28) Connection timed out after 10015 milliseconds`, so a batch of a
hundred tickers could burn minutes without reaching a checkpoint. The external
kill then landed mid-write and left the WAL that could not be replayed — which
is what actually broke the night, and what A2 had to clean up after.

**Fixed by making the budget bind.** `_budget_too_thin` compares the remaining
budget against the slowest batch observed so far, and refuses to *start* one
that would not fit. The refresh then stops itself cleanly, with the unprocessed
tickers deferred, instead of being terminated in the middle of a DuckDB write.
Before any batch has been timed it predicts nothing and defers to the plain
elapsed check.

*The generalisable point: a timeout that fires is a bug report about a budget
that did not.*

### Why last night was 31.6 minutes

Step times from `logs/daily_automation_20260728_223003.log`:

| step | seconds |
|---|---|
| `should-run-night` + post-wake settling | 33 |
| **`marketdata refresh --mode auto`** | **378** |
| `marketdata verify` | 13 |
| `marketdata readiness` | 4 |
| `universe liquidity-refresh` | 5 |
| **`run --no-ai`** (scan 976.4, prewarm 6.6) | **1,108** |
| `report promote` + `notify telegram` | 8 |
| **`marketdata repair --mode all`** | **344** |
| **total** | **1,893.8 = 31.6 min** |

Three causes, none of them a code defect:

1. **The Stooq archive is five days stale** — `archive_max_date: 2026-07-23`,
   already imported, so skipped. Both bundle files were skipped too, 0 rows
   written. Archive-first therefore degraded to network-first exactly as
   designed, and the yfinance delta cost 364.7 s for 2,463 tickers (38
   deferred, several `curl (28)` timeouts). **The lever is archive currency, not
   fetch tuning** — that was measured and written down on 2026-07-25 and still
   holds.
2. **The job runs at 22:30, which this project already established is the wrong
   hour.** A US session's Stooq bundle lands ~12:00 CET *the following day*, so
   a 22:30 run cannot ever find one. ~13:00 was the answer; the scheduled task
   was never moved.
3. **`marketdata repair` (344 s) was added after the 20-minute budget was
   measured** and has never been counted in it.

The scan itself also grew, 816 s → 976 s, on a slightly smaller universe
(2,438 → 2,418). It now runs the M&A detectors and the split stage rules. That
is real work, not regression, but it means the scan alone is 16.3 of the 20
minutes.

### The last run, for orientation

`reports/2026-07-28`: universe 2,418, prefilter 2,125 passed / 293 failed,
**2,113 candidates**, 12 excluded as confirmed M&A, regime `under_pressure`.
Actionability: 456 `actionable_now`, 738 `near_actionable`, 603 `watch`, 316
`forming`.

---

## What is established

Everything in this section survived a **strict holdout**: tuned on dates
≤ 2022-12-31, then applied unchanged to 2023-2025. Excess is always against the
same-date all-liquid baseline. Anything that has not passed that test lives in
the next section instead.

### The rules of evidence, which are not negotiable

These were each learned by getting something wrong. See MEASUREMENTS.md for the
specific failure behind each one.

1. **Pre-register before running.** The search space, the objective, the
   acceptance rule and the retraction trigger go into git *before* the grid runs.
   A criterion written afterwards is a description of the result.
2. **Strict test only.** The in-sample winner, unchanged, scored on dates it
   never saw. An `out_of_sample` grid measures stability, not validity.
3. **Join on `(ticker, date)`, never on date.** A date join compares two
   different universes and invents differences.
4. **Before *and* after, or no claim.** Both numbers, from the same universe.
5. **Named examples, not only distributions.** A distribution table has already
   once hidden a defect that six named charts caught in a minute.
6. **Pre-2016 is not evidence.** The store knows 2,196 tickers trading in 2005
   against a real market well over 5,000, and 89.6 % of them are still liquid
   today. Any pre-2016 "edge" is largely survival. Use `--from-date 2016-01-01`.
7. **Overlapping windows shrink the sample.** 36 monthly held-out dates with
   3-month forward windows are nearer a dozen independent quarters than 36.

### Stages — stage 2 is the whole story

3-month excess, IS 2016-2022 / OOS 2023-2025:

| substage | IS | OOS | note |
|---|---|---|---|
| **2C_extended_advance** | **+1.34** | **+3.05** | favoured |
| **2B_healthy_advance** | **+0.68** | **+0.85** | favoured |
| 2D_advance_consolidation | −0.19 | +1.28 | new 2026-07-28, n=14,554 |
| 4B_decline | −0.47 | +0.08 | |
| 2A_fresh_breakout | +0.12 | −0.37 | a fresh breakout is *not* the edge |
| 3A_early_distribution | −0.59 | −0.33 | |
| 3B_confirmed_distribution | −0.18 | −0.67 | |
| 1C_pre_breakout | −0.06 | −0.69 | waiting, which is what a base should do |
| 1A_early_base | −0.19 | −0.89 | |
| 4C_weak_rally | −0.22 | −1.31 | |
| **1B_mature_base** | **−1.03** | **−2.35** | avoid, n=19,343 |
| **4A_fresh_breakdown** | −2.26 | **−4.20** | avoid |

**Only the two stage-2 substages with a real advance behind them are positive in
both blocks.** That is Weinstein as written, holding on data the grids never saw.

Two structural fixes landed on top of this and both are measured:

- **A climbing 30-week MA is no longer a top.** `_detect_main_stage` used to
  return stage 3 the moment price sat `inside_range` from an advance, with no
  slope test at all. `_is_rolling_over` now requires slope ≤
  `flat_slope_threshold_pct × topping_max_slope_mult` (2.0) and not steepening.
  14,554 pairs moved, 7.39 %. Stage 3 became a cleaner avoid out-of-sample
  (−0.37 → −1.02). Two pre-registered items did not come out as predicted — the
  rising-MA share fell to 37.9 % rather than under 15 %, and a badly written
  guardrail fired; the user was shown both and chose to keep the fix.
- **Relative strength no longer selects the stage**, except for the split rule
  in `b341dbd` that was measured to earn.
- **The deceleration half of `_is_rolling_over` earns its keep**, measured
  2026-08-01 on `deep_2026` (178,164 stage records, 120 dates) via
  `scripts/rolling_over_deceleration.py`. It changes the verdict on 3,195 of
  27,885 in-branch records (11.46 %) — those inside a range from an advance,
  under the 2.0 ceiling, above the 1.0 flat band, and steepening.

  Stage 3 exists to be avoided, so it is better when it is *more* negative:

  | stage 3 via this branch | IS 3m | OOS 3m | IS 6m | OOS 6m |
  |---|---|---|---|---|
  | **as shipped** | −0.04 | **−1.04** | −0.01 | **−3.19** |
  | without the deceleration half | −0.05 | −0.91 | −0.09 | −2.96 |

  **I predicted it would carry nothing and should be removed. It does not and
  it should not.** Out of sample it makes stage 3 a cleaner avoid by 0.13 at 3m
  and 0.23 at 6m; in sample it costs 0.01–0.08, which is noise. The prediction
  came from the six named examples, where the MA was decelerating *and* far
  above the ceiling — so the ceiling did the work and I concluded the other
  condition never does. Six names chosen for being illustrative are not a
  sample; 3,195 records are.

  One thing the measurement settles for free: `slope_prior` is **never** absent
  in ten years of records, so the branch that deliberately lets a missing
  reading pass has never once fired. It stays as a guard for short histories in
  live scanning, but it is not carrying any of the result above.

**`1C_pre_breakout` is correct and must not be "fixed".** A conformance audit
flags it as "not a base" — 76.9 % rising MA, median range position 0.90. That is
precisely the user's rule: a stock above a climbing MA but still under the base's
resistance is Stage 1. The measurement agrees (+0.21 / +0.16 — waiting).

### Setups — ten of twelve lose out-of-sample

3-month excess, IS / OOS. Positive in **both** blocks: `crash_base_stage1`
(+0.94 / **+1.30**, n≈7,000 each) and `minervini` (+0.02 / +0.77). Everything
else is negative out-of-sample, `rwb_squeeze_thrust` worst at −1.26, then `glb`
−1.15 and `accumulation_base` −1.03 on 39,269 signals.

Threshold grids exist for only two detectors (`accumulation`, `guppy`) and both
returned `insufficient_edge` under the strict test. **The other ten have never
been tuned.**

`actionable_now` is **−0.28 in both blocks**. The bucket the app points at does
not work; the ranking does.

### Pre-registration: three detector grids, written 2026-08-01 before running

The first threshold grids for detectors that have never had one. Written and
committed **before** the grids run, so the criteria cannot move afterwards.

**Data.** `deep_2026`, IS = `n1`+`n2` (84 dates, 113,351 records), OOS = `n3`
(36 dates, 64,813). Tune on IS, apply the winner **unchanged** to OOS. Excess is
against the same-date all-liquid baseline.

**What was looked at first, and what was not.** Grid points are the IS deciles
of each feature, so they are anchored on the data rather than invented. Only
*feature distributions* were inspected to choose them — never a return, never an
OOS row. Picking cut points off round numbers when the p25 is 3.03 would search
a region the data does not occupy.

**Search space.**

| detector | IS n | knobs | cells |
|---|---|---|---|
| `rwb_squeeze_thrust` | 20,383 | `weekly_30w_slope_pct` ≥ (−0.15, 0.55, 1.04) · `weekly_rwb_band_width_pct` ≤ (3.03, 4.79, 5.86) · `weekly_rwb_spread_pct` ≥ (0.23, 2.17, 3.30) | 27 |
| `weinstein` | 44,558 | `sma_30w_slope_pct_over_lookback` ≥ (0.45, 1.55, 2.45) · `weekly_vol_ratio` ≥ (0.78, 1.04, 1.26) · `distance_to_30w_sma_pct` ≤ (11.44, 19.45, ∞) · `weeks_since_breakout` ≤ (8, 13, 21) | 81 |
| `glb` | 25,235 | `glb_days_held` ∈ [(0, 100), (148, 405, 824)] | 6 |

**`glb` is thin and that is a finding, not an oversight.** It records three raw
features and one of them, `glb_level`, is a price in dollars — not comparable
across tickers, so not a threshold. Six cells is all the recorded evidence
supports. If it fails, the honest conclusion is that the detector does not
record enough about itself to be tuned.

**Objective.** `_objective` unchanged: the mean of the 3m and 6m excess. A cell
must also clear `_release_grade` — n ≥ 100, positive mean *and* median excess,
and a win rate at or above baseline, on both horizons.

**Decision rules, fixed now:**

1. **Primary.** The IS winner, unchanged, scored on OOS, must beat **the same
   detector with no added thresholds on the same OOS records**. That incumbent
   is computed at run time rather than quoted here, so the bar cannot be chosen
   to fit the result.
2. **Stability, reported either way.** The median OOS objective of the ten best
   IS cells. Grids degrade at their argmax — already measured here, where pure
   RS went +13.07 IS to +6.18 OOS — so the winner alone cannot carry it.
3. **Retraction.** If the primary fails, nothing ships and the detector keeps
   its current thresholds. If the primary passes but the stability median is
   below the incumbent, it is reported as one lucky cell and still does not ship.

**Stated in advance.** `accumulation` and `guppy` both already failed this test.
The likeliest outcome is that these three do too, and that is a useful result:
three measured "no"s beat three assumptions, and they push the weight onto the
two detectors that do hold up. Nothing is removed from the pipeline either way —
a detector that fails stops contributing to the score and stays as context.

#### Result, run 2026-08-01 — `scripts/detector_grids.py`

| detector | eligible cells | winner OOS | bar | stability | verdict |
|---|---|---|---|---|---|
| **`rwb_squeeze_thrust`** | 2 of 27 | **+1.20** | −1.08 | +1.05 | **passes both rules** |
| `weinstein` | **0** of 81 | — | +0.16 | — | insufficient_edge |
| `glb` | **0** of 6 | — | −0.28 | — | insufficient_edge |

**`rwb_squeeze_thrust`, the worst detector in the project, has a rule that
holds.** Requiring `weekly_30w_slope_pct ≥ 1.04`, `weekly_rwb_band_width_pct
≤ 3.03` and `weekly_rwb_spread_pct ≥ 0.23` takes it from −1.08 to **+1.20**
held out (3m +1.97, 6m +0.42), on 444 OOS records against the incumbent's
12,102. IS +1.19 and OOS +1.20 is a suspiciously flat pair, which is what a
real region usually looks like rather than a fitted one; the stability median
is +1.05 over a range of only +0.90 to +1.20.

The rule is **Weinstein's own**: the 30-week MA must be rising. The detector has
been firing on names whose MA is falling — the IS p10 of `weekly_30w_slope_pct`
is −0.42 and the p25 is −0.15. That is not a tuning discovery so much as the
book's precondition never having been enforced.

**Not shipped yet, deliberately.** The stability median rests on two cells,
which is thin however tight its range, and the filter removes 96 % of the
detector's signals. That changes what the screen shows and should be seen
before it lands, not after.

**`weinstein` fails on the median, and the median may be the wrong bar.** Its
best cell — MA slope ≥ 2.45, volume ratio ≥ 0.78, within 19.45 % of the MA,
under 8 weeks since breakout — scores **+1.81 OOS on 1,556 records** against a
+0.16 bar. It is disqualified because `_release_grade` requires positive *median*
excess and its IS median is −0.53. Stock returns are strongly right-skewed, so
"more than half these picks beat the average stock" is a much harder claim than
"these picks beat the average stock", and a trend follower who lets winners run
is buying the mean, not the median. **This is a live methodological question and
it is the user's to settle** — the rule was pre-registered and is being honoured
as written, not quietly relaxed because the result was inconvenient.

#### The rules, reduced to what actually carries them (2026-08-01)

Before wiring either rule in, each was tested against simpler variants — the
same discipline that replaced `rwb`'s fitted 1.04 with the project's own 1.0.

**`weinstein` collapses to two conditions, and both are constants this project
already has:**

| variant | IS | OOS | n (OOS) |
|---|---|---|---|
| fitted: slope ≥ 2.45, vol ≥ 0.78, dist ≤ 19.45, weeks ≤ 8 | +1.32 | +1.81 | 1,556 |
| drop the volume filter, slope → 2.0, dist → 20 | +0.66 | **+1.55** | 3,002 |
| **slope ≥ 2.0 and weeks ≤ 8, nothing else** | +0.68 | **+1.49** | **3,506** |
| slope + dist, no freshness | −0.01 | +1.41 | *ineligible* |

`2.0` is `flat_slope_threshold_pct × topping_max_slope_mult` — this project's own
line for "clearly rising". The last row shows freshness is load-bearing: drop
`weeks ≤ 8` and the cell stops clearing the bar in sample. The **volume filter is
worse than useless** — removing it raises the held-out score from +1.34 to +1.55
*and* doubles the sample. And the extension cap is inert: with a clearly-rising
MA and a fresh breakout, no signal in the cohort is more than 30 % extended, so
`max_extension_from_30w_sma_pct` never binds. Giving up 0.32 to halve the
conditions, delete every fitted decile and more than double the signal count is
the right trade for something that has to produce candidates nightly.

**`rwb_squeeze_thrust` does not simplify.** Slope alone is +0.22 and ineligible;
the tightness conditions are doing real work in combination, so it keeps all
three (slope ≥ 1.0, band ≤ 3.03, spread ≥ 0.23).

**Neither is wired in yet, and the attempt on 2026-08-01 is worth recording.**

The natural surface is `actionable_now` — that label means "fresh entry per its
setup", so gating it on the measured rule is the faithful expression. The gate
was written (a demotion to `near_actionable`, nothing dropped from the screen)
and reverted within the hour, because the first check said it would make the
bucket *worse*: among `actionable_now` names the rule kept scored −0.01 while
the ones it would demote scored +0.42.

**That check was wrong, and how it was wrong is the lesson.** It filtered on
`primary_setup == "weinstein"`, which selects only candidates where weinstein won
the headline slot — 1,221 rows out of 26,737, and a biased slice of them. Over
the population the rule was actually measured on, it discriminates cleanly:

| candidate bucket | rule passes | rule fails |
|---|---|---|
| `actionable_now` (n=7,524) | **+1.71** | −0.07 |
| `near_actionable` (n=12,093) | **+1.18** | −0.09 |
| `watch` (n=4,734) | **+3.65** | −0.05 |
| `forming` (n=2,386) | −3.34 | +0.24 |

`watch` at +3.65 is the striking row: the rule finds names the current
actionability logic buries.

#### Settled 2026-08-01: the gate is dead, and the rule is a promotion

`scripts/weinstein_gate_before_after.py` rebuilds weinstein's **own** bucket
rather than using the candidate's. It can, because every branch of the
sub-state derivation reads fields the cache already stores, and every sub-state
has a bucket override — so `classify()` is always replaced and never needs
reimplementing. The reconstruction agrees with `triggered_setups` on
**99.99 %** of records in both blocks (113,339/113,351 and 64,806/64,813), which
is a real check: `triggered` is derived from the bucket by a rule this code does
not use.

On the population the gate would actually act on:

| weinstein's own `actionable_now` | in sample | held out |
|---|---|---|
| before the gate | n=1,050, **−0.50** | n=751, **+0.29** |
| after the gate | n=159, **−2.67** | n=138, **+1.12** |
| what it demotes | n=891, −0.11 | n=613, +0.10 |

**The gate's effect flips sign between blocks on about 150 observations.** In
sample it makes the bucket dramatically worse. That is not shippable, and it is
now dead on the evidence rather than on a misread.

**But the same table shows where the rule's value really is:**

| `near_actionable` that passes the rule | in sample | held out |
|---|---|---|
| | n=2,447, **+1.20** | n=1,703, **+0.84** |

Positive in **both** blocks, on samples an order of magnitude larger than the
gate's. The rule does not identify bad names inside `actionable_now`; it
identifies good ones the current logic files one rung down. `near_actionable`
here is `stage_2_early` — in Stage 2 under 8 weeks, under 15 % extended — and
those with a decisively rising MA are the ones that pay.

#### Pre-registration: promoting `stage_2_early`, written 2026-08-01 before running

**Hypothesis.** A weinstein signal in `stage_2_early` whose 30-week MA is rising
decisively belongs in `actionable_now`, not one rung below it.

**Disclosure, because it changes how this must be read.** `slope ≥ 2.0` has
already been observed at +1.20 in sample and **+0.84 held out** on
`near_actionable`. That cell is contaminated and cannot serve as its own
confirmation. The grid below therefore selects on **in-sample data only** and the
held-out block is touched once, at the end, by the winner alone.

**What `stage_2_early` already requires**, so the grid is not re-searching it:
under 8 weeks since breakout, under 15 % extended, and a real Stage 1 base
(`pre_base_ok`). The only new condition is the slope.

**Search space.** `sma_30w_slope_pct_over_lookback ≥ (1.0, 1.5, 2.0, 2.5, 3.0,
3.5)`. Six cells. Deliberately one-dimensional: every other feature in this
detector has now been tested and none of them carried anything — the volume
ratio made results worse, the extension cap never binds.

**Objective.** Mean of the 3m and 6m excess, as everywhere here, with the
release bar (n ≥ 100, positive mean, and a majority of ≥ 12 dates positive on
both horizons).

**A trap this must avoid.** "Does promoting improve `actionable_now`?" is
nearly guaranteed to pass by arithmetic — adding a cohort with a higher mean
than the bucket raises the bucket's mean. That is not evidence. So the rule is
about the promoted cohort standing on its own:

1. **Primary.** The in-sample winner, unchanged, must beat **the existing
   `actionable_now` bucket on the held-out block** (+0.29). A promoted name has
   to be at least as good as what it is joining, or the promotion is dilution
   with extra steps.
2. **Stability.** Median held-out objective of the three best in-sample cells,
   reported either way.
3. **Retraction.** If the primary fails, nothing ships and `stage_2_early` keeps
   its `near_actionable` bucket. If the primary passes but the promoted cohort
   is smaller than 300 held-out records, it is reported and still does not ship —
   the demotion gate died at ~150 and its instability is the reason this bar
   exists.

**Two harness bugs were caught before believing any of this, both flattering.**
The first draft picked the best cell across *all* cells instead of only those
clearing the release bar, which is what the pre-registration says. That let
`rwb_squeeze_thrust` select a cell holding **23 records** and `weinstein` select
one from a pool where nothing was eligible at all — and both printed as wins.
Enforcing eligibility changed `rwb`'s winner (to a real 463-record cell that
still passes) and turned `weinstein`'s SHIP into insufficient_edge.

### Ranking — RS alone, at six months

A 2,620-cell pre-registered grid (131 weight vectors × 5 stage restrictions × 4
portfolio sizes) over 152,740 scored records:

| | in-sample | held out | 3m | 6m |
|---|---|---|---|---|
| **`rs_rating` alone, no stage restriction, K=10** | +13.07 | **+6.18** | +1.39 | **+10.98** |
| incumbent `rs_quality` blend, K=10 | +2.19 | +2.96 | **+1.96** | +3.96 |
| median of the ten best in-sample cells | — | +5.96 | | |

The region is real, not a lucky cell — all ten best cells land between +5.46 and
+8.77 held out. **The whole gain is at six months**; at three the incumbent is
better. That makes it a ranking for the horizon this user actually holds.

#### Re-run on the fresh cache, 2026-08-01 — the +6.18 does not reproduce

`scripts/rank_grid.py`, the same pre-registered rules, now a committed script
rather than an ad-hoc run. 286 weight vectors × 5 stage restrictions × 4 sizes =
5,720 cells over `deep_2026`.

| | IS | OOS | 3m | 6m |
|---|---|---|---|---|
| incumbent `rs_quality` K=10 | +1.49 | **+2.78** | +1.63 | +3.93 |
| IS winner: `score` 0.2 / `rs_rating` 0.8, **2B/2C**, K=10 | +6.78 | **+3.17** | +1.82 | +4.52 |
| median of the ten best IS cells | — | +3.13 | | |

**The incumbent reproduces to within 0.18** of the 2026-07-26 figure (+2.78
against +2.96, and +3.93 against +3.96 at six months). So the harness is
measuring the same thing; what moved is the winner.

**And the winner moved a long way.** It was `rs_rating` alone with no stage
restriction at **+6.18**. On the fresh cache the best in-sample cell is
`rs_rating` 0.8 with `score` 0.2, **restricted to 2B/2C**, and it scores
**+3.17** — an improvement over the incumbent of **+0.39, not +3.22**. The
pre-registration said in advance that the stage-restricted arms read substage
labels that were about to move and would need this re-run. They moved.

Two further things this exposes:

- **The old "survives by construction" argument no longer applies.** It rested
  on the winner carrying no stage restriction, so the classifier could not touch
  it. The winner now *is* stage-restricted, so that reasoning is void.
- **Pure `rs_rating` collapses.** `rs_rating` alone with `exclude_avoid` at K=10
  is the second-best cell in sample at +6.30 and scores **−3.53** held out. The
  ten-cell stability range is −3.53 to +4.82, which is enormous next to a +0.39
  margin.

#### What shipped instead, and why it is better

Holding the blend at the incumbent and varying only the pre-registered stage
restriction — five arms, no new search space:

| arm | IS | **OOS** | 3m | 6m |
|---|---|---|---|---|
| incumbent, no restriction | +1.49 | +2.78 | +1.63 | +3.93 |
| incumbent + 2B/2C | +0.99 | +2.36 | +1.13 | +3.60 |
| **incumbent + stage 2** | +1.30 | **+3.22** | **+1.85** | **+4.59** |
| incumbent + exclude `STAGE_AVOID` | +1.47 | +2.78 | +1.63 | +3.93 |
| the grid's argmax winner | **+6.78** | +3.17 | +1.82 | +4.52 |

**The minimal change beats the 5,720-cell winner out of sample while scoring
five times worse in it.** +1.30 in sample would never have been selected by any
search; it is the best arm on the dates none of them saw. That is overfitting at
the argmax caught in the act, and it is the second time this project has been
saved by preferring the plain rule to the fitted one.

**Adopted: the incumbent `rs_quality` weights, unchanged, restricted to stage 2**
(`focus_blend.headline_ranking`). Weinstein's actual rule — buy the advance —
rather than a weight vector. Note that narrowing further to 2B/2C *costs* 0.86
held out, so it is stage 2 whole, 2A and 2D included.

Better at **both** horizons, so the earlier "this is a six-month ranking and the
incumbent wins at three" trade-off is gone. It restricts a ranking, never the
list: every candidate stays in `candidates.json` and on the screen.

The grid's own winner was **not** adopted, despite passing both pre-registered
rules. Its margin was +0.39 on a stability range spanning −3.53 to +4.82, and the
arm above beats it while being simpler and derived from the book rather than
from a search.

**The score is not worthless — it works at the bottom.** Top decile +0.43,
bottom decile **−1.48** over 2017-2025. And the stage is not a restatement of
the score: `4B_decline` is flat unconditionally but −1.54 inside the bottom
decile.

Adopting the winner is still **open**, not done — see the next section.

#### The bottom decile: shown, not scored

The backlog's C5 was *"`STAGE_AVOID` is mere emphasis; make it a penalty in
`candidate_blend_score`"*. It was written before the stage-2 restriction shipped
a few hours earlier and is now **provably inert**: on `reports/2026-07-31`, 248
of 2,097 candidates carry a `STAGE_AVOID` substage and **0 of them are stage 2**.
They cannot be — `1B` is stage 1 and `4A` is stage 4 — and `headline_ranking`
draws only from stage 2. Neither the report's top-10 nor the Telegram focus list
can see the penalty at all.

The surface where the information *does* have somewhere to go is the screen,
which sorts by raw `score`. On that run it put `1B_mature_base` names at ranks
**28 (HLIT), 37 (PVH), 79 (ZM) and 105 (CRSP)**.

Pre-registered in `docs/prereg/2026-08-01-screen-ordering.md`, run by
`scripts/screen_ordering_grid.py`: incumbent against exclusion and five penalty
sizes, at K ∈ {10, 25, 50, 100}, tuned on `n1`+`n2` and applied unchanged to
`n3`.

| arm | K | IS | **OOS** | Δ vs incumbent, OOS |
|---|---|---|---|---|
| **exclude** (the in-sample pick) | 10 | −1.43 | −0.44 | **−0.49** |
| exclude | 25 | −1.02 | +1.92 | +0.23 |
| exclude | 50 | −0.60 | +2.21 | +0.07 |
| exclude | 100 | −0.59 | +1.44 | +0.15 |

**Exclusion helps in sample at every K and flips to −0.49 held out at the K the
search picked.** Criteria 1 and 3 both fail; nothing ships. Two details worth
keeping: every penalty ≥ 10 points is **bit-identical** to exclusion, so the
penalty size was never identifiable — with so few affected rows, any P big
enough to matter *is* exclusion. And the best held-out cell anywhere in the
table is +0.23 at K=25, under the +0.25 bar set before the run, and it was not
the in-sample pick — selecting it now is exactly the sin the pre-registration
exists to forbid.

**Shipped instead, needing no fitted number:** the verdict is shown. `stage_note`
is derived once in the scorer from `focus_blend.stage_note` and rendered as an
`avoid` / `favoured` badge beside the ticker. Verified live on that run — 248
`avoid` and 581 `favoured` badges in the DOM, matching the API exactly, with
HLIT, PVH, ZM and CRSP all marked. The ordering is untouched.

### Detector grids — seven of twelve now have one

Rules registered in `e3f6c92` and extended in
`docs/prereg/2026-08-01-four-detector-grids.md`, run by
`scripts/detector_grids.py`. Tune on `n1`+`n2`, apply the winner **unchanged**
to `n3`; the bar is the same detector with no added thresholds on the same
held-out records, computed in the run rather than quoted.

| detector | eligible cells | winner OOS | bar | stability | verdict |
|---|---|---|---|---|---|
| **`ema_stack_launch`** | 7 | **+3.23** | +0.03 | **+2.12** (7) | **SHIP** |
| **`weinstein`** | 21 | **+1.81** | +0.16 | **+1.55** (10) | **SHIP** |
| `rwb_squeeze_thrust` | 2 | +1.20 | −1.08 | untested | one lucky cell |
| `tight_breakout` | 1 | +1.00 | −0.49 | untested | one lucky cell |
| `glb` | 2 | −0.59 | −0.28 | untested | insufficient_edge |
| `accumulation_base` | 0 | — | −0.48 | — | insufficient_edge |
| `high_rs` | 0 | — | +0.62 | — | insufficient_edge |

Winning cells:

* `ema_stack_launch` — `weekly_stack_width_pct <= 3.62`,
  `prior_pressure_score >= 53.3`, `weekly_30w_slope_pct >= 2.92`. 706 records in
  sample, 579 held out, and held out it runs **+1.12 at 3m and +5.35 at 6m**.
  The stability range over all seven eligible cells is +0.98 .. +3.23 — every
  one positive.
* `weinstein` — `sma_30w_slope_pct_over_lookback >= 2.45`,
  `weekly_vol_ratio >= 0.78`, `distance_to_30w_sma_pct <= 19.45`,
  `weeks_since_breakout <= 8`. 2,463 in sample, 1,556 held out.
  This is a **different rule** from the promotion that had shipped in `17c3fd8`
  (`min_promote_slope_pct = 3.5`, measured on weinstein's own bucket). Neither
  restates the other, but they pointed the same way — at a steeper 30-week
  average — and **both were then refused by the same RS control**, below. Two
  independent searches over this detector produced two momentum proxies, which
  is the finding, not a coincidence.

#### A rule tightened mid-run, and what it retracted

`tight_breakout` first printed **SHIP** on "stability median of top 1 eligible
IS cell". A median of one is the primary number reported twice and called
agreement. The harness now requires **three** eligible cells before the
stability check means anything, and says `UNTESTED` otherwise.

Changing a rule after seeing a result is normally the thing pre-registration
exists to prevent. This is defensible in one direction only: the amendment can
**demote** a verdict and can never promote one. It demoted two — `tight_breakout`
and `rwb_squeeze_thrust`, the latter having printed SHIP for weeks on two
eligible cells.

#### The RS control, which inverted both of my predictions

Both winning cells lead with a steeply rising 30-week average, which is close to
what `rs_rating` measures directly, and the grid's bar was the detector
*unfiltered* — so it cannot tell "these thresholds find something" from "these
thresholds are a slow proxy for momentum". This project already carries that
exact refutation for that exact detector. Registered in
`docs/prereg/2026-08-01-detector-cells-vs-rs.md`, run by
`scripts/detector_cells_vs_rs.py`, held-out block only, every arm holding the
same names-per-date on the same dates:

| detector | cell | rs-within | rs-universe | verdict |
|---|---|---|---|---|
| `ema_stack_launch` | **+3.23** | +0.71 | −1.89 | **+2.52 clear — written in** |
| `weinstein` | +1.81 | **+3.64** | +3.30 | **−1.83 — not written in** |

`rs-within` is the sharp arm: the same count per date taken by `rs_rating`
descending from **that detector's own** triggered records.

**I predicted the opposite of what happened, on both.** I expected
`ema_stack_launch` to fail — it is the detector already caught being an RS
proxy, and its cell keeps 0.36 % of firings — and expected `weinstein` to
survive because three of its four conditions restrict how far the stock has
already run. Instead the thin momentum-led cell is 2.52 clear of RS, and
`weinstein`'s cell **loses to simply sorting its own signals by relative
strength**, which the app can already do for nothing.

#### The same control, turned on the promotion that had already shipped

Registered as an addendum to the same file, then run. The rule under test is
`min_promote_slope_pct = 3.5` from `17c3fd8` — a different rule, measured on the
detector's own bucket, and **live in production**.

| | promoted cohort | rs-within | difference |
|---|---|---|---|
| in sample | +2.21 | +2.09 | +0.13 |
| **held out** | **+2.42** | **+7.62** | **−5.20** |

**Everything the promotion was originally measured on held up.** The cohort
really does score +2.42 held out against the +0.29 of the bucket it joined, and
folding it in really did move that bucket in both blocks. None of that was
wrong. What was never asked is whether it beat the free alternative — and taking
the same number of weinstein's *own* signals per date by `rs_rating` descending
scores **+7.62**. The rule is 5.20 behind sorting the very same signals by a
column the app already has.

Its condition was pure momentum: slope alone, nothing offsetting how far the
stock had already run. That is what a relative-strength proxy looks like from
the inside, and it is the second time in this project.

**Reverted, per the registered trigger — not kept with a caveat.**
`min_promote_slope_pct` is removed from the config rather than set to an inert
default, so it cannot be switched back on from YAML. On `reports/2026-07-31` the
rule was live on **29 of 244** `stage_2_early` signals: LB, HAFN, IMO, SKYT,
APA, OXY, CHRD, PTEN, TNK, CNQ, SU, CF, PBR, MEOH, NEXA and others — a list
whose energy weighting is itself a hint that the rule was buying a trend, not a
base.

#### What survives, and is not implemented yet

The control turned up a real interaction rather than only a refutation. On the
held-out block, taking the ~13 highest-RS **weinstein signals** each month scores
**+7.62**, while taking the top 13 of the **whole universe** by RS scores
**−0.71**. The detector is contributing — as a *filter under an RS ranking*,
not as a promoter. That is a different rule and it gets its own registered test
before a line of it is written.

#### RS is not monotone at the top, and that is worth its own line

Falling out of the control, on the held-out block — top-k of the whole universe
by `rs_rating`, excess against the same-date mean:

| k | 5 | 10 | 16 | 25 | 44 | 75 | 150 | 300 |
|---|---|---|---|---|---|---|---|---|
| excess | **−3.59** | **−3.32** | −0.49 | +0.88 | +2.43 | +3.08 | **+3.68** | +3.17 |

**The very highest-RS names lose.** It turns positive around k=25 and peaks near
k=150. That is Weinstein-consistent — the top of the RS list is the extended
end of Stage 2, which `2C_extended_advance` already names — and it is
independent corroboration for rejecting the ranking grid's "RS alone, K=10"
winner, a decision taken on other grounds.

#### What shipped

`ema_stack_launch` gained a promotion: a stack under **3.62 %** wide, a prior
pressure score over **53.3**, behind a 30-week average rising **2.92 %**, moves
up one rung. Config knobs on `EMAStackLaunchSetupConfig`, so it is a dial rather
than a constant.

Pricing the rung change hit one gap and the fix is stated rather than hidden:
the `follow_through` bucket depends on `up_week`, which the signal cache does
not store, so the effect was **bounded** — computed with `up_week` forced true
and forced false, the truth being between. Held out, every rung the promotion
touches improves or holds under both bounds (`actionable_now` +0.46 / +0.01,
`near_actionable` +0.05 / +0.96); in sample three of four do, the exception
being −0.13 on 21 records.

`extended_leader` is excluded from the promotion — **on the detector's own terms,
not on the numbers**. That phase exists to say "too far from the stack to act
on". Out of sample the cell's extended members scored +4.27, *above* the cell's
own +3.23, so the exclusion costs something, which is the only reason a
restriction chosen after the fact is worth trusting.

On `reports/2026-07-31` the promotion moves **10 of 1,806** `ema_stack_launch`
signals (0.6 %) — nine `follow_through` and one `extended_leader` now excluded:
CNK, LTH, PK, RHP, LAMR, HR, DYN, WST, CYRX, UA.

#### What is not being taken

`high_rs`'s highest-scoring in-sample cell (`vcp_score >= 0`,
`extension_above_sma50_pct <= 10.52`, `rs_score_6m >= 19.52`) scores **+3.06
held out** — better than anything except `ema_stack_launch`. It is ineligible:
zero cells cleared the in-sample release bar, and its own in-sample 3m median is
−0.87. The eligibility bar is part of the registration, so the number is
recorded and not used. Taking it would be reading the held-out block to choose.

A detector that fails does **not** leave the pipeline. It stops contributing to
the score and stays as context.

### `stage_quality_score` ranks backwards

The old note here said it was "a label, not a score". That was too kind. Rank
correlation between the field and the same-date excess **within** a substage, on
levels carrying ≥100 records in both blocks:

| substage | levels | IS | **OOS** | n IS | n OOS |
|---|---|---|---|---|---|
| `1C_pre_breakout` | 14 | **−0.60** | **−0.66** | 8,121 | 6,048 |
| `2B_healthy_advance` | 7 | −0.50 | −0.18 | 11,124 | 7,039 |
| `3B_confirmed_distribution` | 19 | −0.41 | −0.27 | 21,090 | 10,793 |
| `1B_mature_base` | 36 | −0.36 | −0.41 | 10,883 | 10,015 |
| `4B_decline` | 4 | −0.40 | −0.40 | 13,373 | 7,120 |
| `2D_advance_consolidation` | 6 | −0.14 | +0.49 | 10,086 | 4,428 |
| `2C_extended_advance` | 7 | +0.64 | +0.14 | 15,271 | 7,395 |

**Five of seven negative in both blocks**; one flips; the only one positive in
both is +0.14 held out, which is noise. Inside `1B_mature_base` the top value
100 scores −1.75 in sample and **−4.61 held out** across 975 / 1,021 records.

**One reading makes all of it coherent, and the code already agrees with it.**
The field says how strongly a name exemplifies the stage it was put in — and
exemplifying a bad base more clearly is still a bad base.
[stage_classifier.py:793](../src/stock_scout/pipeline/stage_classifier.py:793)
divides it by 100 and calls the result `confidence`. It is confidence in the
classification, never a claim about the stock.

It is also not one quantity. Stages 1 and 3 set it from a continuous
`range_quality` (`1C` takes 89 distinct values, `1B` 86); stages 2 and 4 set it
from a base plus fixed bonuses (`4C_weak_rally` takes **two** across 4,204
records, `4B` five).

#### The one place it had teeth

`scorer.py:582` added **+4 to `focus_score`** for stage 1 with
`stage_quality_score >= 65` and any accumulation / long-base / EMA-stack phase.
Pre-registered in `docs/prereg/2026-08-01-stage-quality.md`, run by
`scripts/stage_quality_gate.py`:

| | fires on | A (≥65) | B (<65) | **A − B** |
|---|---|---|---|---|
| in sample | 15,158 of 22,414 (68 %) | −1.02 | −0.19 | **−0.83** |
| **held out** | 13,264 of 18,697 (71 %) | −1.65 | −0.98 | **−0.68** |

Every record it fired on is `1B_mature_base` or `1C_pre_breakout`. **The names
it selected did worse than the ones it passed over, in both blocks.** The
diagnostic sweep is uniformly negative and *worsens* as the threshold rises —
−0.68 at 65, −1.59 at 75, **−1.72 at 80** held out — so it was never a mis-set
number. **Deleted, not inverted**: inverting would fit a rule to the dates that
just judged the old one.

On `reports/2026-07-31` the bonus was live on **343 of 2,097 rows** (200 `1B`,
143 `1C`) and put **19 of them inside the focus top 50**, at ranks 5, 9, 12, 13,
14, 15, 16, 18, 19 and 20 among others. Only 2 were at the 100 cap.

#### What else moved, on the sign table alone

* The built-in **"Weinstein — Stage 2 Breakout" screen sorted by it descending**
  ([savedScreens.ts:191](../web/src/lib/screener/savedScreens.ts:191)). It keeps
  `2A_fresh_breakout` and `2B_healthy_advance`, and inside 2B the field is
  −0.50 / −0.18 — so the screen was putting the worse names first. `rs_rating`
  leads now.
* **`secularRecoveryRank` dropped its `quality * 0.35` term**
  ([DashboardView.tsx](../web/src/components/DashboardView.tsx)). That list is
  `1C_pre_breakout`, the worst row in the table.
* Renamed **"Stage quality" → "Stage fit (not a ranking)"**, with the
  correlations in the tooltip. The number stays visible and filterable; it stops
  advertising an order it does not have.

### Ranking Stage 2: the objective was wrong, and no arm survives changing it

Registered in `docs/prereg/2026-08-01-stage2-ranking.md` with **both objectives
declared before running**, because the day's earlier work had shown they
disagree. Run by `scripts/stage2_ranking_grid.py`.

* `excess` — the per-trade number every ranking decision in this file was made on.
* `excess_per_risk` — the same divided by the distance to the 30-week line,
  which is where a Weinstein stop goes. Assumes fixed-fractional risk sizing, so
  a 5 % stop earns four times the position of a 20 % stop. That is what
  Weinstein and this app's `RiskRewardCalculator` both assume.

**The two objectives rank the arms almost in reverse.** Held out, K=50:

| arm | `excess` | `excess_per_risk` |
|---|---|---|
| incumbent (shipped blend, stage 2) | **+3.37** | +0.099 |
| `rs` | +2.81 | +0.210 |
| `near-line` (ext 0-5 %, RS-ranked) | +2.12 | **+0.636** |

The incumbent is best per trade and worst per unit of risk. `near-line` is the
reverse. Nothing about that is a rounding difference — it is 6.4×.

#### Nothing ships, and the reason is a regime split rather than noise

The in-sample pick was `rs` at K=25. It cleared the primary, coverage,
stability and raw-excess criteria — and then failed a fourth: it beats the
incumbent on **17 of 36 held-out dates**, a minority, with a median date gap of
**−0.050**. Its entire held-out margin is one month; remove that single date and
+0.078 becomes **+0.005**.

That fourth criterion was **not** in the registered list, and adding it after
seeing the result needs a defence. The defence is that it is not a new standard:
`detector_grids._release_grade` has enforced a date-majority rule all along, and
omitting it here was an oversight rather than a choice. It can only demote.
*This is the third robustness amendment in one day, all in the same direction —
the grids I write are systematically too permissive about results carried by few
observations, and that is worth naming.*

With it applied, the table separates cleanly into two families that **swap
places between blocks**:

| family | in-sample date win rate | held-out date win rate | held-out median gap |
|---|---|---|---|
| `rs`, `weinstein-rs` | 50-60 % | 39-56 % | mostly **negative** |
| `near-line`, `near-line-blend` | 39-49 % | 44-**69 %** | up to **+0.601** |

`near-line` at K=50 beats the incumbent on **69 % of held-out months**, median
gap +0.601 — and loses on a majority of in-sample months. **That is not
overfitting**, which would be the opposite pattern. It is 2016-2022 and
2023-2025 disagreeing.

So the registered procedure refuses everything, correctly: no arm is both good
in sample and robust out of it. The near-the-line result is real for the recent
block and cannot be adopted from a run that would have to read the held-out
block to choose it.

**The finding that outlives this run** is not any arm. It is that
`excess_per_risk` and `excess` disagree by 6× on the same data, and every
ranking decision recorded above this line was made on `excess` alone.

### Risk and corporate actions

12 names reach `m_and_a_high_confidence` and are dropped outright; that works.
**48 reach `m_and_a_medium_confidence` and stay**, and on 2026-07-28 three of the
top four by score were in that group — including ACA at 82.9, an agreed $8.5bn
all-cash takeover. The screen was leading with dead money.

The user's hypothesis that a **collapse in daily range** is the discriminator is
confirmed, and its shape is now measured. Ratio of ADR over the last 20 bars to
ADR over bars −150..−60, on 500 randomly sampled healthy candidates and the 47
medium names with enough history:

| ratio threshold | healthy below | medium below |
|---|---|---|
| 0.30 | 0 / 500 | 14 / 47 |
| **0.50** | **0 / 500 (0.0 %)** | 16 / 47 (34 %) |
| 0.60 | 1 / 500 (0.2 %) | 18 / 47 (38 %) |

Healthy percentiles: 1 % 0.66, 5 % 0.76, 10 % 0.80, median 0.98. Medium median
**0.81**.

**That table is one date, and one date was misleading.** Held out across 120
month-end dates and 198,086 liquid ticker-dates, `ratio < 0.50` fires on
**0.91 %** of everything — and on **5.60 %** in 2020 alone, where it is reading
the post-March volatility crush rather than a wave of takeovers. Its forward
3-month dispersion is 23.41 against the universe's 24.0, so the flagged names
are still behaving like ordinary stocks. **The 0.50 threshold is rejected.**

What survives is narrower: a **20-bar pin** — `adr20 < 1.0 %` *and*
`ratio < 0.25`. Chosen on in-sample dates only, then applied unchanged:

| | n | tickers | sd fwd 3m | universe |
|---|---|---|---|---|
| in-sample 2016-2022 | 19 | 9 | **6.34** | 22.9 |
| **held out 2023-2025** | 32 | 14 | **8.15** | 25.8 |

Dispersion is the right test, not excess return: a real target converges on a
contracted price, so its outcome is small **and low-variance**. Over ten years
this fires 43 times across **18 distinct tickers**, and nearly every one is a
named deal — FOR, UPBD, TXNM, SPWH, ROG, TSEM, CPRI, CCRN, PRA, GTLS, EA, IMXI,
HOLX, BHF, EXAS, SEMR, CFLT, TASK.

It catches ACA and the shipped 60-bar pin cannot, because ACA's 60-bar window
still contains the pre-announcement price (in-band 20.0 %, ADR-60 2.23) while
its 20-bar range has already collapsed to 0.43 % from 3.03 %. The two tests
catch different **phases** of the same event.

*Two corrections on record.* An earlier reading put the medium group's median
ratio at 0.13; that sample was 14 hand-picked names from the top of the score
list and was biased — 0.81 is the honest number. And I proposed `ratio < 0.50`
as a standalone route to `high` before measuring it on more than one day; the
holdout above is what retracts it.

*What the rule does not license.* The excess-return sign is unstable — +2.21
in-sample, −4.83 out — because the early block is full of deals that **broke**
(UPBD, ROG, TXNM/Avangrid all terminated) and those stocks popped. The stable
property is dispersion. So this says "the outcome here is contractual, not
technical", which justifies taking the name out of a stage-analysis screen. It
is **not** a short signal.

**Why the ratio and not the level.** An absolute ADR floor cannot work: utilities
sit under it permanently (SO 1.79, O 1.58, ED 1.87), which is why 27 of 36 pinned
names were utilities. The ratio separates them cleanly — SO 1.11 against ACA 0.14.

### The two lines on the chart — stop and trigger

*"popravi gdje su stopovi i triggeri u chartovima da budu na logičnim mjestima
jer su negdje ogromni rasponi."* The user was reading the symptom off the
y-axis; the cause was in the levels, and it was a different cause on each line.

**Stops, shipped `eabba14`.** On `reports/2026-07-31`, of 2,097 candidates
carrying an invalidation level the widest sat **98.8 % below price** (DAVE at
372.69 with a stop at 4.33) and the tightest **281.9 % above** it. Nine of the
ten worst were `crash_base_stage1`, anchoring on the five-year base low — the
right level while price sits in the base, meaningless once it has run. One
bound in the scorer, after every detector has spoken:

| | before | after | | before | after |
|---|---|---|---|---|---|
| `crash_base_stage1` | 69.8 % | **25.0 %** | `long_base_launch` | 27.2 % | **25.0 %** |
| `ema_stack_launch` | 13.3 % | 13.3 % | `accumulation_base` | 12.3 % | 12.3 % |

p95 60.8 → 25.0, max 98.8 → 25.1, min −281.9 → 0.9. Two setups change, **eight
are bit-identical**.

**Triggers, shipped 2026-08-01.** Same run, the triggers spanned **−54.9 % to
+310.6 %** and 355 of them sat *below* the price — a green entry line under the
candles, for a level the stock cleared long ago.

Two findings, and only the first is a bug:

1. `crash_base_stage1` wrote `tl.line_value or resistance or base_high`, and
   the `or` chain **never fell through**: the trendline supplied the trigger in
   **146 of 146** crash bases and sat below price in **131** of them, median
   25.4 % below. A trendline drawn off the crash high keeps descending, so on a
   base 139 weeks old it has fallen through the base itself. ATAI printed 3.89
   against a price of 7.18 while its own base high stood at 7.22, and its own
   `resistance_breakout` feature already said the level was gone. It now takes
   the **nearest level still overhead**. Named moves: ATAI 3.89 → 7.22,
   ABSI 3.93 → 11.62, OUST 21.51 → 49.84, OKTA 79.04 → 157.00.

2. The rest were real levels that were simply off the chart. **A trigger cannot
   be clamped the way a stop can** — a stop pulled to 25 % is still a decision
   somebody could make, a trigger moved to a round number is a price at which
   nothing happens. So the bound withholds instead: pass the level through or
   return `None`, and let the per-setup breakdown keep what the detector said.

**The bound is the chart's reach, not a percentage, and that distinction was
measured rather than assumed.** A flat band of [−15 %, +50 %] would have dropped
**99 perfectly good levels** — AOSL wanting 48.04 against a 52-week high of
53.32, GENI wanting 13.50 against 13.55 — because a level inside the year the
chart draws costs the axis nothing. The ones that actually broke it were
*outside* that year: MLKN at 30.44 against a 52-week high of 23.60, WPP's green
line at 82.99 against a price of 20.21. Ceiling = 52-week high + 10 % (a
breakout to a new high sits just over the old one) or price + 25 %, whichever
is higher; floor = price − 15 %.

| | before | after |
|---|---|---|
| whole run, min → max | −54.9 % → +310.6 % | **−14.1 % → +214.6 %** |
| triggers below price | 355 | **221** (the rest are levels just cleared) |
| `crash_base_stage1` median | **−25.4 %** | **+16.2 %**, none below price |
| `glb` max | +310.6 % | **+67.1 %** |
| axis stretch past the 52-week high | max **3.04×**, 5 rows past 1.5× | max **1.18×**, none past 1.5× |

113 levels change and 32 of 2,097 (1.5 %) are withheld. **Seven setups are
bit-identical**: `accumulation_base`, `guppy`, `high_rs`, `long_base_launch`,
`minervini`, `tight_breakout`, `weinstein`.

`trigger_level` feeds no score and no backtest — it reaches the chart, the
report, Telegram, the CSV and the `price_crosses_X` alert. So this is a
correctness-and-display change measured on the run, not an edge claim, and it
carries no pre-registration for that reason. What it does require is that the
three surfaces agree, which is why the scorer now computes both headline levels
**once** and the alert quotes the same number the row carries.

### Things that were believed here and are not true

Kept so they are not proposed again.

- **"A fresh Stage 2 behind a steep 30-week MA is a buy, not a maybe."** Mine,
  shipped in `17c3fd8` and **reverted the same day**. Every number behind it was
  right — +2.42 held out against the +0.29 of the bucket it joined — and it
  still lost to taking the same count of weinstein's own signals by `rs_rating`
  (+7.62). Slope alone, with nothing offsetting how far the stock had run, is a
  relative-strength proxy wearing a Weinstein label.
- **"`stage_quality_score` is a label, not a score."** Mine, and too kind. It
  ranks *backwards* — negative in both blocks in five of seven substages, worst
  at `1C_pre_breakout` (−0.60 / −0.66). It measures confidence in the
  classification, which is why exemplifying a bad base more clearly reads as
  higher "quality" and does worse.
- **"`STAGE_AVOID` should become a penalty in the blend."** Mine, in the
  backlog. Inert where it was aimed — nothing in `STAGE_AVOID` is stage 2, and
  the blend only ever orders stage 2. Aimed at the screen instead, exclusion
  helps in sample at every K and **flips to −0.49 held out** at the K the search
  picked. The verdict ships as a badge; the ordering does not move.
- **"Top-25 by RS inside 2B/2C is the pick."** Mine, before the grid. The grid
  says +5.65 against +6.18 for no restriction at all. The stage filter costs a
  little. The restriction is redundant rather than wrong — an RS-ranked top ten
  never contains a 1B/4A name anyway.
- **"`ema_stack_launch` was rescued to +2.59."** Conditioned on RS ≥ 90 it is
  −0.64 *below* simply taking all high-RS names. The rescue was an RS effect,
  not the detector.
- **"Deeper history buys edge."** The three-arm result was retracted by the
  first holdout.
- **"The book's four breakout conditions will hold out."** None of them do.
- **Exit rules** — the hypothesis was mine and the measurement rejected it.
- **"Price alone can never justify a high-confidence M&A call."** True for the
  absolute ADR level, false for the ratio, per the table above.

---

## Querying a finished scan from the command line (2026-08-01)

The nightly's `candidates.json` is ~2,100 names by 135 fields, **39 MB** — too
large to read, so it was effectively write-only to anything but the browser.
`scripts/ask_scout.py` puts DuckDB in front of it: a filtered query over the
snapshot costs **1.6 s**, and joined against `ohlcv_daily` (27.2 M bars) **3 s**.

**The personas were already written — in TypeScript.** Twelve trader presets
live in `savedScreens.ts` and run client-side only. They are now also in
`src/stock_scout/screener/personas.py`, plus two the data already supported and
nothing exposed: Eric Wish's Green Line Breakout (`glb` is literally his rule)
and his Blue Dot. Fourteen in total.

**They are written to the published rules, not copied from the UI**, and each
declares `stricter_than_ui` / `looser_than_ui` / `omitted`, printed above every
result. CAN SLIM's `C` and `A` legs are named as uncheckable rather than faked —
there are no fundamentals in the scan.

Two measurements came out of building it.

**`primary_setup` was hiding 44% of the Minervini names.** It records which of
our twelve detectors scored highest, which is an artefact of our ranking, not a
criterion of Minervini's — so the faithful template does not filter on it. On
2026-07-31: the browser screen returns **199**, the eight-leg template **354**,
and the overlap is **199**. The six added legs reject *nothing* the browser
accepts, because our `minervini` detector already implements the template
internally. The whole difference is 155 textbook trend-template stocks whose top
detector happened to be `guppy` (EVC), `ema_stack_launch` (DELL) or
`crash_base_stage1` (FBRX).

**Weinstein's stated 2x breakout volume is where his screen actually narrows.**
174 names met stage/substage/Mansfield/extension; 18 also cleared 1.4x (what the
browser asks); **4** cleared his 2x. The 30-week-slope leg removes 3 of 174 — it
is nearly implied by the Stage 2 classification, kept only because he states it
separately and the classifier is not frozen.

**The trap this layer had to be built around:** a window query over
`ohlcv_daily` for "volume dried up after a spike" is led by `FINA` at rvol
133,745 — a delisted shell whose average volume before the print was ~zero.
`bars` and `hist` are therefore restricted to tickers in the report, and that is
a correctness condition, not an optimisation: the scan is what applies the
liquidity filter. Pinned in `tests/unit/test_ask_scout.py`, which also asserts
the unjoined query still reproduces the trap.

**None of this is evidence and none of it ranks.** A persona is a transcription
of what a trader says they look for — untested on held-out data, outside
`headline_ranking` and `focus_blend`. The freeze in
[the objective](prereg/2026-08-01-the-objective.md) is untouched.

Field dictionary, SQL recipes and the traps: `.claude/skills/scout-query/SKILL.md`,
with `AGENTS.md` pointing Codex at the same text.

---

## The paths exist: `deep_2026` can now be scored on R (2026-08-01)

The instrument the objective decision waits on is built. `deep_2026` stored
three endpoints and no path, so a stop-out could not be detected; it now has
`n1/n2/n3.paths.json.gz` beside the caches — **178,164 of 178,164 signals have a
path, 0 tickers missing**, 62 MB, **407 seconds** for all three. The 29-minute
estimate was pessimistic by 4×. Nothing was re-run: no detectors, no scoring.

Run against a **copy** of the store in scratch, which required adding `--config`
to `scripts/enrich_paths.py` — it called `load_config()` with no argument, so it
could only ever open the live one. The store is read-only either way, but the
rule exists because a reader holding the file while the nightly writes is how
2026-07-30 ended with an unreplayable WAL. Verified before the run that the
config resolved to the copy and not the live path.

**The paths agree with the endpoints, with one bounded exception worth naming.**
Across ~534k comparisons the p99 disagreement is `4.96e-06` — the 5-decimal
rounding `PRICE_DECIMALS` applies, and nothing else. But **1,088 comparisons
(0.20 %) across 29 tickers disagree by more than 1e-4**, worst VICI at 0.31 and
TRMD at 0.19. The names are the tell: NTR, OTIS, TAK, OWL, VST, SUZ, TRMD, NVT,
WH, VICI — dividend payers, ADRs and spin-offs, which is exactly the `basis`
conflict class already documented for this store. The caches were written
2026-07-29 and the paths today, and those rows changed basis in between.

The consequence is a rule, not a caveat to remember: **an R computed from paths
must take its exit from the path too**, never mixing a path-derived stop with a
cache-derived `fwd`. For 29 names the two describe different series, and the
mixture would be a third thing that is neither.

Still true, and still the reason nothing ranks yet: the paths are **closes
only**, so intraday stop touches are missed and stop-outs are **under-counted**;
and the stop is **static** where a real Weinstein stop trails. Version one is a
floor on how bad the tight-stop names are, not a verdict.

---

## Open, each with the next measurement named

1. ~~**Adopt the re-run's winner as the headline ranking?**~~ **Settled
   2026-08-01.** The grid's winner was rejected and the incumbent blend
   restricted to stage 2 shipped instead: +3.22 held out against +2.78, beating
   the 5,720-cell argmax winner's +3.17 while scoring +1.30 in sample against
   its +6.78. See the section above.
2. ~~**`stage_quality_score` does not rank.**~~ **Settled 2026-08-01, and it is
   worse than "does not rank" — it ranks backwards.** See the section below.
   What remains open is narrower and registered: *does the phase condition
   alone (accumulation / long-base / EMA-stack) deserve a focus bonus, and in
   which direction?* The whole phase-true stage-1 cohort scores −0.84 in sample
   and −1.52 held out, so the answer may be "neither".
3. ~~**Ten detectors have never had a threshold grid.**~~ **Seven now do** — see
   the section below. Two passed the grid; **one passed the RS control and
   shipped** (`ema_stack_launch`), the other lost to sorting its own signals by
   relative strength and did not (`weinstein`). *Next: the remaining five
   without a grid — `minervini`, `ema_cross`, `long_base_launch`,
   `crash_base_stage1` and `guppy` (the last has an old grid under the retired
   median bar and deserves a fresh one). And the weinstein promotion shipped in
   `17c3fd8` has never faced the RS control; it should.*

   **No re-run is needed and the old note saying otherwise was wrong.** Checked
   2026-08-01: `deep_2026` already carries `setup_raw_features` for **all
   twelve** detectors on all 178,164 records — `minervini` and `weinstein` on
   100 % of rows, `high_rs` on 36 % because it fires less often. The
   `--keep-all-raw-features` re-run was thought necessary because
   `build_calibration_report` loads only `guppy_raw_features`. That is a
   limitation of the reader, not of the data, and it costs one function instead
   of a 2h40m pass.
4. ~~**The 20-minute night.**~~ **Met, 2026-07-31: 21.6 minutes.** The first
   night after the competing app was switched off ran **1,294 s** against
   2,019 / 2,084 / 2,102 s for the three before it — a 38 % drop, which
   confirms the Codex hypothesis outright. *Next: two more clean nights to
   confirm it holds, then the bar in the acceptance criteria can be marked met
   rather than met-once.*

---

## Ordered backlog

**Risk surfacing — the user's current request.** *"sve koji su označeni kao risk
izdvoji posebno u frontendu, tj. da ih ne prikazuje osim ako korisnik to ne
želi."*

1. ~~**A 20-bar pin in `data/corporate_actions.py`.**~~ **Landed 2026-07-29.**
   `adr20 < 1.0 %` **and** `adr20 / adr[-150:-60] < 0.25` reaches `high` on
   price alone, guarded by `adr20 > 0` and no zero-volume bar in the window
   (INHD shows ADR 0.00 against 17.18 prior — a halt or a bad bar, not a deal).
   The implementation reproduces the offline computation exactly: 13 firings on
   the run of 2026-07-28, no name missing and none extra, 603 unit tests green,
   ruff unchanged.

   The `ratio < 0.50` version I proposed on 2026-07-28 **is dead**: it fires on
   0.91 % of all liquid ticker-dates and on 5.60 % of them in 2020, and its
   forward dispersion is 23.41 against the universe's 24.0 — it was reading a
   volatility crush. The 0/500 that made it look decisive was one calm day.

   The rule that replaces it selects 32 out-of-sample rows at **sd 8.15 against
   a universe 25.8**, across 14 tickers that are all real deals, and it catches
   ACA — which the shipped 60-bar pin misses because ACA's 60-bar window still
   holds the pre-announcement price. It also rejects the utilities that defeated
   the absolute-ADR approach (SO 1.79, O 1.58, ED 1.87 all fail the floor).

   **Blocked until the deep pass finishes.** Six setups import
   `detect_m_and_a_from_price`, and the backtest's later windows spawn fresh
   workers that would import the changed module — putting a code change exactly
   on the IS/OOS date boundary.
2. ~~**`scoring/risk.py` as the single risk vocabulary.**~~ **Landed 2026-07-29**,
   together with `risk_level` / `risk_reasons` on `Candidate` and the removal of
   the 528 duplicate per-detector M&A flags (16.5 % of every flag in a run).
   Those flags turned out to be a *worse* verdict rather than a copy of the
   central one — the detectors call the price check without a benchmark, so
   their pin runs without its correlation condition and flags 40 utilities,
   closed-end funds and mortgage REITs the central check had cleared.
3. ~~**Frontend:** `useRiskFilter()`, segmented control
   `Bez rizičnih | Sve | Samo rizični (N)`, localStorage, red chip, and
   `Samo rizični` pulling `/api/runs/{date}/excluded`. Hidden by default.~~
   **Done 2026-08-01** — the control shipped in `45980c7`, but the last clause
   did not: `api.excluded()` existed at [api.ts:205](../web/src/lib/api.ts:205)
   and **no component called it**, so "Samo rizični" was showing 40 of 57.

   The two files do not overlap at all. On 2026-07-31: 2,097 candidates, 40 of
   them `elevated`, against **17 in `excluded.json`** — every one an
   `m_and_a_high_confidence` verdict, and none of them present among the
   candidates.

   **Those 17 are removed correctly, and their scores are the argument for the
   rule rather than against it.** APGE scored 83.7 on an **ADR of 0.25 %**,
   sitting 0.16 % below its 52-week high; the whole cohort runs ADR 0.19–0.52 %
   pinned within a fraction of a percent of the high. A stock frozen at the
   takeover price cannot move, so every tightness measure the scorer has reads
   it as a flawless base. The high score is the symptom — exactly what
   `price_pin` (`91c38f0`) was built to catch, and did.

   They are surfaced anyway because **an exclusion nobody can see is an
   exclusion nobody can check**. A misfiring M&A verdict would take
   high-scoring names and leave no trace anywhere in the UI.

   **Checked afterwards whether the ADR comparison has a hole, and it does
   not.** `_has_short_pin` already tests exactly the "recent range against this
   stock's own earlier range" idea — 20 bars against bars 61–150, firing on
   `adr < 1.0 %` **and** `ratio < 0.25`. Replaying that rule in SQL over all
   2,097 surviving candidates returns **zero** names it should have caught.
   Loosening to `ratio < 0.40, adr < 2.5` finds five — GSAT 0.19, CZR 0.24,
   ROKU 0.26, SLAB 0.32, IHS 0.36 — and **all five are already `elevated`**,
   labelled "price pinned like a deal, news unconfirmed". The two-tier design
   is already doing the work; no threshold was touched.

   What was missing was **visibility**: the detector computes `short_pin_ratio`
   and discards it, and the report keeps only `adr_pct` with nothing to compare
   it against. `ask_scout --history` now derives `adr_now` / `adr_prior` /
   `adr_ratio` on the same windows, with `min_volume_20` as the halt guard (a
   halted name gives a perfect ratio and means nothing — INHD, 0.00 against
   17.18). A test pins the windows to `MADetectorConfig` so the two cannot
   drift apart while sharing a name.

   The modes now partition the union: **2,057 hidden + 57 flagged = 2,114**,
   which is also the PREFILTER figure in the header. Verified in the browser
   across the full matrix — APGE present in `Sve` and `Samo rizični`, absent
   from `Bez rizičnih`. Two things followed:

   * **"Samo rizični" ignores the bucket filter.** Excluded names carry
     actionability `excluded`, which belongs to no bucket, and the default
     bucket is `actionable_now` — so keeping it would have hidden precisely the
     names the mode exists to show.
   * **The bucket "All" count now spans both files** (2,114, not 2,097), or the
     label would contradict the rows rendered beside it.

   The selection moved to [riskSelection.ts](../web/src/lib/riskSelection.ts),
   React-free like the screener filter engine next door, so the partition
   invariant is a test rather than a claim (`web/tests/riskFilter.test.ts`).

   *Not fixed here, and not caused here:* the page logs a hydration mismatch on
   the bucket control from `usePersistentState` reading localStorage after SSR.
   Confirmed pre-existing by stashing this change and reloading — identical
   error, with the old "Samo rizični 40".
4. **Report and Telegram omit `elevated`.** `candidates.json` keeps every row,
   always — tonight's decision has to stay auditable tomorrow.

**Then:**

6. Re-run the ranking grid on the fresh 2016+ cache; adopt or drop the winner.
7. Move the scheduled task to ~13:00 and re-measure the night. *System settings
   change — needs the user's explicit go-ahead.*
8. Detector threshold grids (open item 4).
9. `stage_quality_score` — define or rename (open item 3).
10. Criterion 17: the screener still filters the nightly artifact instead of
    querying the live store.
11. Audit the pipeline for other `tail(min(N, len))` fabrications. Fixed in the
    classifier's range windows; never checked elsewhere.
12. Retire the parquet cache from the scan path — 436 MB read and written every
    run, redundant with DuckDB.

---

## Acceptance criteria

Checkable. Do not mark the goal met on impression.

**Reliability**

1. `marketdata verify` green at the end of every nightly run. **Met.**
2. No silently partial data — a delta that cannot finish names the deferred
   tickers and `readiness` reflects it. **Met** (38 deferred, named, last night).
3. Seven consecutive unattended nights. **Streak 3.**
4. Every integrity check that can abort the nightly emits ticker+date samples,
   not just a count. **Met.**

**Speed**

5. Full cycle under **20 min**. **Not met — 31.6 min last night.**
6. `bulk_prewarm` under 60 s. **Met — 6.6 s.**

**Analytical honesty**

7. No fabricated windows. Every long-horizon field real or explicitly null.
   Done for the classifier's range windows; the rest of the pipeline unaudited.
8. Setup threshold retuning is evidence-based. **The machinery exists** (signal
   cache, `--stages-only`, strict holdout, pre-registration); ten of twelve
   detectors have not been through it.

**Frontend**

9. `npm run build` succeeds and `npx tsc --noEmit` is clean. The **production**
   build is the gate — `/runs/[date]/[ticker]` 404s under Turbopack dev while
   working in prod, so dev-only checks prove nothing.
10. Every sidebar route renders against a promoted run with zero console errors.
11. The ticker chart renders at every range including 20Y and Max, RS overlay on
    and off.
12. No dead end when the backend is down or a run is missing — a stated error or
    empty state, never an indefinite spinner.
13. Every mutating control in Settings reports its outcome, success or failure
    with a reason, never silence.

**Workflow**

14. The nightly ends with a promoted run and a digest that reaches the user; a
    failed night reaches them too, with the failing step named.
15. A forgotten Stooq download degrades, never breaks. **Exercised last night** —
    and the cost of that degradation is item 5.
16. Nothing reaches the outside world unless the user asked. Every send path
    routes through `send_message`, where the `--no-notify` guard sits.

**Interactivity**

17. A screener filter change re-queries the live store, under 1 s for the full
    eligible universe. **Not done.**

**Hygiene**

18. Unit tests green, ruff no worse than HEAD (baseline 59), `npx tsc --noEmit`
    clean, no runtime `data/` artifacts committed.

---

## Rules for autonomous sessions

- **Never send anything outward.** No Telegram, no email, no publishing. Always
  pass `--no-notify` to `run`. It is opt-in, so forgetting it means a scan
  messages the user — which is exactly what happened on 2026-07-25 before the
  flag existed.
- **Never delete** `DATA_Stooq/`, `data/market/*.bak`, or the reports history.
- Work stays in `Tralala - Copy2 - Copy`. **Never modify the original
  `Tralala` folder.**
- **Never use `scout.exe`** — it runs the original venv's old code. Always
  `.venv\Scripts\python.exe -m stock_scout.cli` with `PYTHONPATH` set to this
  folder's `src`.
- Never start a scan while another is running (`logs/ui_scan.pid.json`), and
  never run a backtest against the live store while the nightly can fire — copy
  the DuckDB file and pass `--config`. The copy path must reach `_worker_init`
  too, or the workers read the live store while main reports the copy.
- Backtests cannot edit `src/` mid-run: Windows `spawn` re-imports modules per
  pool worker.
- No new npm dependencies. Read `web/node_modules/next/dist/docs/` before
  writing Next.js code.
- Commit locally on `codex/stage-analysis`. Push there is authorised; **`main`
  is not to be touched.**
- **Measure before and after.** No performance claim without both numbers.
- One step per iteration, each with its own pre-registered prediction and
  retraction trigger. The result — *especially* when it refutes — goes into
  [MEASUREMENTS.md](MEASUREMENTS.md) before the next step starts.
