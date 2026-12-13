# Pre-registration — grids for the last four detectors without one

Written 2026-08-01, **before these four cells run**. The harness
(`scripts/detector_grids.py`) and its rules were registered in `e3f6c92`; this
adds four entries to its `GRIDS` table and nothing else. The protocol is not
re-opened.

## Where the twelve stand

| detector | grid | verdict |
|---|---|---|
| `guppy` | `evaluate_guppy_grid` | insufficient_edge |
| `accumulation_base` | `evaluate_accumulation_grid` | insufficient_edge |
| `glb` | `detector_grids.py` | **insufficient_edge** — winner −0.59 held out against a bar of −0.28 |
| `rwb_squeeze_thrust` | `detector_grids.py` | **SHIP** — +1.20 held out against −1.08, stability +1.05 |
| `weinstein` | `detector_grids.py` | **SHIP** — +1.81 held out against +0.16, stability +1.55 |
| **`accumulation_base`** | *this file* | — |
| **`tight_breakout`** | *this file* | — |
| **`high_rs`** | *this file* | — |
| **`ema_stack_launch`** | *this file* | — |
| `minervini`, `ema_cross`, `long_base_launch`, `crash_base_stage1` | none | not in scope here |

`accumulation_base` appears twice on purpose. Its old grid used the inherited
release bar, which demanded a positive *median* excess — a condition this
project has since rejected in writing, because Weinstein's method puts the
return in the right tail by construction and a median test rejects the method
rather than the detector. It gets a fresh run under the current bar.

**No re-run of the cache is needed.** Verified today: all four carry
`setup_raw_features` on **100 %** of their triggered records across all 178,164
rows — `accumulation_base` 115,057 firings, `ema_stack_launch` 162,365,
`high_rs` 68,687, `tight_breakout` 8,437.

## Search spaces

Every threshold is a quartile of that feature's own distribution over the
detector's triggered records, so the lattice is grounded in the data's shape
rather than in round numbers. 27 cells each, 108 in total.

**`accumulation_base`**

| knob | test | values (p25, median, p75) |
|---|---|---|
| `accumulation_score` | ≥ | 51.1, 56.3, 62.0 |
| `base_depth_pct` | ≤ | 13.0, 17.2, 22.9 |
| `sma_compression_pct` | ≤ | 1.96, 3.31, 5.21 |

**`tight_breakout`**

| knob | test | values |
|---|---|---|
| `distance_to_pivot_pct` | ≤ | −1.58, −0.24, 1.48 |
| `pivot_bars_ago` | ≤ | 9, 12, 17 |
| `tightness_score` | ≥ | 19.7, 24.6, 30.5 |

**`high_rs`**

| knob | test | values |
|---|---|---|
| `vcp_score` | ≥ | 0.0, 6.3, 30.2 |
| `extension_above_sma50_pct` | ≤ | 3.79, 7.18, 10.52 |
| `rs_score_6m` | ≥ | −1.43, 7.58, 19.52 |

**`ema_stack_launch`**

| knob | test | values |
|---|---|---|
| `weekly_stack_width_pct` | ≤ | 3.62, 6.40, 10.85 |
| `prior_pressure_score` | ≥ | 20.0, 33.3, 53.3 |
| `weekly_30w_slope_pct` | ≥ | **0.0**, 1.02, 2.92 |

The `0.0` in the last row is not a quartile. It is Weinstein's own line — the
30-week average is rising or it is not — and a threshold that comes from the
book does not need re-tuning when the universe drifts. The same substitution was
made for `rwb_squeeze_thrust` in `e3f6c92` for the same reason. If it holds up
it is worth shipping over a fitted number even at some cost in objective.

## Rules, unchanged from `e3f6c92`

* Tune on `n1`+`n2` (2016-2022), apply the winner **unchanged** to `n3`.
* Objective = mean of the 3m and 6m excess against the **same-date** all-liquid
  mean. Joins on `(ticker, date)`.
* A cell is eligible only if, on **both** horizons, it holds ≥100 records, has a
  positive mean, spans ≥12 dates, and a **majority of those dates** carry a
  positive mean of their own. The winner is the best *eligible* cell — picking
  the best cell overall is the bug that let `rwb` select 23 records and print a
  win.
* The bar is the same detector with **no** added thresholds, on the same
  held-out records, computed in the run rather than quoted.
* **SHIP** requires the winner to beat the bar held out *and* the stability
  median of the top-10 eligible in-sample cells to beat it too. Winner alone is
  reported as "one lucky cell", not as a result.

## Prediction, written before running

**I expect three of the four to fail and `tight_breakout` to be the only real
candidate.** It is the one detector here whose knobs describe the trade rather
than the stock — distance to pivot and pivot age are timing, and timing is where
a threshold can plausibly help. The other three tune shape scores, and shape
scores have failed every holdout in this project so far.

I expect `ema_stack_launch` to look strongest in sample and fail out of it: it
has 162,365 firings, so a 27-cell search has plenty of room to find a subset
that flatters itself.

If a detector fails, it does **not** leave the pipeline. It stops contributing
to the score and stays as context; removal is a separate decision.
