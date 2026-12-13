"""A trigger has to be a level the chart already reaches.

On the run of 2026-07-31 the 2,097 triggers spanned -54.9% to +310.6% of price
and 355 of them sat *below* it - a green "trigger" line under the candles reads
as an entry that has already gone. The chart symptom was the same as the stops':
WPP's green line at 82.99 against a price of 20.21 forces the y-axis over four
times the price action.

The bound is deliberately not a percentage. Measured on that run, a flat band of
[-15%, +50%] would have dropped 99 perfectly good levels - AOSL wanting 48.04
against a 52-week high of 53.32, GENI wanting 13.50 against 13.55 - because a
level inside the year the chart draws costs the axis nothing. The ones that
actually broke it were outside that year: MLKN at 30.44 against a 52-week high
of 23.60, NVTS at 34.17 against a price of 10.86.

And when the level cannot be defended it is withheld rather than moved. A stop
pulled to 25% is still a decision somebody could make; a trigger moved to a
round number is a price at which nothing happens.
"""
from __future__ import annotations

import pytest

from stock_scout.config.schema import ScoringConfig
from stock_scout.scoring.risk_levels import clamp_trigger, trigger_pct
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.base import SetupResult


def test_a_pivot_just_overhead_is_left_exactly_alone():
    assert clamp_trigger(100.0, 104.0, distance_to_52w_high_pct=-10.0) == pytest.approx(104.0)


def test_a_level_inside_the_year_survives_however_far_above_price():
    # AOSL, 2026-07-31: a flat percentage band would have dropped this at
    # +51.4%, but the stock traded at 53.32 within the year and the chart draws
    # it without stretching.
    assert clamp_trigger(31.74, 48.04, distance_to_52w_high_pct=-40.47) == pytest.approx(48.04)


def test_a_deep_base_pivot_is_still_a_pivot():
    # GENI: +94.8% above price, and 13.50 against a 52-week high of 13.55. The
    # level is the top of the base, which is exactly what a Stage 1 name is
    # waiting on.
    assert clamp_trigger(6.93, 13.50, distance_to_52w_high_pct=-48.86) == pytest.approx(13.50)


def test_a_level_the_year_never_saw_is_withheld():
    # MLKN: 30.44 with a 52-week high of 23.60. Nothing on the chart reaches it.
    assert clamp_trigger(22.52, 30.44, distance_to_52w_high_pct=-4.58) is None


def test_the_worst_case_in_the_run_is_withheld():
    # WPP's green line at 82.99 against a price of 20.21.
    assert clamp_trigger(20.21, 82.99, distance_to_52w_high_pct=-56.0) is None


def test_a_breakout_to_a_fresh_high_is_not_mistaken_for_an_off_chart_level():
    # HUT wants 140.80 with the year's high at 133.02. A new high sits just
    # over the old one, and 5.8% over is just over.
    assert clamp_trigger(107.63, 140.80, distance_to_52w_high_pct=-19.09) == pytest.approx(140.80)


def test_a_level_only_just_cleared_is_kept_as_the_line_it_broke():
    assert clamp_trigger(100.0, 96.0, distance_to_52w_high_pct=-5.0) == pytest.approx(96.0)


def test_a_level_cleared_long_ago_is_not_a_trigger():
    # `price_crosses_3.89` on a stock at 7.18 can never fire again. This was
    # crash_base's median shape before the detector stopped preferring a broken
    # trendline over the base it sits in.
    assert clamp_trigger(7.18, 3.89, distance_to_52w_high_pct=-20.0) is None


def test_headroom_off_the_price_carries_a_tight_year():
    # A stock pinned to its 52-week high still needs somewhere for the pivot to
    # be, so the ceiling never falls below price plus the headroom.
    assert clamp_trigger(100.0, 120.0, distance_to_52w_high_pct=0.0) == pytest.approx(120.0)
    assert clamp_trigger(100.0, 140.0, distance_to_52w_high_pct=0.0) is None


def test_without_a_52w_high_the_headroom_is_the_only_ceiling():
    assert clamp_trigger(100.0, 124.0) == pytest.approx(124.0)
    assert clamp_trigger(100.0, 126.0) is None


@pytest.mark.parametrize(
    "price,trigger", [(None, 90.0), (100.0, None), (None, None)]
)
def test_missing_inputs_pass_through_rather_than_inventing_a_level(price, trigger):
    assert clamp_trigger(price, trigger) == trigger


@pytest.mark.parametrize("price,trigger", [(0.0, 90.0), (-5.0, 90.0), (100.0, 0.0), (100.0, -1.0)])
def test_nonsense_prices_yield_no_trigger(price, trigger):
    assert clamp_trigger(price, trigger) is None


def test_a_nonsense_52w_distance_is_ignored_rather_than_trusted():
    # -100% would divide by zero reconstructing the high; the headroom rule
    # still has to answer.
    assert clamp_trigger(100.0, 110.0, distance_to_52w_high_pct=-100.0) == pytest.approx(110.0)
    assert clamp_trigger(100.0, 200.0, distance_to_52w_high_pct=-100.0) is None


def test_trigger_pct_reports_the_distance_the_price_has_to_travel():
    assert trigger_pct(100.0, 125.0) == pytest.approx(25.0)
    assert trigger_pct(100.0, 96.0) == pytest.approx(-4.0)
    assert trigger_pct(None, 96.0) is None
    assert trigger_pct(0.0, 96.0) is None


# --- the seam: the alert, the chart line and the row read one number ---


def _features(**over):
    f = {
        "as_of": "2026-07-31",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "sma200_rising": True,
        "distance_to_52w_high_pct": -5.0,
        "rs_score_3m": 10.0,
        "rs_score_6m": 15.0,
        "avg_dollar_volume_50d": 30_000_000,
        "atr20": 2.0,
        "volume_ratio_50d": 1.5,
    }
    f.update(over)
    return f


def _setup(trigger, invalidation=88.0):
    return [SetupResult(setup_name="glb", triggered=True, score=90.0,
                        trigger_level=trigger, invalidation_level=invalidation)]


def _score(trigger, invalidation=88.0, **over):
    return CandidateScorer(ScoringConfig()).score(
        "AAA", _features(**over), _setup(trigger, invalidation), provider_used="yfinance"
    )


def test_the_alert_quotes_the_level_the_row_carries():
    cand = _score(104.0, invalidation=96.0)
    assert cand.trigger_level == pytest.approx(104.0)
    assert "price_crosses_104.00" in cand.alert_suggestions


def test_an_already_crossed_trigger_does_not_create_a_second_cross_alert():
    cand = CandidateScorer(ScoringConfig()).score(
        "AAA", _features(), _setup(99.0, invalidation=92.0), provider_used="yfinance"
    )

    assert cand.trade_plan.status == "entry_ready"
    assert not [a for a in cand.alert_suggestions if a.startswith("price_crosses_")]


def test_a_withheld_level_produces_no_alert_to_wait_for():
    # An alert at a price the chart will not draw is the worst of the three
    # surfaces disagreeing: it reads as a plan.
    cand = _score(410.0)
    assert cand.trigger_level is None
    assert not [a for a in cand.alert_suggestions if a.startswith("price_crosses_")]


def test_missing_trigger_does_not_hide_a_valid_structural_alert():
    cand = _score(None)

    assert cand.trade_plan.status == "insufficient_data"
    assert "close_below_88.00" in cand.alert_suggestions


def test_the_detector_keeps_its_own_answer_in_the_breakdown():
    # Withholding is about what is presented as tonight's entry, not about
    # losing the number: the per-setup table still shows what glb proposed.
    cand = _score(410.0)
    assert cand.setups["glb"].trigger_level == pytest.approx(410.0)


def test_legacy_stop_stays_bounded_but_alert_uses_structural_invalidation():
    cand = _score(104.0, close=372.69)
    # 88.0 against a price of 372.69 is DAVE's shape - 76% of the position.
    assert cand.invalidation_level == pytest.approx(279.52, abs=0.01)
    assert cand.trade_plan.structural_invalidation_level == pytest.approx(88.0)
    assert cand.trade_plan.status == "not_tradeable"
    assert "close_below_88.00" in cand.alert_suggestions
    assert "close_below_279.52" not in cand.alert_suggestions
