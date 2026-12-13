from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.pipeline.stage_classifier import classify_stage


def _wk(vals) -> pd.Series:
    idx = pd.date_range("2022-01-07", periods=len(vals), freq="W-FRI")
    return pd.Series(np.asarray(vals, dtype=float), index=idx)


def test_stage_2_above_rising_ma():
    # Sustained weekly uptrend → price above a rising 30w SMA.
    closes = np.linspace(50, 150, 90)
    r = classify_stage(_wk(closes), None, None)
    assert r is not None
    assert r["stage"] == 2
    assert r["ma_direction"] == "rising"


def test_stage_4_below_falling_ma():
    closes = np.linspace(150, 60, 90)
    r = classify_stage(_wk(closes), None, None)
    assert r is not None
    assert r["stage"] == 4
    assert r["ma_direction"] == "falling"


def test_falling_ma_recovery_is_stage_1_not_stage_4():
    # Range-first v2: a falling 30w SMA can still be Stage 1, but only when
    # price is respecting an established support/resistance base. A simple rally
    # under a falling 30w is Stage 4 weak-rally short context instead.
    decline = np.linspace(160, 70, 60)
    base = 78 + np.sin(np.linspace(0, 8 * np.pi, 60)) * 5
    r = classify_stage(_wk(np.concatenate([decline, base])), None, None)
    assert r is not None
    assert r["stage"] == 1
    assert r["stage_range_state"] == "inside_range"


def test_stage_1_flat_after_decline():
    # Decline, then a flat base → flat MA whose longer slope still leans down = Stage 1.
    down = np.linspace(150, 90, 45)
    base = 90 + np.sin(np.linspace(0, 5 * np.pi, 38)) * 1.5
    r = classify_stage(_wk(np.concatenate([down, base])), None, None)
    assert r is not None
    assert r["stage"] == 1


def test_stage_3_flat_after_advance():
    # Advance, then a flat top → flat MA whose longer slope still leans up = Stage 3.
    up = np.linspace(60, 150, 45)
    top = 150 + np.sin(np.linspace(0, 5 * np.pi, 38)) * 2.0
    r = classify_stage(_wk(np.concatenate([up, top])), None, None)
    assert r is not None
    assert r["stage"] == 3


def test_range_position_breaks_flat_ma_ties():
    """When the 30w-SMA slope history is ambiguous (long flat drift with no
    clear prior up/down origin), price STRUCTURE decides: a flat series sitting
    near its range HIGH tops out (Stage 3), near its range LOW bases (Stage 1)."""
    n = 80
    # Near range low: a small dip at the very end inside a flat band → lower
    # half of the 1yr range → basing.
    flat_low = np.concatenate([np.full(n - 4, 100.0), [99.0, 98.0, 97.0, 96.0]])
    r_low = classify_stage(_wk(flat_low), None, None)
    assert r_low is not None and r_low["stage"] == 1

    # Near range high: a small pop at the end → upper half of the range →
    # topping.
    flat_high = np.concatenate([np.full(n - 4, 100.0), [101.0, 102.0, 103.0, 104.0]])
    r_high = classify_stage(_wk(flat_high), None, None)
    assert r_high is not None and r_high["stage"] == 3


def _wkvol(vals):
    idx = pd.date_range("2022-01-07", periods=len(vals), freq="W-FRI")
    return pd.Series(np.asarray(vals, dtype=float), index=idx)


def _breakout_series():
    """45w flat base at ~100, then a 5-week breakout to ~120."""
    base = np.full(45, 100.0) + np.sin(np.linspace(0, 6 * np.pi, 45)) * 1.0
    rip = np.array([104.0, 109.0, 113.0, 117.0, 121.0])
    return np.concatenate([base, rip])


def test_stage2_breakout_confirmed_on_volume_and_resistance():
    closes = _wkvol(_breakout_series())
    # Volume dries up in the base (~1.0), explodes on the breakout (~3x).
    vols = _wkvol(np.concatenate([np.full(45, 1_000_000.0), np.full(5, 3_200_000.0)]))
    r = classify_stage(closes, vols, None)
    assert r is not None and r["stage"] == 2
    assert r["broke_resistance"] is True
    assert r["volume_confirms"] is True
    assert r["transition"] is True  # Weinstein-grade: above resistance ON volume
    assert r["substage"] == "2A_fresh_breakout"
    assert r["volume_ratio"] is not None and r["volume_ratio"] >= 2.0


def test_stage2_fresh_reclaim_without_volume_is_not_a_transition():
    closes = _wkvol(_breakout_series())
    # Same price path but FLAT volume → no expansion → not a confirmed breakout.
    vols = _wkvol(np.full(50, 1_000_000.0))
    r = classify_stage(closes, vols, None)
    assert r is not None and r["stage"] == 2
    assert r["broke_resistance"] is True
    assert r["volume_confirms"] is False
    assert r["transition"] is False  # unconfirmed MA reclaim is not flagged
    # It used to share a name with the breakouts that did have volume behind
    # them, which is the whole reason the split exists. Still stage 2 - the
    # label changed, nothing left the screen.
    assert r["substage"] == "2A_unconfirmed_breakout"
    assert r["breakout_basis"] in {"tested_range", "rolling_high"}


def test_none_when_insufficient_history():
    assert classify_stage(_wk(np.linspace(10, 20, 20)), None, None) is None


def test_mansfield_rs_sign_positive_when_outperforming():
    # Stock rises faster than benchmark → Mansfield RS positive.
    stock = _wk(np.linspace(50, 160, 120))
    bench = _wk(np.linspace(100, 110, 120))
    r = classify_stage(stock, None, bench)
    assert r is not None
    assert r["mansfield_rs"] is not None
    assert r["mansfield_sign"] == 1


def test_borderline_history_flat_after_decline_is_stage_1():
    # Only ~38 weekly bars: a short decline then a flat base. The 30w SMA is
    # flat at the end, and the discriminator must still resolve (via the
    # origin slope anchored at the first valid SMA bar) to Stage 1 — NOT fall
    # back to a price-position coin-flip. Before the fix, origin_slope needed
    # ~65 bars and slope_prior was None at this length.
    down = np.linspace(150, 100, 6)
    base = 100 + np.sin(np.linspace(0, 5 * np.pi, 32)) * 1.2
    r = classify_stage(_wk(np.concatenate([down, base])), None, None)
    assert r is not None
    assert r["ma_direction"] == "flat"
    assert r["stage"] == 1


def test_borderline_history_flat_after_advance_is_stage_3():
    # Symmetric to the above: a short advance then a flat top at borderline
    # history → flat 30w SMA whose origin still leans up → Stage 3.
    up = np.linspace(60, 150, 6)
    top = 150 + np.sin(np.linspace(0, 5 * np.pi, 34)) * 1.2
    r = classify_stage(_wk(np.concatenate([up, top])), None, None)
    assert r is not None
    assert r["ma_direction"] == "flat"
    assert r["stage"] == 3


def test_confidence_capped_when_no_benchmark():
    # With no benchmark (no Mansfield RS confirmation) the stage call rests on
    # price-vs-MA alone and must not read as high confidence.
    r = classify_stage(_wk(np.linspace(50, 150, 90)), None, None)
    assert r is not None
    assert r["stage"] == 2
    assert r["mansfield_sign"] is None
    assert r["confidence"] <= 0.6


def test_confidence_higher_with_rs_confirmation():
    # Same clean uptrend but WITH a lagging benchmark → RS confirms Stage 2,
    # so confidence should exceed the no-RS cap.
    stock = _wk(np.linspace(50, 160, 120))
    bench = _wk(np.linspace(100, 108, 120))
    r = classify_stage(stock, None, bench)
    assert r is not None
    assert r["stage"] == 2
    assert r["confidence"] > 0.6


def test_rising_30w_inside_established_range_is_stage_3_not_stage_2():
    up = np.linspace(50, 100, 40)
    top_range = 100 + np.sin(np.linspace(0, 8 * np.pi, 60)) * 8
    r = classify_stage(_wk(np.concatenate([up, top_range])), None, None)
    assert r is not None
    assert r["stage"] == 3
    assert r["substage"] in {"3A_early_distribution", "3B_confirmed_distribution"}
    assert r["stage_range_state"] == "inside_range"
    assert r["stage_origin"] == "from_advance"
    assert r["stage_trade_bias"] == "neutral"


def test_long_term_crash_recovery_range_stays_stage_1():
    crash = np.linspace(220, 35, 90)
    recovery = np.linspace(35, 88, 80)
    base = 90 + np.sin(np.linspace(0, 8 * np.pi, 58)) * 12
    base[-1] = 99.0
    r = classify_stage(_wk(np.concatenate([crash, recovery, base])), None, None)
    assert r is not None
    assert r["stage"] == 1
    assert r["substage"] == "1C_pre_breakout"
    assert r["stage_range_state"] == "inside_range"
    assert r["stage_origin"] == "from_decline"
    assert r["long_term_context"] == "secular_recovery"
    assert r["secular_recovery_score"] >= 55
    assert r["near_secular_resistance"] is True


def test_short_history_reports_unknown_long_horizon_not_a_fabricated_one():
    """A 60-week ticker must not report a "10-year" range position.

    tail(min(weeks, len)) used to return the same 60-week figure for the 104,
    156, 260 and 520-week windows alike, with nothing marking them as
    approximations — and those values drive the long-horizon routing.
    """
    r = classify_stage(_wk(np.linspace(50, 80, 60)), None, None)
    assert r is not None
    for key in ("range_104w_pos", "range_156w_pos", "range_260w_pos", "range_520w_pos"):
        assert r[key] is None, key
    assert r["upper_long_term_window_weeks"] is None
    assert r["long_term_context"] == "insufficient_history"
    assert r["secular_recovery_score"] is None


def test_deep_history_distinguishes_the_multi_year_windows():
    """With 12 years the windows are genuinely different lengths, not copies."""
    rng = np.random.default_rng(7)
    series = 100 + np.cumsum(rng.normal(0, 2, 624))
    r = classify_stage(_wk(np.abs(series) + 20), None, None)
    assert r is not None
    positions = {r["range_104w_pos"], r["range_156w_pos"], r["range_260w_pos"], r["range_520w_pos"]}
    assert None not in positions
    assert len(positions) > 1  # they would be identical under truncation
    assert r["upper_long_term_window_weeks"] == 520
    assert r["long_term_context"] != "insufficient_history"


def test_long_term_recovery_without_box_is_stage_1_transition():
    crash = np.linspace(450, 23, 120)
    recovery = np.linspace(23, 40, 120)
    late_recovery = np.array([37, 35, 38, 33, 40, 41, 45, 46, 41, 44, 43, 46])
    bench = _wk(np.linspace(100, 120, len(crash) + len(recovery) + len(late_recovery)))
    r = classify_stage(_wk(np.concatenate([crash, recovery, late_recovery])), None, bench)
    assert r is not None
    assert r["stage"] == 1
    assert r["substage"] == "1C_pre_breakout"
    assert r["stage_origin"] == "from_decline"
    assert r["stage_trade_bias"] == "long"
    assert r["long_term_context"] == "secular_recovery"
    # 252 weeks of data: the 156-week window is real, the 260-week one is not.
    # It used to be reported anyway, computed from whatever existed.
    assert r["range_156w_pos"] is not None
    assert r["range_260w_pos"] is None
    assert r["range_520w_pos"] is None
    assert r["upper_long_term_window_weeks"] == 156
    assert r["long_term_drawdown_pct"] >= 50
    assert "long_term_recovery_context" in r["structure_notes"]
    assert "secular_recovery" in r["structure_notes"]


def test_short_history_does_not_get_secular_recovery_context():
    crash = np.linspace(120, 45, 35)
    recovery = np.linspace(45, 80, 45)
    r = classify_stage(_wk(np.concatenate([crash, recovery])), None, None)
    assert r is not None
    assert r["long_term_context"] != "secular_recovery"
    assert r["secular_recovery_score"] is None


def test_stage4_breakdown_does_not_require_volume():
    base = 100 + np.sin(np.linspace(0, 8 * np.pi, 60)) * 4
    breakdown = np.concatenate([base, [88.0]])
    vols = np.full(len(breakdown), 1_000_000.0)
    r = classify_stage(_wk(breakdown), _wkvol(vols), None)
    assert r is not None
    assert r["stage"] == 4
    assert r["substage"] == "4A_fresh_breakdown"
    assert r["stage_trade_bias"] == "short"
    assert r["breakdown_volume_ratio"] == 1.0


def test_stage4_weak_rally_into_falling_30w():
    failed_base = 100 + np.sin(np.linspace(0, 5 * np.pi, 45)) * 4
    decline = np.linspace(92, 70, 14)
    weak_rally = np.linspace(70, 82, 8)
    r = classify_stage(_wk(np.concatenate([failed_base, decline, weak_rally])), None, None)
    assert r is not None
    assert r["stage"] == 4
    assert r["substage"] == "4C_weak_rally"
    assert r["short_quality_score"] >= 60


def test_extended_downside_caps_short_quality():
    r = classify_stage(_wk(np.linspace(150, 40, 90)), None, None)
    assert r is not None
    assert r["stage"] == 4
    assert r["substage"] == "4B_decline"
    assert r["short_quality_score"] < 45


def test_stage4_vertical_rebound_is_avoid_not_short_trigger():
    decline = np.linspace(160, 20, 70)
    rebound = np.linspace(20, 80, 8)
    r = classify_stage(_wk(np.concatenate([decline, rebound])), None, None)
    assert r is not None
    assert r["stage"] == 4
    assert r["substage"] == "4B_decline"
    assert r["short_quality_score"] < 45
    assert r["stage_trade_bias"] == "avoid"


def test_stage1_pre_breakout_substage_inside_upper_base():
    down = np.linspace(160, 85, 55)
    base = 100 + np.sin(np.linspace(0, 8 * np.pi, 58)) * 7
    base[-1] = 106.0
    r = classify_stage(_wk(np.concatenate([down, base])), None, None)
    assert r is not None
    assert r["stage"] == 1
    assert r["substage"] == "1C_pre_breakout"
    assert r["stage_range_state"] == "inside_range"


def test_extended_breakout_is_stage2c_not_fresh_entry():
    base = np.full(45, 100.0) + np.sin(np.linspace(0, 6 * np.pi, 45)) * 1.0
    rip = np.array([118.0, 132.0, 146.0, 160.0, 174.0])
    closes = _wkvol(np.concatenate([base, rip]))
    vols = _wkvol(np.concatenate([np.full(45, 1_000_000.0), np.full(5, 3_200_000.0)]))
    r = classify_stage(closes, vols, None)
    assert r is not None
    assert r["stage"] == 2
    assert r["broke_resistance"] is True
    assert r["substage"] == "2C_extended_advance"
    assert r["transition"] is False
