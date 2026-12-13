"""A stop has to be somewhere a person could actually put one.

On the run of 2026-07-31, 2,097 candidates carried an invalidation level and the
distribution was unusable at both ends: the widest was 98.8% below price (DAVE at
372.69 with a stop at 4.33) and the tightest was 281.9% *above* it. Nine of the
ten worst were `crash_base_stage1`, which anchors on the five-year base low -
right while price sits in the base, absurd once it has run away from it.

The visible symptom was the charts. A line at 4.33 under a candle at 372 forces
the y-axis across two orders of magnitude and flattens the price action into a
strip.

The bound is applied once, after every detector has had its say, rather than
per-detector: each of the twelve has its own idea of structure and most are right
about it. Measured on that run, only `crash_base_stage1` (69.8% -> 25.0%) and
`long_base_launch` (27.2% -> 25.0%) move; guppy, minervini, weinstein,
accumulation, high_rs, ema_cross, ema_stack and glb medians are untouched.
"""
from __future__ import annotations

import pytest

from stock_scout.scoring.risk_levels import MAX_RISK_PCT, clamp_invalidation, risk_pct


def test_a_crash_base_low_is_pulled_to_a_tradeable_distance():
    # DAVE, 2026-07-31: the worst case in the run.
    assert clamp_invalidation(372.69, 4.33) == pytest.approx(279.52, abs=0.01)
    assert risk_pct(372.69, clamp_invalidation(372.69, 4.33)) == pytest.approx(25.0, abs=0.1)


def test_a_sane_stop_is_left_exactly_alone():
    # The whole point: setups that were already right must not move. This is
    # guppy's median shape.
    assert clamp_invalidation(100.0, 92.3) == pytest.approx(92.3)


@pytest.mark.parametrize("stop", [95.0, 90.0, 80.0, 75.1])
def test_everything_inside_the_bound_survives_untouched(stop):
    assert clamp_invalidation(100.0, stop) == pytest.approx(stop)


def test_structure_is_preferred_over_a_round_number():
    # When the 30-week support sits between the price and an over-wide stop, the
    # stop lands on something the chart actually draws rather than on 25%.
    assert clamp_invalidation(100.0, 10.0, support=82.0) == pytest.approx(82.0)


def test_support_is_ignored_when_it_is_itself_out_of_bounds():
    # Support below the risk floor is no more tradeable than the level it would
    # replace, so the bound wins.
    assert clamp_invalidation(100.0, 10.0, support=40.0) == pytest.approx(75.0)


def test_a_stop_above_the_price_is_not_a_stop():
    # 281.9% above price was the real minimum in that run. Pulled to the
    # tightest usable level, not the widest - this branch knows the level is
    # wrong, not that the trade is risky.
    out = clamp_invalidation(100.0, 381.9)
    assert out == pytest.approx(99.0)
    assert 0 < risk_pct(100.0, out) < 2.0


def test_a_stop_inside_one_session_of_noise_is_widened_only_to_the_minimum():
    # An earlier version sent this to the maximum instead, which quietly
    # quadrupled position risk on names whose detector was merely imprecise.
    out = clamp_invalidation(100.0, 99.8)
    assert out == pytest.approx(99.0)
    assert out < 100.0


def test_the_bound_is_the_documented_one():
    assert risk_pct(100.0, clamp_invalidation(100.0, 1.0)) == pytest.approx(MAX_RISK_PCT)


@pytest.mark.parametrize(
    "price,stop", [(None, 90.0), (100.0, None), (None, None), (0.0, 90.0), (-5.0, 90.0)]
)
def test_missing_or_nonsense_inputs_pass_through_rather_than_inventing_a_level(price, stop):
    assert clamp_invalidation(price, stop) == stop


def test_risk_pct_is_none_when_it_cannot_be_computed():
    assert risk_pct(None, 90.0) is None
    assert risk_pct(100.0, None) is None
    assert risk_pct(0.0, 90.0) is None


def test_the_result_is_always_below_the_price():
    # The invariant the charts depend on: a stop line above the candles is both
    # wrong and ugly.
    for price, stop in ((372.69, 4.33), (100.0, 381.9), (10.0, 9.99), (50.0, 0.01)):
        assert clamp_invalidation(price, stop) < price
