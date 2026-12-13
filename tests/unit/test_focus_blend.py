"""The measured ranking reaches the product, and stays the same one on both sides.

`rs_quality` was tuned on a training block and then scored, unchanged, on 2016+
dates it had never seen: +1.96 at 3m and +3.96 at 6m against the same-day
universe. It is the only ranking in this project with that behind it, and for
months it existed solely inside `backtest/calibration.py` while the nightly
report led with `actionable_now`, which measures -0.28 in both blocks.

The risk in fixing that is not the arithmetic, it is drift: two copies of the
weights, one tuned and one shipped, slowly diverging until the held-out evidence
describes something the user never sees. So the first test here is that the
backtest and the report read the *same object*.
"""
from __future__ import annotations

from stock_scout.backtest.calibration import FOCUS_BLENDS, focus_blend_score
from stock_scout.scoring.focus_blend import (
    RS_QUALITY_BLEND,
    blend_from_parts,
    candidate_blend_score,
    stage_note,
)
from stock_scout.scoring.models import Candidate, ScoreBreakdown


def test_the_backtest_and_the_product_share_one_definition():
    assert FOCUS_BLENDS["rs_quality"] is RS_QUALITY_BLEND


def test_both_paths_compute_the_same_number():
    """A record in the backtest and a candidate in the report must rank
    identically, or the holdout result stops describing the shipped thing."""
    record = {
        "score": 80.0,
        "rs_rating": 90.0,
        "setup_quality": 70.0,
        "actionability": "actionable_now",
    }
    from_backtest = focus_blend_score(record, FOCUS_BLENDS["rs_quality"])
    from_product = blend_from_parts(
        score=80.0, rs_rating=90.0, setup_quality=70.0, actionability="actionable_now"
    )
    assert abs(from_backtest - from_product) < 1e-9


def test_a_candidate_reads_setup_quality_off_the_breakdown():
    """The scorer puts `setup_quality` on the breakdown, not the candidate. If
    this ever reads the wrong attribute the blend silently loses a quarter of
    its weight and still returns a plausible number."""
    c = Candidate(
        ticker="TEST",
        as_of="2026-07-27",
        score=80.0,
        rs_rating=90.0,
        actionability="actionable_now",
        score_breakdown=ScoreBreakdown(setup_quality=70.0),
    )
    assert abs(candidate_blend_score(c) - 82.5) < 1e-9

    without = Candidate(
        ticker="TEST",
        as_of="2026-07-27",
        score=80.0,
        rs_rating=90.0,
        actionability="actionable_now",
        score_breakdown=ScoreBreakdown(setup_quality=0.0),
    )
    assert candidate_blend_score(without) < candidate_blend_score(c)


def test_actionability_is_a_tenth_of_the_weight_not_the_headline():
    """The bucket that used to lead the report keeps a vote and loses the veto.
    Two otherwise identical names, one actionable and one merely watched,
    must differ by exactly the actionability term."""
    common = dict(score=80.0, rs_rating=90.0, setup_quality=70.0)
    hot = blend_from_parts(**common, actionability="actionable_now")
    cold = blend_from_parts(**common, actionability="watch")
    assert abs((hot - cold) - 0.10 * (100.0 - 35.0)) < 1e-9

    # And it cannot outrank a genuinely better stock: a watch-list name that is
    # stronger on the other three terms still wins.
    better = blend_from_parts(
        score=95.0, rs_rating=98.0, setup_quality=90.0, actionability="watch"
    )
    assert better > hot


def test_missing_inputs_do_not_crash_the_ranking():
    assert blend_from_parts(
        score=None, rs_rating=None, setup_quality=None, actionability=None
    ) == 0.0
    assert blend_from_parts(
        score="nonsense", rs_rating=90.0, setup_quality=70.0, actionability="watch"
    ) > 0.0


def test_the_stage_notes_match_what_was_measured():
    """Positive in both time blocks, and the two consistently negative."""
    assert stage_note("2B_healthy_advance") == "favoured"
    assert stage_note("2C_extended_advance") == "favoured"
    assert stage_note("1B_mature_base") == "avoid"
    assert stage_note("4A_fresh_breakdown") == "avoid"
    assert stage_note("2A_fresh_breakout") == ""
    assert stage_note(None) == ""
