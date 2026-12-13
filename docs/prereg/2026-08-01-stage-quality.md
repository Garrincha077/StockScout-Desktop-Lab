# Pre-registration — does `stage_quality_score` deserve to be a score?

Written 2026-08-01, **before the gate test runs**. The sign table below is
already measured and is stated here as the motivation, not as a result of this
test.

## What is already measured

Re-run on `deep_2026` with the fixed routing (2D no longer pollutes 2B). Rank
correlation between `stage_quality_score` and the same-date excess, **within**
each substage, on levels carrying ≥100 records in both blocks:

| substage | levels | IS | **OOS** | n IS | n OOS |
|---|---|---|---|---|---|
| `1C_pre_breakout` | 14 | **−0.60** | **−0.66** | 8,121 | 6,048 |
| `2B_healthy_advance` | 7 | −0.50 | −0.18 | 11,124 | 7,039 |
| `3B_confirmed_distribution` | 19 | −0.41 | −0.27 | 21,090 | 10,793 |
| `1B_mature_base` | 36 | −0.36 | −0.41 | 10,883 | 10,015 |
| `4B_decline` | 4 | −0.40 | −0.40 | 13,373 | 7,120 |
| `2D_advance_consolidation` | 6 | −0.14 | +0.49 | 10,086 | 4,428 |
| `2C_extended_advance` | 7 | +0.64 | +0.14 | 15,271 | 7,395 |

**Five of seven are negative in both blocks.** One flips sign. The only one
positive in both is `2C`, at +0.14 held out, which is noise. Inside
`1B_mature_base` the top value 100 scores −1.75 in sample and **−4.61 held out**
across 975 / 1,021 records.

It is also not one quantity. Stages 1 and 3 set it from a continuous
`range_quality`, so `1C` takes 89 distinct values and `1B` takes 86; stages 2
and 4 set it from a base plus fixed bonuses, so `4C_weak_rally` takes **two**
(54 and 62) across 4,204 records and `4B` takes five. A field that is continuous
in half the stages and a five-valued label in the other half cannot be a
ranking, and the classifier itself already divides it by 100 and calls the
result `confidence` ([stage_classifier.py:793](../../src/stock_scout/pipeline/stage_classifier.py:793)).

None of that needs a new test. What follows does.

## The question this registers

`scorer.py:582` adds **+4 to `focus_score`** for
`focus_high_quality_stage1_base_bonus`: stage 1, `stage_quality_score >= 65`,
and any of the accumulation / long-base / EMA-stack phases. Counted on the
held-out block, that gate fires on **13,264 of 18,697 stage-1 records (71 %)**,
and every one of them is `1B_mature_base` (8,738) or `1C_pre_breakout` (4,526) —
the two substages with the most negative correlations in the table above.

**Does `stage_quality_score >= 65` identify better stage-1 bases, given the
phase condition it is already conjoined with?**

## Arms

Population: `deep_2026`, stage 1, phase condition true. Excess against the
**same-date** all-liquid mean, mean of 3m and 6m, joins on `(ticker, date)`.

| arm | rule |
|---|---|
| **A** | `quality >= 65` — the shipped gate |
| **B** | `quality < 65` — the complement it is chosen over |

## Criterion — one, because there is no parameter to fit

There is no search here: 65 is already shipped, and the only question is whether
it holds. **A must beat B by at least +0.25 excess in *both* blocks.** Anything
else and the bonus goes.

A threshold sweep over {50, 55, 60, 70, 75, 80} runs alongside and is
**diagnostic only**. It may not select a replacement threshold: doing so would
be fitting a number to the same dates that judged it. If some threshold looks
promising it goes in the backlog as its own pre-registered question.

## Prediction, written before running

**A loses to B in both blocks and the bonus is removed.** Within `1B` and `1C`
quality is anti-correlated at −0.41 and −0.66 held out, and the gate is a
threshold on exactly that quantity over exactly those two substages. I expect
the gap to be small in absolute terms — under a point — because 71 % coverage
means the two arms are not far apart in composition.

I also expect the sweep to show no threshold works, rather than a better one
higher up.

## What follows regardless of this test

Two changes rest on the sign table, not on the gate:

1. **`stage_quality_score` is renamed in the UI** to say what it measures —
   confidence in the classification — so nothing reads it as an ordering.
   Descending sort on a column labelled "Stage quality" currently surfaces the
   worse names in five of seven substages.
2. **`secularRecoveryRank` drops its `quality * 0.35` term**
   ([DashboardView.tsx:126](../../web/src/components/DashboardView.tsx:126)).
   That ordering is for `1C_pre_breakout`, which is the **worst** case in the
   table: −0.60 in sample, −0.66 held out over 14 levels.

Neither needs a fitted number and neither is contingent on the gate result.
