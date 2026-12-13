# Pre-registration — how should Stage 2 be ranked?

Written 2026-08-01, **before this grid runs**. Two loose ends from today are the
same question and are tested together rather than separately.

## The two loose ends

1. **Weinstein as a filter under an RS ranking.** Falling out of the control
   that reverted the promotion: the ~13 highest-RS **weinstein signals** per
   month score **+7.62** held out, while the top 13 of the *whole universe* by
   RS score **−0.71**. The detector looked like it contributes as a filter, not
   as a promoter. Never tested on its own terms.
2. **Proximity to the 30-week line.** Raw excess rises with extension (+3.98
   held out at 25 %+ against +1.28 at 0-5 %), but a Weinstein stop sits below
   the 30-week line, so **extension is the risk**. Per unit of it, the near-the-
   line band is best in both blocks and five times better held out (+0.43
   against +0.08).

Both are candidate answers to "what goes at the top of a Stage 2 list", so one
grid decides between them.

## Two objectives, both declared now

Declaring one after seeing the numbers would let me pick whichever flatters, and
today has already shown these two disagree sharply.

* **`excess`** — mean of the 3m and 6m excess against the same-date all-liquid
  mean. The per-trade number.
* **`excess_per_risk`** — the same divided by `max(3.0, distance_to_30w_sma_pct)`.
  This assumes **fixed-fractional risk sizing** — a constant fraction of equity
  risked per position, so a name with a 5 % stop gets four times the position of
  one with a 20 % stop. That is what Weinstein and this app's own
  `RiskRewardCalculator` both assume, and it is the only reading under which the
  two objectives are comparable. The 3 % floor exists because nobody places a
  stop inside one week of noise.

**A rule must win on `excess_per_risk` to be adopted, and its `excess` is
reported alongside whether it helps or hurts.** The risk-adjusted number is the
one a person trading this actually experiences; the raw number is context.

## Population and split

`reports_benchmark/deep_2026`, records with `weinstein_stage == 2`.
IS = `n1`+`n2` (84 dates), OOS = `n3` (36 dates). Joins on `(ticker, date)`.
Extension read from weinstein's own `distance_to_30w_sma_pct` raw feature, since
`weinstein_ext_pct` is not in the cache.

## Arms

| arm | rule |
|---|---|
| **incumbent** | the shipped blend (`rs_quality` weights), stage 2, top K |
| **rs** | `rs_rating` descending, stage 2, top K |
| **weinstein-rs** | `rs_rating` descending among stage 2 records where `weinstein` triggered |
| **near-line** | stage 2 with extension 0-5 %, `rs_rating` descending |
| **near-line-blend** | stage 2 with extension 0-5 %, blend descending |
| **weinstein-near-line** | both filters, `rs_rating` descending |

K ∈ {10, 25, 50, 100}.

## Ship criteria — all three

1. **Primary.** The arm and K chosen in sample beat the incumbent **out of
   sample at the same K** on `excess_per_risk`, by at least **+0.05**. (The
   scale is different from raw excess: the incumbent's own held-out
   `excess_per_risk` is expected around +0.1, so +0.05 is roughly a 50 %
   improvement, not a rounding error.)
2. **Coverage.** At least 12 of the 36 held-out dates contribute at that K, and
   the arm holds positions on ≥80 % of its block's dates. A filter that empties
   the list in half the months is not a ranking.
3. **Stability.** The median of the top-3 in-sample cells, applied unchanged out
   of sample, also beats the incumbent. Fewer than 3 eligible cells means the
   stability check is **untested**, not passed — the amendment made to
   `detector_grids.py` earlier today, for the same reason.

## Retraction trigger

If nothing clears all three, nothing ships and the finding is recorded. In
particular, if `near-line` wins on `excess_per_risk` but its `excess` is
**negative** in either block, it does not ship regardless: a rule that loses
money per trade and is rescued only by position sizing is a sizing rule, not a
selection rule, and should be argued as one.

## Prediction, written before running

I have been wrong twice today and both times in the direction of trusting a
momentum-shaped rule, so:

**I expect `near-line` to win on `excess_per_risk` and to look bad on `excess`.**
That is what the descriptive cut already showed, and the reason to run a proper
grid is that the descriptive cut had no K, no stability check and no coverage
rule.

**I expect `weinstein-rs` to disappoint relative to its +7.62.** That number came
from a cohort sized by a *different* rule's per-date counts (~13/date), not from
a clean top-K, and today has twice shown that a striking number attached to a
thin, oddly-sized cohort does not survive being asked properly.

If `near-line` wins, the honest reading is that this project has been optimising
the wrong objective all along — every ranking decision on record was made on raw
excess.
