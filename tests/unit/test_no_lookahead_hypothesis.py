"""Property-based no-lookahead tests for indicators.

Invariant: for an OHLCV series `df`, indicator(df).iloc[k] must depend only
on df.iloc[:k+1]. We verify by computing the indicator on the full frame and
on a truncated copy and checking the prefix is identical.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from stock_scout.indicators.highs_lows import (
    close_location_value,
    distance_to_52w_high_pct,
    distance_to_52w_low_pct,
    rolling_high,
    rolling_low,
)
from stock_scout.indicators.momentum import (
    relative_strength_line,
    roc,
    rs_score_vs_benchmark,
    rsi,
)
from stock_scout.indicators.moving_averages import ema, is_rising, sma
from stock_scout.indicators.patterns import range_contraction, vcp_score
from stock_scout.indicators.volatility import adr_pct, atr, true_range
from stock_scout.indicators.volume import (
    avg_dollar_volume,
    avg_volume,
    volume_dryup_score,
    volume_ratio,
)


def _frame_from_seed(seed: int, n: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = 50 + rng.normal(0, 1, n).cumsum() * 0.4
    close = np.maximum(close, 1.0)
    spread = np.abs(rng.normal(0, 0.5, n)) + 0.2
    high = close + spread
    low = close - spread
    open_ = close + rng.normal(0, 0.2, n)
    vol = rng.integers(50_000, 5_000_000, n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(30, 70))
def test_sma_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = sma(df["close"], 20)
    trunc = sma(df["close"].iloc[: k + 1], 20)
    # Compare on the prefix; both must equal where defined.
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(30, 70))
def test_ema_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = ema(df["close"], 20)
    trunc = ema(df["close"].iloc[: k + 1], 20)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(60, 200), k=st.integers(20, 50))
def test_rsi_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = rsi(df["close"], 14)
    trunc = rsi(df["close"].iloc[: k + 1], 14)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 200), k=st.integers(40, 80))
def test_atr_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = atr(df, 14)
    trunc = atr(df.iloc[: k + 1], 14)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(120, 250), k=st.integers(60, 120))
def test_range_contraction_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = range_contraction(df, 10, 50)
    trunc = range_contraction(df.iloc[: k + 1], 10, 50)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(120, 200), k=st.integers(60, 100))
def test_vcp_score_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = vcp_score(df, 50)
    trunc = vcp_score(df.iloc[: k + 1], 50)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


# ---------------------------------------------------------------------------
# Additional coverage: full indicator surface area
# ---------------------------------------------------------------------------


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(30, 70))
def test_is_rising_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = is_rising(df["close"], 20)
    trunc = is_rising(df["close"].iloc[: k + 1], 20)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(30, 70))
def test_roc_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = roc(df["close"], 21)
    trunc = roc(df["close"].iloc[: k + 1], 21)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(30, 70))
def test_true_range_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = true_range(df)
    trunc = true_range(df.iloc[: k + 1])
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(80, 250), k=st.integers(40, 70))
def test_adr_pct_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = adr_pct(df, 20)
    trunc = adr_pct(df.iloc[: k + 1], 20)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(60, 100))
def test_avg_volume_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = avg_volume(df["volume"], 50)
    trunc = avg_volume(df["volume"].iloc[: k + 1], 50)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(60, 100))
def test_avg_dollar_volume_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = avg_dollar_volume(df["close"], df["volume"], 50)
    trunc = avg_dollar_volume(df["close"].iloc[: k + 1], df["volume"].iloc[: k + 1], 50)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(60, 100))
def test_volume_ratio_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = volume_ratio(df["volume"], 50)
    trunc = volume_ratio(df["volume"].iloc[: k + 1], 50)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(120, 250), k=st.integers(60, 100))
def test_volume_dryup_score_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = volume_dryup_score(df["volume"])
    trunc = volume_dryup_score(df["volume"].iloc[: k + 1])
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(40, 80))
def test_rolling_high_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = rolling_high(df["close"], 63)
    trunc = rolling_high(df["close"].iloc[: k + 1], 63)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(40, 80))
def test_rolling_low_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = rolling_low(df["close"], 63)
    trunc = rolling_low(df["close"].iloc[: k + 1], 63)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(120, 260), k=st.integers(60, 120))
def test_distance_to_52w_high_pct_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    # Use shorter window for synthetic series (252 needs more bars than n).
    full = distance_to_52w_high_pct(df["close"], window=60)
    trunc = distance_to_52w_high_pct(df["close"].iloc[: k + 1], window=60)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), n=st.integers(120, 260), k=st.integers(60, 120))
def test_distance_to_52w_low_pct_no_lookahead(seed: int, n: int, k: int):
    if k >= n:
        return
    df = _frame_from_seed(seed, n)
    full = distance_to_52w_low_pct(df["close"], window=60)
    trunc = distance_to_52w_low_pct(df["close"].iloc[: k + 1], window=60)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    seed=st.integers(0, 10_000),
    n=st.integers(60, 200),
    k=st.integers(20, 80),
    window=st.sampled_from([1, 5, 20]),
)
def test_close_location_value_no_lookahead(seed: int, n: int, k: int, window: int):
    if k >= n or k < window:
        return
    df = _frame_from_seed(seed, n)
    full = close_location_value(df, window)
    trunc = close_location_value(df.iloc[: k + 1], window)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed_t=st.integers(0, 10_000), seed_b=st.integers(0, 10_000), n=st.integers(80, 200), k=st.integers(30, 70))
def test_relative_strength_line_no_lookahead(seed_t: int, seed_b: int, n: int, k: int):
    if k >= n:
        return
    t = _frame_from_seed(seed_t, n)["close"]
    b = _frame_from_seed(seed_b, n)["close"]
    full = relative_strength_line(t, b)
    trunc = relative_strength_line(t.iloc[: k + 1], b.iloc[: k + 1])
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed_t=st.integers(0, 10_000), seed_b=st.integers(0, 10_000), n=st.integers(100, 250), k=st.integers(40, 90))
def test_rs_score_vs_benchmark_no_lookahead(seed_t: int, seed_b: int, n: int, k: int):
    if k >= n:
        return
    t = _frame_from_seed(seed_t, n)["close"]
    b = _frame_from_seed(seed_b, n)["close"]
    full = rs_score_vs_benchmark(t, b, 63)
    trunc = rs_score_vs_benchmark(t.iloc[: k + 1], b.iloc[: k + 1], 63)
    pd.testing.assert_series_equal(full.iloc[: k + 1], trunc, check_names=False)


def test_peek_ahead_negative_sanity():
    """Toy lookahead indicator must FAIL the same equality test, proving the harness works."""
    s = pd.Series(np.linspace(1.0, 100.0, 100))
    peek = lambda x: x.shift(-1)  # each bar copies the NEXT bar's value
    full = peek(s)
    trunc = peek(s.iloc[: 50 + 1])
    # full.iloc[50] sees s.iloc[51]; trunc.iloc[50] is NaN. Must differ.
    import pytest

    with pytest.raises(AssertionError):
        pd.testing.assert_series_equal(full.iloc[: 50 + 1], trunc, check_names=False)
