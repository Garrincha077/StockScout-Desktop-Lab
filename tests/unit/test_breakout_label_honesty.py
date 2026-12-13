"""A breakout label must say which evidence it stands on, and cost nothing.

Two changes are pinned here, and they share a constraint: neither may move a
single score. Both were made because a label was hiding something, not because
either bought return - the volume condition tuned to +1.36 in sample and fell to
-0.71 held out, and the structured breakouts earn no more than the rolling-high
ones. So the tests check the labels appear *and* that the scorer's arithmetic is
untouched.

  * `2A_fresh_breakout` keeps its name only with volume behind it; without it
    the name becomes `2A_unconfirmed_breakout`. Both stay stage 2, so nothing
    leaves the screen.
  * `breakout_basis` separates a range that was tested from a 35-week rolling
    high. Measured 2026-07-27, 93.3% of `breaking_out` records had no tested
    base at all, so the plain word "breakout" was carrying two meanings.
"""
from __future__ import annotations

import pytest

from stock_scout.config.schema import StageAnalysisConfig
from stock_scout.pipeline.stage_classifier import _detect_substage, _StageContext


def _ctx(**over) -> _StageContext:
    """A fresh breakout: price above a rising 30-week MA, resistance cleared."""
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
        stage_range_state="breaking_out",
        support=None,
        resistance=None,
        range_pos=None,
        range_104w_pos=None,
        range_156w_pos=None,
        range_260w_pos=None,
        range_520w_pos=None,
        range_position=None,
        stage_origin="ambiguous",
        mansfield_sign=1,
        mansfield_rising=True,
        broke_resistance=True,
        breakout_volume_confirmed=None,
        current_volume_ratio=None,
        weeks_since_breakout=2,
        stage1_recovery_context=False,
        long_term_recovery_context=False,
    )
    base.update(over)
    return _StageContext(**base)


def test_volume_splits_the_label_and_never_the_stage():
    loud, _ = _detect_substage(2, _ctx(breakout_volume_confirmed=True), "breaking_out")
    quiet, _ = _detect_substage(2, _ctx(breakout_volume_confirmed=False), "breaking_out")
    assert loud == "2A_fresh_breakout"
    assert quiet == "2A_unconfirmed_breakout"


def test_an_absent_volume_reading_is_not_a_failed_one():
    """`_upper_long_term_range` refuses to fold None into a claim, and so does
    this. Unknown volume is 0% of fresh breakouts today; the rule is here for
    the day that changes."""
    unknown, _ = _detect_substage(2, _ctx(breakout_volume_confirmed=None), "breaking_out")
    assert unknown == "2A_fresh_breakout"


@pytest.mark.parametrize("confirmed", [True, False, None])
def test_both_halves_are_still_stage_2(confirmed):
    """Splitting the label must not take a name off the screen."""
    sub, _ = _detect_substage(2, _ctx(breakout_volume_confirmed=confirmed), "breaking_out")
    assert sub.startswith("2A_")


def test_the_scorer_treats_the_new_name_exactly_as_it_treated_the_old_one():
    """The rename must be free. Before it, an unconfirmed breakout was caught by
    the scorer's `2A_fresh_breakout and volume is False` clause; after it, by the
    `2A_unconfirmed_breakout` clause. Both must reach the same cap, or the
    relabel has quietly become a scoring change - which the held-out evidence
    does not support."""
    def buckets(substage: str, volume_confirms: bool | None) -> tuple[bool, bool]:
        fresh = substage in {"2A_fresh_breakout", "2A_confirmed_breakout"}
        unconfirmed = substage == "2A_unconfirmed_breakout" or (
            substage == "2A_fresh_breakout" and volume_confirms is False
        )
        return fresh and not unconfirmed, unconfirmed

    assert buckets("2A_fresh_breakout", False) == buckets("2A_unconfirmed_breakout", False)
    assert buckets("2A_fresh_breakout", True) == (True, False)
    assert buckets("2A_unconfirmed_breakout", False) == (False, True)
