from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.indicators.highs_lows import distance_to_52w_high_pct, rolling_high
from stock_scout.indicators.momentum import (
    percentile_of,
    roc,
    rs_score_vs_benchmark,
    weighted_rs_score,
)
from stock_scout.indicators.moving_averages import ema, is_rising, sma
from stock_scout.indicators.volatility import atr, true_range
from stock_scout.indicators.volume import (
    avg_volume,
    pocket_pivot,
    up_down_volume_ratio,
    volume_expansion_ratio,
    volume_ratio,
)


def test_sma_known_values():
    s = pd.Series([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float)
    out = sma(s, 3)
    # First 2 entries should be NaN (min_periods=window)
    assert pd.isna(out.iloc[0])
    assert pd.isna(out.iloc[1])
    # Third entry: mean(1,2,3) = 2.0
    assert out.iloc[2] == pytest.approx(2.0)
    # Last entry: mean(8,9,10) = 9.0
    assert out.iloc[-1] == pytest.approx(9.0)


def test_sma_no_lookahead():
    s = pd.Series(np.arange(50, dtype=float))
    out = sma(s, 5)
    # Perturb a future value and verify the past doesn't change
    s2 = s.copy()
    s2.iloc[40] = 99999
    out2 = sma(s2, 5)
    pd.testing.assert_series_equal(out.iloc[:36], out2.iloc[:36])


def test_ema_seeded():
    s = pd.Series([100.0] * 30)
    out = ema(s, 10)
    # On a flat series, EMA equals the constant after seeding
    assert out.iloc[-1] == pytest.approx(100.0)


def test_is_rising():
    s = pd.Series([1, 2, 3, 4, 5], dtype=float)
    out = is_rising(s, 2)
    # is_rising at index i: s[i] > s[i-2]. So at index 2: 3>1 True; index 3: 4>2 True
    assert out.iloc[2]  # 3 > 1
    assert out.iloc[4]  # 5 > 3
    assert pd.isna(out.iloc[0]) or not out.iloc[0]


def test_true_range_basic():
    df = pd.DataFrame(
        {
            "open": [10, 11, 12],
            "high": [12, 13, 14],
            "low": [9, 10, 11],
            "close": [11, 12, 13],
        }
    )
    tr = true_range(df)
    # First TR: high-low only (no prev close): 12-9 = 3
    assert tr.iloc[0] == pytest.approx(3.0)
    # Second: max(13-10, |13-11|, |10-11|) = max(3,2,1) = 3
    assert tr.iloc[1] == pytest.approx(3.0)


def test_atr_constant_range():
    """If range is constant 2 every bar, ATR is exactly 2."""
    closes = np.array([100.0] * 20)
    df = pd.DataFrame(
        {
            "open": closes,
            "high": closes + 1,
            "low": closes - 1,
            "close": closes,
        }
    )
    a = atr(df, 5)
    assert a.iloc[-1] == pytest.approx(2.0)


def test_rolling_high():
    s = pd.Series([1, 5, 3, 2, 7, 4, 1, 9, 2], dtype=float)
    h = rolling_high(s, 3)
    # at idx 2: max(1,5,3)=5; idx 4: max(3,2,7)=7; idx 7: max(4,1,9)=9
    assert h.iloc[2] == 5.0
    assert h.iloc[4] == 7.0
    assert h.iloc[7] == 9.0


def test_distance_to_52w_high_negative_below():
    closes = pd.Series([100, 110, 120, 100, 90], dtype=float)
    d = distance_to_52w_high_pct(closes, window=5)
    # at idx 0: rolling_high(window=5, min_periods=1) is 100, close 100 -> 0
    assert d.iloc[0] == pytest.approx(0.0)
    # at idx 4: rolling_high is 120, close 90 -> (90-120)/120*100 = -25%
    assert d.iloc[4] == pytest.approx(-25.0)


def test_volume_ratio():
    # avg_volume is rolling, so the window at the last bar INCLUDES that bar.
    # 49 prior bars at 100 + last bar at 200 -> avg = 102; ratio = 200/102 ≈ 1.96
    v = pd.Series(np.concatenate([[100.0] * 50, [200.0]]))
    r = volume_ratio(v, 50)
    assert r.iloc[-1] == pytest.approx(200.0 / 102.0, rel=1e-6)
    assert r.iloc[-2] == pytest.approx(1.0)  # all prior bars uniform


def test_up_down_volume_ratio_accumulation():
    # Up-days carry big volume, down-days small volume -> ratio > 1 (accumulation)
    n = 60
    close = pd.Series(np.where(np.arange(n) % 2 == 0, 1.0, -1.0)).cumsum() + 100
    # even idx = up move (diff > 0), odd idx = down move (diff < 0)
    volume = pd.Series([300.0 if i % 2 == 0 else 100.0 for i in range(n)])
    r = up_down_volume_ratio(close, volume, 50)
    assert r.iloc[-1] > 1.0


def test_volume_expansion_ratio():
    # Flat 100 for 50 bars then a 5-bar burst at 300 -> fast/slow > 1
    v = pd.Series([100.0] * 50 + [300.0] * 5)
    r = volume_expansion_ratio(v, 5, 50)
    assert r.iloc[-1] > 1.5


def test_pocket_pivot_detects_up_volume_surge():
    # 11 prior bars: alternating, with the biggest DOWN-day volume = 200.
    # Final bar is an UP-day with volume 250 > 200 -> pocket pivot True.
    close = pd.Series([100, 99, 100, 98, 100, 99, 100, 98, 100, 99, 100, 101], dtype=float)
    volume = pd.Series([100, 200, 100, 150, 100, 120, 100, 180, 100, 110, 100, 250], dtype=float)
    pp = pocket_pivot(close, volume, lookback=10)
    assert bool(pp.iloc[-1]) is True


def test_pocket_pivot_false_on_weak_up_volume():
    close = pd.Series([100, 99, 100, 98, 100, 99, 100, 98, 100, 99, 100, 101], dtype=float)
    # Final up-day volume 150 < largest prior down-day volume 200 -> not a pivot.
    volume = pd.Series([100, 200, 100, 150, 100, 120, 100, 180, 100, 110, 100, 150], dtype=float)
    pp = pocket_pivot(close, volume, lookback=10)
    assert bool(pp.iloc[-1]) is False


def test_roc_basic():
    s = pd.Series([100.0, 105.0, 110.0, 115.0, 120.0])
    r = roc(s, 2)
    # idx 2: 110/100 - 1 = 10%
    assert r.iloc[2] == pytest.approx(10.0)


def test_percentile_of_basic():
    pop = [10.0, 20.0, 30.0, 40.0, 50.0]
    # Value above all -> ~90 (midpoint of the top element)
    assert percentile_of(50.0, pop) == pytest.approx(90.0)
    # Value below all
    assert percentile_of(5.0, pop) == pytest.approx(0.0)
    # Middle value
    assert percentile_of(30.0, pop) == pytest.approx(50.0)
    # Edge cases
    assert percentile_of(None, pop) is None
    assert percentile_of(10.0, []) is None


def test_percentile_of_min_population_guard():
    pop = [10.0, 20.0, 30.0]
    # Below the floor the percentile is statistically meaningless -> None.
    assert percentile_of(30.0, pop, min_population=30) is None
    # Exactly at / above the floor -> normal rank.
    assert percentile_of(30.0, pop, min_population=3) == pytest.approx(83.33, abs=0.1)
    # NaNs don't count toward the population for the floor check.
    pop_with_nan = [10.0, 20.0, float("nan")]
    assert percentile_of(20.0, pop_with_nan, min_population=3) is None
    # Default (min_population=1) preserves the original behaviour.
    assert percentile_of(30.0, pop) == pytest.approx(83.33, abs=0.1)


def test_weighted_rs_score():
    idx = pd.bdate_range("2022-01-03", periods=300)
    # Strong, persistent outperformer vs a near-flat benchmark.
    strong = pd.Series(np.linspace(100, 220, 300), index=idx)
    bench = pd.Series(np.linspace(100, 108, 300), index=idx)
    w = weighted_rs_score(strong, bench)
    assert float(w.iloc[-1]) > 0.0  # leader scores positive
    # A laggard (underperforms benchmark) scores negative.
    weak = pd.Series(np.linspace(100, 96, 300), index=idx)
    w2 = weighted_rs_score(weak, bench)
    assert float(w2.iloc[-1]) < 0.0
    # Graceful degradation: with < 252 bars only the shorter windows contribute,
    # but a value is still produced (not empty/NaN at the last bar).
    short = weighted_rs_score(strong.iloc[:80], bench.iloc[:80])
    assert short.notna().iloc[-1]
    # Mismatched weights/windows is a programming error.
    with pytest.raises(ValueError):
        weighted_rs_score(strong, bench, windows=(63, 126), weights=(1.0,))


def test_rs_score_differential():
    a = pd.Series([100.0] * 70)
    b = pd.Series([100.0] * 70)
    # both flat -> rs differential = 0
    rs = rs_score_vs_benchmark(a, b, 63)
    assert rs.iloc[-1] == pytest.approx(0.0, abs=1e-9)

    # Ticker outperforms by 10% over 63d
    a2 = pd.Series(np.linspace(100, 110, 70))
    rs2 = rs_score_vs_benchmark(a2, b, 63)
    assert rs2.iloc[-1] > 5.0
