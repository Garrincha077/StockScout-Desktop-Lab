# Pre-registration — does the bottom decile damage the screen's ordering?

Written 2026-08-01, **before any grid runs**. Rule 1 is not negotiable.

## Why this is not the C5 that was planned

The backlog's C5 says: *"`STAGE_AVOID` u `focus_blend.py:45` je puki naglasak.
Postaje kazna u `candidate_blend_score`."* That was written before the stage-2
restriction shipped a few hours earlier, and it is now **provably inert**.

Counted on `reports/2026-07-31`: 248 of 2,097 candidates carry a `STAGE_AVOID`
substage — 235 `1B_mature_base` and 13 `4A_fresh_breakdown` — and **0 of them
are in stage 2**. They cannot be, by construction: `1B` is stage 1 and `4A` is
stage 4. `headline_ranking` draws only from stage 2, and it is the single
definition the report's top-10 and the Telegram focus list both read. A penalty
inside `candidate_blend_score` therefore cannot move either surface. Sizing one
with a grid would be theatre.

What is *not* inert is the screen. `CandidatesView` sorts by `score` descending
([CandidatesView.tsx:100](../../web/src/components/CandidatesView.tsx:100)), and
on that same run `STAGE_AVOID` names sit at ranks **28, 37, 79** — two inside
the first fifty, three inside the first hundred. So the surface the user
actually scrolls leads with names the measurements call the worst thing in the
app (`1B_mature_base`: −1.03 in sample, **−2.35 held out**, n=19,343).

That is the question worth a grid, and it is the one registered here.

## The question

Does removing or penalising `STAGE_AVOID` names improve the top-K of an ordering
by raw `score` — the screen's ordering — enough to justify changing it?

## Population and split

* `reports_benchmark/deep_2026`, unchanged.
* **In sample** = `n1` + `n2`, 84 dates, 113,351 records (11,532 `STAGE_AVOID`).
* **Held out** = `n3`, 36 dates, 64,813 records (10,286 `STAGE_AVOID`).
* Excess = forward return minus the **same-date** all-liquid mean. Joins on
  `(ticker, date)`, never on date.
* Objective = mean of the 3m and 6m excess.
* K ∈ {10, 25, 50, 100} — the screen's first page and a bit.

## Arms

| arm | rule |
|---|---|
| incumbent | top K by `score` |
| exclude | top K by `score`, `STAGE_AVOID` removed from the pool |
| penalty P | top K by `score − P` for `STAGE_AVOID`, P ∈ {5, 10, 20, 40, 80} |

## Ship criteria — all three, or nothing ships

1. **Primary.** The arm and K chosen in sample beat the incumbent **out of
   sample** at the same K, by at least **+0.25** excess.
2. **Coverage.** At least 12 of the 36 held-out dates contribute at that K.
   Thirty-six monthly dates are roughly a dozen independent quarters; a result
   resting on fewer is not a result.
3. **Stability.** The median of the top-3 in-sample cells, applied unchanged out
   of sample, also beats the incumbent. A search that only works at its argmax
   has found the argmax, not an edge.

## Retraction trigger

If the winner gains less than +0.25 held out, **or** flips sign between blocks,
nothing ships and the finding is recorded as a refutation. In that case the fix
is the one that needs no fitted number: the report already computes
`stage_note()` and marks a row `avoid`; the screen shows nothing. Surfacing that
mark is a visible-information change, not a ranking change, and does not need
this grid's permission.

## Prediction, written before running

**I expect nothing to ship.** `1B_mature_base` is genuinely bad as a
*population*, but only 3 of the screen's first 100 rows were one on a real
night, and a rule that touches three rows cannot move a top-K average by +0.25.
I also expect `exclude` to beat every graded penalty, because with so few
affected rows the penalty size is unidentifiable — any P large enough to matter
is equivalent to exclusion, and any P small enough to be a gradient does
nothing.

If I am wrong and a penalty wins cleanly in both blocks, that is the more
interesting outcome and it ships.
