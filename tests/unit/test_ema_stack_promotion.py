"""A tight stack with pressure behind a steep 30-week average moves up a rung.

The thresholds are the cell that cleared the grid pre-registered in
`docs/prereg/2026-08-01-four-detector-grids.md`:

    the cell, held out             +3.23   (579 records over 36 dates)
    the detector unfiltered        +0.03   (58,628 records)
    all seven eligible IS cells    +0.98 .. +3.23 held out, every one positive

It also cleared the control this detector needed most. `ema_stack_launch` has
been caught being a relative-strength proxy once already - "the rescue was an RS
effect, not the detector" is on the project's refutations list - and the leading
knob here is momentum. Taking the same number of its own signals per date by
`rs_rating` instead scores **+0.71**, so the cell is +2.52 ahead of the
RS-matched selection rather than behind it. `weinstein`'s cell failed that same
control (+1.81 against RS-matched +3.64) and was **not** written in.

Pricing the rung change had one gap, and these tests inherit its shape: the
detector's `follow_through` bucket depends on `up_week`, which the signal cache
does not store, so the effect was bounded by computing it with `up_week` forced
true and forced false. Held out, every rung the promotion touches improves or
holds under both bounds (+0.46 and +0.01 for `actionable_now`, +0.05 and +0.96
for `near_actionable`); in sample three of four do, the exception being -0.13 on
21 records.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.config.schema import EMAStackLaunchSetupConfig
from stock_scout.setups.ema_stack_launch import EMAStackLaunchDetector


def _weekly() -> pd.DataFrame:
    """A long coil under converged EMAs, then a thrust out of it."""
    closes = [50.0]
    for _ in range(120):
        closes.append(closes[-1] * 1.004)
    for _ in range(16):
        closes.append(closes[-1] * 1.0005)
    for _ in range(4):
        closes.append(closes[-1] * 1.02)
    idx = pd.date_range("2020-01-03", periods=len(closes), freq="W-FRI")
    vol = [1_000_000.0] * len(closes)
    for i in range(-4, 0):
        vol[i] = 2_600_000.0
    return pd.DataFrame(
        {"open": closes, "high": [c * 1.012 for c in closes],
         "low": [c * 0.994 for c in closes], "close": closes, "volume": vol},
        index=idx,
    )


def _daily() -> pd.DataFrame:
    idx = pd.date_range("2022-01-03", periods=320, freq="B")
    close = np.linspace(60.0, 92.0, len(idx))
    return pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99,
         "close": close, "volume": np.full(len(idx), 1_200_000.0)},
        index=idx,
    )


def _run(**over):
    cfg = EMAStackLaunchSetupConfig(**over)
    return EMAStackLaunchDetector(cfg).detect(_daily(), _weekly(), {})


@pytest.fixture(scope="module")
def baseline():
    return _run()


def test_the_fixture_is_a_live_signal(baseline):
    # If this drifts, every assertion below is vacuous, so it is checked.
    assert baseline.triggered
    assert baseline.sub_state is not None
    assert baseline.raw_features["weekly_stack_width_pct"] is not None


def test_the_defaults_are_the_measured_cell():
    cfg = EMAStackLaunchSetupConfig()
    assert cfg.max_promote_stack_width_pct == 3.62
    assert cfg.min_promote_pressure_score == 53.3
    assert cfg.min_promote_30w_slope_pct == 2.92


def test_the_shipped_thresholds_leave_this_stock_where_it_was(baseline):
    """The fixture measures 6.61 % wide, 0.0 pressure, 1.4 %/5w slope.

    It fails all three shipped conditions, which is why these tests drive the
    dial rather than synthesise a stock that meets them. A stack under 3.62 %
    wide with a pressure score over 53.3 behind a 30-week average rising 2.92 %
    is a rare shape - the real cohort is 579 held-out records out of 58,628 -
    and faking it would test a fixture rather than the branch.
    """
    assert baseline.actionability == "near_actionable"
    assert "promoted" not in baseline.actionability_reason


def test_a_signal_meeting_all_three_is_promoted():
    wide = _run(max_promote_stack_width_pct=100.0,
                min_promote_pressure_score=0.0,
                min_promote_30w_slope_pct=-100.0)
    assert "promoted_tight_stack_rising_30w" in wide.actionability_reason


def test_each_condition_alone_can_withhold_the_promotion():
    """Three knobs, three separate refusals - not one knob wearing a disguise."""
    wide = dict(max_promote_stack_width_pct=100.0,
                min_promote_pressure_score=0.0,
                min_promote_30w_slope_pct=-100.0)
    assert "promoted" in _run(**wide).actionability_reason

    for knob, blocking in (
        ("max_promote_stack_width_pct", -1.0),
        ("min_promote_pressure_score", 1e6),
        ("min_promote_30w_slope_pct", 1e6),
    ):
        blocked = _run(**{**wide, knob: blocking})
        assert "promoted" not in blocked.actionability_reason, knob


def test_the_promotion_is_exactly_one_rung(baseline):
    # Pinned to the concrete transition rather than to `step <= 1`, which a
    # fixture that stopped moving at all would satisfy silently.
    wide = _run(max_promote_stack_width_pct=100.0,
                min_promote_pressure_score=0.0,
                min_promote_30w_slope_pct=-100.0)
    assert baseline.actionability == "near_actionable"
    assert wide.actionability == "actionable_now"


def test_a_shape_that_is_not_there_cannot_be_promoted_into_existence():
    """`not_valid` is absent from the rung map on purpose.

    The thresholds describe a stack that is tight and under pressure. A stock
    with no valid coil at all has no such stack, and no threshold on its width
    can conjure one.
    """
    falling = [100.0 * (0.97 ** i) for i in range(80)]
    idx = pd.date_range("2022-01-07", periods=len(falling), freq="W-FRI")
    weekly = pd.DataFrame(
        {"open": falling, "high": [c * 1.01 for c in falling],
         "low": [c * 0.99 for c in falling], "close": falling,
         "volume": [900_000.0] * len(falling)},
        index=idx,
    )
    cfg = EMAStackLaunchSetupConfig(max_promote_stack_width_pct=100.0,
                                    min_promote_pressure_score=0.0,
                                    min_promote_30w_slope_pct=-100.0)
    result = EMAStackLaunchDetector(cfg).detect(_daily(), weekly, {})
    assert result.actionability != "actionable_now"


def test_the_promotion_says_why(baseline):
    # The bucket alone no longer distinguishes a promoted name from one that
    # reached the rung on its own, so a name that jumps has to explain itself.
    wide = _run(max_promote_stack_width_pct=100.0,
                min_promote_pressure_score=0.0,
                min_promote_30w_slope_pct=-100.0)
    assert wide.actionability_reason.startswith(baseline.actionability_reason)
    assert wide.actionability_reason != baseline.actionability_reason


def test_an_extended_leader_is_never_promoted():
    """That phase exists to say "too far from the stack to act on".

    Excluded on the detector's own terms rather than on the numbers: out of
    sample the cell's extended members scored +4.27, above the cell's own
    +3.23, so leaving them out costs something. A restriction chosen after the
    fact is only worth trusting when it is not the flattering one.
    """
    closes = [40.0]
    for _ in range(120):
        closes.append(closes[-1] * 1.004)
    for _ in range(16):
        closes.append(closes[-1] * 1.0005)
    for _ in range(6):                      # a run far past the stack top
        closes.append(closes[-1] * 1.16)
    idx = pd.date_range("2020-01-03", periods=len(closes), freq="W-FRI")
    vol = [1_000_000.0] * len(closes)
    for i in range(-6, 0):
        vol[i] = 3_000_000.0
    weekly = pd.DataFrame(
        {"open": closes, "high": [c * 1.012 for c in closes],
         "low": [c * 0.994 for c in closes], "close": closes, "volume": vol},
        index=idx,
    )
    cfg = EMAStackLaunchSetupConfig(max_promote_stack_width_pct=100.0,
                                    min_promote_pressure_score=0.0,
                                    min_promote_30w_slope_pct=-100.0)
    result = EMAStackLaunchDetector(cfg).detect(_daily(), weekly, {})

    assert result.sub_state == "extended_leader", "fixture no longer extended"
    assert "promoted" not in (result.actionability_reason or "")
    assert result.actionability == "watch"
