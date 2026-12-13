# Decision — what this project optimises, and why nothing ranks until it can

Written 2026-08-01. This is a **pre-commitment, not a measurement**. No grid was
run to produce it and none may be run against the ranking question until the
objective below is computable.

## The problem, stated

Every ranking decision recorded in `PRODUCTION_GOAL.md` was made on **`excess`** —
forward return minus the same-date all-liquid mean. Today's Stage 2 grid
computed a second objective, `excess / distance-to-30-week-line`, and the two
**disagree by 6.4×** on the same data, ranking the arms almost in reverse.

That is not a tie to be broken by picking the nicer number. One of them
describes what a person running this app actually experiences and the other does
not.

## Neither of today's two objectives is the right one

**`excess` is wrong because it assumes equal-dollar positions.** Weinstein sizes
off the distance to support and refuses trades needing too wide a stop. This app
already implements that: `RiskRewardCalculator` takes an account size and a risk
percentage and derives the position from the stop distance. Under
fixed-fractional sizing, portfolio return is `f × Σ Rᵢ`, not `Σ excessᵢ`. Ranking
on `excess` optimises a portfolio nobody here is running.

**`excess / risk` is also wrong, and the flaw is mine.** It credits a name with
its full 3-month forward return *and* a large position because its stop is
close — without ever checking whether that stop was hit. A stock 3 % above its
30-week average sized for a 3 % stop is near-certain to be stopped out on
ordinary noise long before the horizon. The measure counts the reward and
ignores the event that pays for it. That is why `near-line` looked 6× better:
the tighter the stop, the more the measure flatters it, and the more likely the
trade never survives to collect.

**So today's risk-adjusted result overstates its own case, and I am not adopting
it.** The direction — risk-first — is right for this method. The implementation
is not.

## The objective, defined

**Mean R multiple**, where `R = (exit − entry) / (entry − stop)`:

* entry — the close at the bar at or before the signal date, the existing
  `scripts/backtest.py:_fwd_returns` convention;
* stop — the 30-week average, bounded by `scoring/risk_levels.clamp_invalidation`
  to [1 %, 25 %] below entry. One rule for signals and for the baseline, so the
  two stay comparable;
* **if the path touches the stop before the horizon, `R = −1`.** This is the
  term both of today's objectives were missing;
* otherwise `R = forward return ÷ risk fraction`.

Excess is preserved: for each date, the mean R of the picked names minus the
mean R of all liquid names that date, under the same stop rule. Joins on
`(ticker, date)`, as always.

Under fixed-fractional sizing, portfolio return is proportional to mean R. That
is the whole argument for it.

## What is missing, and what it costs

`deep_2026` stores `fwd` as three endpoints — 1m, 3m, 6m — and **no path**.
Verified today: no drawdown, excursion or intra-horizon field exists on any
record. A stop-out cannot be detected from endpoints.

The machinery already exists and does **not** require re-running the backtest.
`scripts/enrich_paths.py` walks a cache that has already been produced and adds
only the forward close ratios — "no detectors, no scoring, no prefilter", which
were 91 % of the original 5h21m. It writes `*.paths.json.gz` beside the cache
rather than rewriting it, so the validated artifact is not touched.

`reports_benchmark/deep_monthly/` and `three_arm/` already have their paths.
**`deep_2026` does not.** That is the gap, and closing it is a build step, not a
search.

## The commitment

1. **No change to any ranking ships until mean R is computable and one
   pre-registered test has been run against it.** Not six. The 36 held-out
   monthly dates were used as an accept/reject surface **six times on 2026-08-01
   alone**, which is roughly a dozen independent quarters asked six questions.
   Whatever survived a seventh pass would not be believable.
2. **Everything ranked today stays exactly as it is.** The shipped headline
   ranking (incumbent blend restricted to stage 2) is not withdrawn: it was
   chosen on `excess`, which is the wrong objective, but replacing it on the
   strength of a measure I have just called flawed would be worse than leaving
   it.
3. **`near-line` is not adopted**, despite winning 69 % of held-out months. Its
   advantage is exactly the quantity the missing stop-out term would erode, so
   its result is the least trustworthy in the table, not the most.
4. Two caveats travel with the objective when it arrives, and are stated now so
   they cannot be quietly dropped later: the paths are **closes only**, so an
   intraday stop touch is missed and stop-outs are systematically
   **under-counted**; and the stop is **static**, while a real Weinstein stop
   trails. Version one is a floor on how bad the tight-stop names are, not a
   verdict.

## Prediction, written before the instrument exists

**I expect `near-line` to lose most of its advantage and possibly all of it**,
because the names it selects are the ones most exposed to the term being added.
I expect `excess` and mean R to agree more closely than `excess` and
`excess/risk` did — the 6.4× gap is largely an artefact of dividing by a small
floored denominator.

If mean R instead confirms `near-line`, that is a real result and it would be
the first thing today to survive a control designed to kill it.

---

## Addendum, same day: the stop rule breaks the baseline, not the picks

Written after building the instrument and **before computing a single R or
evaluating a single arm**. What follows is a specification defect found by
looking at the stop distribution alone. No outcome has been observed.

`deep_2026` now has its paths — 178,164 of 178,164 signals, entry closes
included. Placing the pre-registered stop (the 30-week average, clamped to
[1 %, 25 %] below entry) on those entries gives, on the held-out block:

| stage | n | 30-week average at or above entry |
|---|---|---|
| 2 | 21,462 | **5.1 %** |
| 1 | 18,697 | 49.9 % |
| 3 | 13,059 | 61.2 % |
| 4 | 11,595 | 79.5 % |
| **all** | **64,813** | **42.6 %** |

For a name trading *below* its 30-week average the rule asks for a stop above
the entry, and `clamp_invalidation` floors it at 1 %. A 1 % stop on a stock 15 %
under its 30-week line — the 10th percentile here — is hit almost immediately,
so R = −1 by construction rather than by evidence.

**This does not hurt the picks. It destroys the baseline.** Every ranking arm
under test selects Stage 2, where the rule is fine at 5.1 %. The comparison
baseline is *all liquid names on the same date*, which spans every stage and
takes the forced −1 on 42.6 % of its members. Excess R would then measure the
difference between a real stop rule and a broken one, and would be positive for
almost any selection at all.

The objective survives; the baseline does not. Fixing it means choosing one of:

1. **Same-stop baseline** — keep all liquid names, but give the baseline the
   same *risk fraction* the picked name got that date, so sizing is held
   constant and only selection varies.
2. **Eligible baseline** — restrict the baseline to names where the stop is
   meaningful (price above the 30-week average), i.e. compare against the
   universe a Weinstein trader could actually have bought.
3. **Fixed-fraction stop** — abandon the 30-week line as the stop and use a
   constant percentage, which makes R proportional to return and collapses back
   toward the `excess` already on record.

I am **not choosing between these unilaterally**, because the choice moves the
answer and today has already shown me amending my own rules three times in one
direction after seeing numbers. It is recorded here, before any result exists,
so whichever is picked is a commitment and not a fit.

**Prediction stands unchanged from above**: `near-line` should lose most of its
advantage. Adding the baseline fix does not touch that, since near-line's
advantage came from dividing by a small denominator on the *picked* side.

---

## The choice, committed before any R is computed

**Option 2: the baseline is every *eligible* name that date.** Eligible means
the 30-week average sits below the entry, so the stop the objective defines
actually exists for it. Written and committed before running.

The reason is that it is the only one of the three that **adds no free
parameter**. The eligibility condition is not a threshold I picked: a name whose
30-week line is above its entry cannot be given that stop at all, so excluding
it is definitional. Option 1 needs a mapping (whose risk fraction, when a date
has many picks), option 3 needs a percentage — and choosing a number after
looking at the data is the exact failure this document exists to prevent.

Feasible: **median 1,063 eligible names per held-out date**, minimum 403, 37,179
of 64,813 records (57.4 %).

Everything else is inherited rather than chosen, from
`scripts/stage2_ranking_grid.py` and `a77f4c7`:

* arms — the existing six: `incumbent`, `rs`, `weinstein-rs`, `near-line`,
  `near-line-blend`, `weinstein-near-line`; all select within Stage 2;
* portfolio sizes — 10, 25, 50, 100;
* horizons — 3m and 6m, scored and then averaged, as `a77f4c7` did;
* blocks — IS = `n1`+`n2`, OOS = `n3`, joined on `(ticker, date)`;
* `RISK_FLOOR_PCT`, `NEAR_LINE_MAX_EXT` and the blend weights unchanged.

R itself: `risk = clamp(1 − sma_30w/entry, 1 %, 25 %)`; **if the path's minimum
before the horizon touches `1 − risk`, R = −1**; otherwise
`R = (path[horizon] − 1) / risk`. Exit and stop both come from the path, never
one from the path and the other from the cache's `fwd` — for the 29 basis-seam
tickers those are different series.

**Known cost, stated now:** this excess is **not comparable** to any excess
number already on record, because the baseline is no longer all-liquid. It will
also be **smaller**, since the baseline is itself trend-filtered. That makes it
a harder test, and it changes the question from "is Stage 2 better than the
market" — already known, already in the incumbent — to "does the ranking add
anything **beyond** the trend filter".

**Predictions, unchanged and restated before the run:** `near-line` loses most
or all of its advantage; `excess` and mean R agree more closely than `excess`
and `excess/risk` did. If mean R confirms `near-line`, that is the first thing
to survive a control built to kill it.

**This is the one test.** Not six.

---

## Result of the one test, 2026-08-01

**Nothing ships. No arm survived, including the one I expected to win.**

Held-out block `n3`, 36 dates, mean-R excess against the eligible baseline,
3m and 6m averaged. Two exit assumptions, same data, same arms:

| arm | K | R = −1 on stop | exit at breaching close | Δ |
|---|---|---|---|---|
| incumbent | 10 | −0.126 | +0.020 | +0.15 |
| rs | 10 | −0.426 | −0.335 | +0.09 |
| weinstein-rs | 25 | −0.006 | +0.081 | +0.09 |
| **near-line** | **10** | **+0.530** | **+0.049** | **−0.48** |
| near-line | 100 | +0.425 | +0.071 | −0.35 |
| weinstein-near-line | 10 | +0.016 | −0.417 | −0.43 |

**Under the rule as pre-registered, `near-line` wins enormously** — +0.656 over
the incumbent at K=10, stable across every K and both blocks. My prediction that
it would lose its advantage was, on the pre-registered rule, **wrong**.

**Then the idealisation turned out to be the flaw.** `R = −1` assumes a fill at
the stop. Measured on the same block: of 8,130 stopped-out Stage 2 positions,
**99.9 % realise worse than −1** if you exit at the close that breached it —
median −1.12, mean −1.29. That optimism is not shared evenly, because the arms
stop out at wildly different rates: **25 % for the incumbent, 74 % for
`near-line`**. Pricing it costs near-line −0.35 to −0.48 and *pays* the
incumbent +0.14.

Against the incumbent, held out, with the realistic exit: `near-line` +0.029,
−0.049, +0.009, +0.041 across K = 10/25/50/100. Zero, and one of them negative.

**So `excess/risk` and `R = −1` are the same mistake in two costumes.** Both
flatter a tight stop — the first by never checking whether it was hit, the
second by pretending the exit is free. The third measurement of the same idea
finally prices it, and the edge disappears.

**The wider result is worse than "near-line fails".** With the exit priced
honestly, *every* arm sits within ±0.1 of zero except `rs`, which is negative.
The incumbent itself scores +0.02. Against a baseline of eligible Stage 2-era
names, **no ranking rule here demonstrably beats picking at random from what the
trend filter already allows.**

Rule applied, as written above: when two defensible exit assumptions disagree by
half an R on the same 36 dates, that is not a result. **The incumbent stays,
unchanged, and the freeze holds.**

The instrument was worth building anyway: the paths are what made both the
answer and its refutation visible, and neither was visible from endpoints.
