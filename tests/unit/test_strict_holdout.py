"""The strict holdout: a chosen threshold, scored on data it never saw.

Rebuilding a full report on held-out dates asks whether the grid would choose
the same thing again. That is stability, not validation - and the first deep
holdout showed the two answers differ, with the accumulation grid going from
`candidate` at +0.7 to `insufficient_edge` at -1.025 on its own re-tuned pick.

What a threshold change actually has to clear is narrower: *this* threshold,
unchanged, on dates it was not chosen on. These tests exist to stop
`apply_tuned_params` from quietly becoming another grid search, which would make
its number look good for exactly the wrong reason.
"""
from __future__ import annotations

from stock_scout.backtest.calibration import (
    accumulation_select,
    apply_tuned_params,
    baseline_stats,
    evaluate_accumulation_grid,
    guppy_select,
)

DATES = ["2024-01-31", "2024-02-29", "2024-03-29"]
HORIZONS = ("1m", "3m", "6m")

LOOSE = {
    "accumulation_score_min": 45,
    "footprint_score_min": 45,
    "support_volume_events_min": 2,
    "require_dryup": False,
    "phase_set": "all_phases",
}
STRICT = {
    "accumulation_score_min": 70,
    "footprint_score_min": 45,
    "support_volume_events_min": 2,
    "require_dryup": False,
    "phase_set": "all_phases",
}


def _records() -> list[dict]:
    """Strong names score 80 and return +10%; weak names score 50 and lose 5%."""
    out = []
    for d in DATES:
        for i in range(60):
            strong = i % 2 == 0
            ret = 0.10 if strong else -0.05
            out.append({
                "ticker": f"T{i:03d}",
                "date": d,
                "fwd": {h: ret for h in HORIZONS},
                "sfwd": {h: 0.0 for h in HORIZONS},
                "accumulation_score": 80.0 if strong else 50.0,
                "institutional_footprint_score": 60.0,
                "support_volume_events": 3,
                "dryup_after_accumulation": True,
                "accumulation_phase": "breakout_ready",
            })
    return out


def _baseline() -> dict:
    return {d: {h: [0.0] * 40 for h in HORIZONS} for d in DATES}


def _spy() -> dict:
    return {d: {h: 0.0 for h in HORIZONS} for d in DATES}


def test_the_strict_test_scores_the_params_it_was_given_not_better_ones():
    """The teeth. If `apply_tuned_params` ever searched, it would report the
    strict cohort's +10% while having been handed the loose one."""
    recs, base, spy = _records(), _baseline(), _spy()

    got = apply_tuned_params({"accumulation": {"params": LOOSE}}, recs, base, spy, min_sample=10)
    loose_obj = got["accumulation"]["objective"]

    strict_only = apply_tuned_params({"accumulation": {"params": STRICT}}, recs, base, spy, min_sample=10)
    strict_obj = strict_only["accumulation"]["objective"]

    # The loose cohort is half winners, half losers; the strict one is all winners.
    assert strict_obj > loose_obj
    assert abs(loose_obj - 2.5) < 0.01, loose_obj      # mean of +10 and -5
    assert abs(strict_obj - 10.0) < 0.01, strict_obj
    # And the params come back unchanged - no substitution on the way through.
    assert got["accumulation"]["params"] == LOOSE


def test_the_grid_would_have_picked_something_better_and_that_is_the_point():
    """Confirms the two questions genuinely differ on this data: left to search,
    the grid finds the strict cohort. The strict test must not."""
    recs, base, spy = _records(), _baseline(), _spy()
    grid = evaluate_accumulation_grid(recs, base, baseline_stats(base), min_sample=10)
    handed_loose = apply_tuned_params(
        {"accumulation": {"params": LOOSE}}, recs, base, spy, min_sample=10
    )["accumulation"]

    assert grid["best"]["objective"] > handed_loose["objective"]
    assert grid["best"]["params"]["accumulation_score_min"] > LOOSE["accumulation_score_min"]


def test_selection_is_shared_with_the_grid_not_reimplemented():
    """If the two ever diverged, a threshold would be scored on a different
    cohort than the one it was chosen on, and no number would look wrong."""
    recs = _records()
    for params in (LOOSE, STRICT):
        via_helper = accumulation_select(recs, params)
        inline = [
            r for r in recs
            if r.get("accumulation_score") is not None
            and float(r["accumulation_score"]) >= params["accumulation_score_min"]
            and float(r["institutional_footprint_score"]) >= params["footprint_score_min"]
            and int(r["support_volume_events"]) >= params["support_volume_events_min"]
        ]
        assert via_helper == inline


def test_areas_with_no_in_sample_winner_are_simply_absent():
    """A grid that found nothing must not produce a fabricated holdout row."""
    recs, base, spy = _records(), _baseline(), _spy()
    assert apply_tuned_params({}, recs, base, spy, min_sample=10) == {}


def test_the_focus_area_applies_the_named_blend_and_k():
    recs, base, spy = _records(), _baseline(), _spy()
    summary = {"focus": {"name": "total_score", "blend": {"score": 1.0}, "best_topk": "top_10"}}
    for r in recs:
        r["score"] = r["accumulation_score"]

    got = apply_tuned_params(summary, recs, base, spy, min_sample=1)["focus"]

    assert got["top_k"] == "top_10"
    assert got["blend"] == {"score": 1.0}
    # Top 10 by score on each date are the strong names, so the portfolio earns
    # the strong return rather than the mixed one.
    assert abs(got["objective"] - 10.0) < 0.01, got["objective"]


def test_guppy_selection_respects_every_bound():
    recs = [
        {"triggered_setups": ["guppy"], "rs_score_3m": 1.0,
         "guppy_raw_features": {"bars_since_guppy_rwb_cross": b,
                                "guppy_spread_pct": s, "guppy_rlc": rlc}}
        for b, s, rlc in ((3, 9.0, 6), (30, 1.0, 6), (30, 9.0, 6), (3, 9.0, 2))
    ]
    params = {"fresh_rwb_cross_bars": 5, "tight_spread_pct": 2.5,
              "min_rlc": 4, "require_positive_rs_3m": False}
    kept = guppy_select(recs, params)

    # fresh-enough OR tight-enough, and always rlc >= 4
    assert len(kept) == 2
    assert recs[2] not in kept   # neither fresh nor tight
    assert recs[3] not in kept   # fresh, but rlc below the floor
