"""Relative strength sets quality. It chooses the stage in exactly one place.

The rule this pins is the project's own: RS may break a 1-vs-3 tie, but a
negative Mansfield reading must never demote a real uptrend out of stage 2.
`_detect_main_stage` used to do exactly that - price above a rising 30-week MA
returned stage 3 whenever RS was below zero - which is how a turnaround gets
filed as a top for the crime of lagging a mega-cap index.

Removing that veto outright was the first fix, and measuring it is what narrowed
it. Over 2016+ the names it moved split cleanly in two by whether the stock was
recovering from a long decline: with that context, +1.39 and +5.02 excess at 3
and 6 months over 879 names; without it, -0.65 and -1.10, beating neither the
bucket they left nor the one they joined. So the veto survives where there is no
base to break, and dies where there is one - which is what the book describes,
since a stock emerging from a multi-year base lags the index by construction.

These tests pin both halves, because the first version of this file pinned only
the half that turned out to be too broad.
"""
from __future__ import annotations

import pytest

from stock_scout.config.schema import StageAnalysisConfig
from stock_scout.pipeline.stage_classifier import _detect_main_stage, _StageContext


def _ctx(**over) -> _StageContext:
    """A stock above a clearly rising 30-week MA, with nothing else decided."""
    base = dict(
        cfg=StageAnalysisConfig(),
        last_close=110.0,
        last_sma=100.0,
        ext_pct=10.0,
        above=True,
        ma_direction="rising",
        slope_recent=4.0,
        slope_prior=3.0,
        price_slope_recent=8.0,
        range_info=None,
        stage_range_state="trend",
        support=None,
        resistance=None,
        range_pos=None,
        range_104w_pos=None,
        range_156w_pos=None,
        range_260w_pos=None,
        range_520w_pos=None,
        range_position=None,
        stage_origin="ambiguous",
        mansfield_sign=None,
        mansfield_rising=None,
        broke_resistance=False,
        breakout_volume_confirmed=None,
        current_volume_ratio=None,
        weeks_since_breakout=10,
        stage1_recovery_context=False,
        long_term_recovery_context=False,
    )
    base.update(over)
    return _StageContext(**base)


@pytest.mark.parametrize("sign", [-1, 0, 1, None])
def test_a_base_breaker_above_a_rising_ma_is_stage_2_whatever_rs_says(sign):
    """The measured half: +1.39 and +5.02 excess at 3 and 6 months. A stock
    coming out of a multi-year base has been going nowhere while the index rose,
    so its RS is negative for a reason that has nothing to do with its stage."""
    ctx = _ctx(mansfield_sign=sign, stage_origin="from_decline",
               long_term_recovery_context=True)
    stage, _ = _detect_main_stage(ctx)
    assert stage == 2, f"mansfield_sign={sign} filed a turnaround as a top"


def test_rs_cannot_change_the_stage_of_a_base_breaker():
    """The same chart, read twice, differing only in how it compares to the
    index. Weinstein's stages describe the stock's own trend."""
    kw = dict(stage_origin="from_decline", long_term_recovery_context=True)
    weak, _ = _detect_main_stage(_ctx(mansfield_sign=-1, **kw))
    strong, _ = _detect_main_stage(_ctx(mansfield_sign=1, **kw))
    assert weak == strong == 2


@pytest.mark.parametrize("sign", [0, 1, None])
def test_without_a_base_a_rising_ma_still_needs_rs_not_to_be_negative(sign):
    """The other half, and the reason this file was rewritten. With no range and
    no recovery context there is no base to explain weak RS away, and those
    names earned -0.65 at 3m - beating neither stage 2 nor the stage 3 they came
    from. Non-negative and unknown RS still pass; only negative is vetoed."""
    stage, _ = _detect_main_stage(_ctx(mansfield_sign=sign, stage_origin="ambiguous"))
    assert stage == 2

    vetoed, _ = _detect_main_stage(_ctx(mansfield_sign=-1, stage_origin="ambiguous"))
    assert vetoed == 3


def test_a_low_position_in_an_ambiguous_range_is_a_base_not_a_top():
    """RS used to override the range position here with an `or`, so a name
    sitting at 0.2 of its multi-year range - textbook stage 1 - was called a
    top for having positive RS. Overriding is not tie-breaking."""
    low = _ctx(
        range_info=object(),          # only its presence is read on this path
        stage_range_state="inside_range",
        stage_origin="ambiguous",
        range_position=0.20,
        ma_direction="flat",
        above=False,
        mansfield_sign=1,
        mansfield_rising=True,
    )
    stage, _ = _detect_main_stage(low)
    assert stage == 1

    # And the structural signal still decides the other way when it should.
    high, _ = _detect_main_stage(_ctx(
        range_info=object(),
        stage_range_state="inside_range",
        stage_origin="ambiguous",
        range_position=0.80,
        ma_direction="flat",
        above=True,
        mansfield_sign=-1,
    ))
    assert high == 3


def test_the_stages_that_were_already_right_stay_right():
    """A regression gate: stage 2 and 4 conformed to the book at 99.9% and
    99.7% before this change, so neither may move."""
    falling, _ = _detect_main_stage(_ctx(
        ma_direction="falling", above=False, ext_pct=-12.0,
        last_close=88.0, mansfield_sign=1,
    ))
    assert falling == 4

    rising, _ = _detect_main_stage(_ctx(
        ma_direction="rising", above=True, mansfield_sign=-1,
        stage_origin="from_decline", long_term_recovery_context=True,
    ))
    assert rising == 2
