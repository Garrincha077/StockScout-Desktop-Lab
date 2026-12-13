# Pre-registration — are the two SHIP cells anything more than relative strength?

Written 2026-08-01, **before the control runs**, and before either threshold is
written into a detector.

## Why this test exists

`docs/PRODUCTION_GOAL.md` already carries this refutation, in its own words:

> **"`ema_stack_launch` was rescued to +2.59."** Conditioned on RS ≥ 90 it is
> −0.64 *below* simply taking all high-RS names. The rescue was an RS effect,
> not the detector.

Both cells that passed yesterday's grid are threshold sets whose leading knob is
a steeply rising 30-week average:

| detector | winning cell | OOS |
|---|---|---|
| `ema_stack_launch` | `weekly_stack_width_pct <= 3.62`, `prior_pressure_score >= 53.3`, **`weekly_30w_slope_pct >= 2.92`** | +3.23 |
| `weinstein` | **`sma_30w_slope_pct_over_lookback >= 2.45`**, `weekly_vol_ratio >= 0.78`, `distance_to_30w_sma_pct <= 19.45`, `weeks_since_breakout <= 8` | +1.81 |

A 30-week average rising ~3 % over the lookback is not far from "this stock has
been going up", which is what `rs_rating` measures directly. The grid's bar was
the detector *unfiltered*, so it cannot distinguish "these thresholds find
something" from "these thresholds are a slow proxy for momentum". That is the
same mistake the quoted refutation records, and it would be the second time.

**Neither threshold gets written into a detector until this runs.**

## The controls

Held-out block only (`n3`, 36 dates). The cell's own held-out selection defines,
per date, how many names to take — call it `k_d`. Excess is against the
**same-date** all-liquid mean, mean of 3m and 6m, joins on `(ticker, date)`.

| arm | rule |
|---|---|
| **cell** | the winning threshold set, as the grid applied it |
| **rs-within** | the same `k_d` names per date, taken by `rs_rating` descending from records where **that detector triggered** |
| **rs-universe** | the same `k_d` names per date, taken by `rs_rating` descending from **all** records that date |

`rs-within` is the sharp one: it asks whether the thresholds add anything beyond
sorting the detector's own signals by relative strength — something the app can
already do for free.

## Criterion

A cell may be written into its detector only if it beats **both** controls held
out, by at least **+0.25**. Beating `rs-universe` alone is not enough: that only
says the detector's signals are better than the market, which the grid already
established.

## Retraction trigger

If a cell fails either control, it is not written in, and the finding is
recorded next to the quoted refutation as the second instance of the same
effect. The grid verdict is not thereby wrong — the cohort really does score
+3.23 — it just stops being attributable to the detector.

## Prediction, written before running

**I expect `ema_stack_launch` to fail `rs-within` and `weinstein` to survive it.**

`ema_stack_launch` fires 162,365 times and its cell keeps 579 held-out records —
0.36 %. A selection that thin, led by a momentum knob, on a detector this project
has already caught being an RS proxy once, is the likeliest place for the effect
to repeat.

`weinstein`'s cell carries three conditions that are not momentum —
`weekly_vol_ratio`, extension under 19.45 %, and a breakout under 8 weeks old —
and the last two are *restrictions on how far the stock has already run*, which
is the opposite of what an RS proxy would select. It keeps 1,556 held-out
records, four times as many.

If both fail, nothing is written in this round and the two verdicts stay as
recorded measurements with a named caveat.

---

## Addendum, written 2026-08-01 after the first run, before the second

The run above refused `weinstein`'s **grid cell**. It says nothing about
`weinstein`'s **shipped promotion** (`min_promote_slope_pct = 3.5`, commit
`17c3fd8`), which is a different rule measured a different way — on the
detector's own bucket, before and after folding.

That rule has never faced this control, and it should, because it is live. The
protocol is not re-opened: same arms, same `+0.25` bar, same held-out block.

**Population.** The cohort the promotion actually moves: `weinstein` signals
whose own sub-state is `stage_2_early` and whose 30-week slope over the lookback
is at least 3.5. The bucket is rebuilt with
`scripts/weinstein_gate_before_after.py`'s reconstruction, which already agrees
with `triggered_setups` on 99.99 % of records.

**Criterion.** The promoted cohort must beat `rs-within` — the same
names-per-date taken by `rs_rating` descending from `weinstein`'s own triggered
records — by at least +0.25 held out.

**Retraction trigger.** If it fails, the promotion is **reverted**, not kept
with a caveat. A rule that loses to sorting the same signals by a field the app
already has is not earning its place in the code.

**Prediction.** After being wrong in both directions last time I am less willing
to guess, so I will state the reasoning rather than a confident call: the
promotion's condition is *purely* a momentum threshold — slope alone, with no
offsetting restriction on how far the stock has run — which is structurally
closer to the `weinstein` grid cell that failed (+1.81 against +3.64) than to
the `ema_stack_launch` cell that passed, where two of three knobs cap width and
pressure rather than reward trend. **On that reasoning I expect it to fail.**

If it does, the honest reading is that two of my three shipped or proposed
weinstein rules were momentum in disguise, and the detector's real contribution
is smaller than this project has been assuming.
