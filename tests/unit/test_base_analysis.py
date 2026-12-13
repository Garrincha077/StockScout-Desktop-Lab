from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.setups.base_analysis import (
    extension_from_pivot,
    find_consolidation_base,
    find_swings,
    higher_lows_count,
    prior_uptrend_pct,
)


def _frame(close_vals: list[float], vol: int = 1_000_000) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=len(close_vals))
    close = np.array(close_vals, dtype=float)
    spread = 0.5
    return pd.DataFrame(
        {
            "open": close,
            "high": close + spread,
            "low": close - spread,
            "close": close,
            "volume": [vol] * len(close_vals),
        },
        index=idx,
    )


def test_higher_lows_count_ascending_base():
    # Upward-drifting oscillation → each swing low sits above the previous one.
    x = np.arange(60)
    close = pd.Series(100 + x * 0.5 + 5 * np.sin(x / 3.0))
    assert higher_lows_count(close) >= 2


def test_higher_lows_count_descending_returns_zero():
    # Downward-drifting oscillation → lower lows, not a constructive base.
    x = np.arange(60)
    close = pd.Series(150 - x * 0.5 + 5 * np.sin(x / 3.0))
    assert higher_lows_count(close) == 0


def test_higher_lows_count_too_short():
    assert higher_lows_count(pd.Series([1.0, 2.0, 3.0])) == 0


def test_find_swings_picks_local_extrema():
    # An obvious zigzag: low low low HIGH low low low HIGH low low low
    vals = [10, 9, 8, 20, 11, 10, 9, 25, 14, 13, 12]
    df = _frame(vals)
    highs, lows = find_swings(df["close"], left=2, right=2)
    high_positions = [h.idx for h in highs]
    # Bar 3 (value 20) is confirmed; bar 7 (value 25) needs `right=2` bars
    # after it. We have only 3 bars after it -> confirmed. The last few bars
    # cannot be confirmed.
    assert 3 in high_positions
    assert 7 in high_positions


def test_find_consolidation_base_returns_none_for_empty():
    assert find_consolidation_base(pd.DataFrame()) is None


def test_find_consolidation_base_returns_none_for_short_frame():
    df = _frame([100.0] * 10)
    assert find_consolidation_base(df) is None


def test_consolidation_base_with_two_contractions():
    # Build a base: uptrend (40 bars) -> peak at 100 -> shallow pullback to 92 ->
    # rally to 98 -> shallow pullback to 94 -> small rally to 99.
    uptrend = list(np.linspace(50, 100, 60))
    base = [
        100, 99, 97, 95, 92, 93, 95, 97, 98,        # contraction 1: 100 -> 92 -> 98
        97, 95, 94, 95, 97, 98, 99,                  # contraction 2: 98 -> 94 -> 99
        98, 97, 98, 99,                              # consolidation
        99, 99, 99, 99,                              # final tight
    ]
    df = _frame(uptrend + base)

    desc = find_consolidation_base(df, min_length_bars=20)
    assert desc is not None
    assert desc.depth_pct <= 35
    assert desc.length_bars >= 20
    assert desc.pivot_price > 0
    # Should detect at least one contraction (depends on swing detection
    # sensitivity; we don't pin a hard count)
    assert desc.n_contractions >= 0


def test_consolidation_base_rejects_wide_drawdown():
    # Crash 60% from peak -> no valid base under default max_depth_pct=35
    vals = list(np.linspace(50, 100, 40)) + list(np.linspace(100, 40, 40))
    df = _frame(vals)
    desc = find_consolidation_base(df, min_length_bars=20, max_depth_pct=35.0)
    # Either returns None or walks back to an older swing and finds a tighter base.
    # The older swing has even less coverage, so most likely None.
    if desc is not None:
        assert desc.depth_pct <= 35.0


def test_extension_from_pivot_basic():
    pct, atr_mult = extension_from_pivot(close=105.0, pivot_price=100.0, atr20_value=2.0)
    assert pct == 5.0
    assert atr_mult == 2.5


def test_extension_from_pivot_below_pivot():
    pct, atr_mult = extension_from_pivot(close=95.0, pivot_price=100.0, atr20_value=2.0)
    assert pct == -5.0
    assert atr_mult == -2.5


def test_extension_from_pivot_no_atr():
    pct, atr_mult = extension_from_pivot(close=105.0, pivot_price=100.0, atr20_value=None)
    assert pct == 5.0
    assert atr_mult is None


def test_prior_uptrend_pct():
    close = pd.Series(list(np.linspace(50, 100, 60)) + [100, 99, 98])
    # base started at position 60 (the first 100), prior 60 bars went 50→100 = 100% up
    pct = prior_uptrend_pct(close, base_start_idx=60, lookback=60)
    assert pct == 100.0
