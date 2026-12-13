"""Exit rules have to measure the same thing the unadjusted backtest measures.

The anchor test is the first one: with no exit rule, `realised_return` must
reproduce the forward return `scripts/backtest.py` already computes, bar for
bar. If it does not, every "a stop improves this setup" conclusion is really a
conclusion about two different conventions, and nothing in the report would say
so.
"""
from __future__ import annotations

import pytest

from stock_scout.backtest.exits import (
    HOLD,
    HORIZON_BARS,
    apply_rule_to_records,
    describe,
    exit_index,
    parse_rule,
    realised_return,
)

# 126 bars drifting up 0.2%/day, so a fixed hold is clearly profitable.
RISING = [1.002 ** (i + 1) for i in range(126)]


def _path_with_dip(dip_at: int, dip_to: float) -> list[float]:
    path = list(RISING)
    path[dip_at] = dip_to
    return path


def test_hold_reproduces_the_backtest_forward_return_exactly():
    """close[t+n]/close[t] - 1, which is what _fwd_returns computes."""
    for bars in HORIZON_BARS.values():
        assert realised_return(RISING, bars, HOLD) == pytest.approx(RISING[bars - 1] - 1.0)
    assert exit_index(RISING, 126, HOLD) is None


def test_a_horizon_without_its_full_bars_is_none_not_a_short_hold():
    """Same rule the unadjusted forward return uses: no bar, no answer. Filling
    it with an early value would quietly add signals to the recent end of the
    sample, where the market regime is least represented."""
    short = RISING[:40]
    assert realised_return(short, 21, HOLD) is not None
    assert realised_return(short, 63, HOLD) is None
    assert realised_return(short, 126, HOLD) is None
    assert realised_return([], 21, HOLD) is None
    assert realised_return(None, 21, HOLD) is None


def test_a_stop_exits_at_the_close_that_breached_it_and_stays_flat():
    path = _path_with_dip(4, 0.88)          # -12% on day 5
    rule = parse_rule("stop:10")
    assert exit_index(path, 63, rule) == 4
    # frozen at the breach, not marked to the horizon
    assert realised_return(path, 63, rule) == pytest.approx(-0.12)
    assert realised_return(path, 126, rule) == pytest.approx(-0.12)


def test_a_stop_that_never_triggers_is_exactly_a_hold():
    rule = parse_rule("stop:10")
    assert exit_index(RISING, 63, rule) is None
    assert realised_return(RISING, 63, rule) == realised_return(RISING, 63, HOLD)


def test_a_trailing_stop_measures_from_the_peak_not_from_entry():
    """The distinction that makes trailing worth having: a name up 40% that
    gives back 15% has not breached a 20% stop from entry, but has breached a
    15% trail."""
    path = list(RISING)
    path[30] = 1.40
    path[31] = 1.40 * 0.84                   # -16% from the peak, still +17% from entry
    trail = parse_rule("trail:15")
    stop = parse_rule("stop:20")

    assert exit_index(path, 63, trail) == 31
    assert realised_return(path, 63, trail) == pytest.approx(1.40 * 0.84 - 1.0)
    assert exit_index(path, 63, stop) is None


def test_stop_and_trail_together_exit_on_whichever_comes_first():
    early_dip = _path_with_dip(3, 0.85)
    both = parse_rule("stop:10+trail:25")
    assert both["kind"] == "stop_and_trailing"
    assert exit_index(early_dip, 63, both) == 3

    path = list(RISING)
    path[20] = 1.50
    path[21] = 1.50 * 0.70                   # -30% from peak, still above a 10% entry stop
    assert exit_index(path, 63, both) == 21


def test_the_rule_parser_refuses_a_fraction_where_a_percent_belongs():
    """stop:0.10 meaning ten percent would be a 0.1% stop that exits on the
    first down day - and would read as 'stops destroy the edge'."""
    with pytest.raises(ValueError, match="percentage"):
        parse_rule("stop:0.10")
    with pytest.raises(ValueError, match="percentage"):
        parse_rule("stop:")
    with pytest.raises(ValueError, match="unknown"):
        parse_rule("gap:10")

    assert parse_rule("") == HOLD
    assert parse_rule("hold") == HOLD
    assert parse_rule("stop:10")["stop_pct"] == pytest.approx(0.10)
    assert parse_rule("trail:15")["trail_pct"] == pytest.approx(0.15)
    assert describe(parse_rule("stop:8+trail:20")) == "stop 8% + trail 20%"


def test_applying_a_rule_rewrites_fwd_where_a_path_exists_and_leaves_the_rest():
    """A partial path file must shrink the sample honestly, not reshape it."""
    recs = [
        {"ticker": "AAA", "date": "2024-01-31", "fwd": {"1m": 9.9, "3m": 9.9, "6m": 9.9}},
        {"ticker": "BBB", "date": "2024-01-31", "fwd": {"1m": 9.9, "3m": 9.9, "6m": 9.9}},
    ]
    paths = {"AAA|2024-01-31": _path_with_dip(2, 0.80)}

    rewritten, skipped = apply_rule_to_records(recs, paths, parse_rule("stop:10"))

    assert (rewritten, skipped) == (1, 1)
    assert recs[0]["fwd"]["3m"] == pytest.approx(-0.20)
    assert recs[0]["exit_bar"] == 2
    assert recs[1]["fwd"] == {"1m": 9.9, "3m": 9.9, "6m": 9.9}
    assert "exit_bar" not in recs[1]


def test_hold_applied_through_records_changes_nothing_it_should_not():
    recs = [{"ticker": "AAA", "date": "2024-01-31", "fwd": {}}]
    apply_rule_to_records(recs, {"AAA|2024-01-31": RISING}, HOLD)
    for h, bars in HORIZON_BARS.items():
        assert recs[0]["fwd"][h] == pytest.approx(RISING[bars - 1] - 1.0)
