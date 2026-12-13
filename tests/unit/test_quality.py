from __future__ import annotations

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from stock_scout.data.quality import (
    CrossProviderCheckConfig,
    QualityCheckConfig,
    check_cross_provider_quote,
    check_frame,
)


def _ohlcv(n: int = 260, base_price: float = 100.0, base_vol: int = 1_000_000) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n)
    rng = np.random.default_rng(42)
    close = base_price + rng.normal(0, 1, n).cumsum() * 0.1
    open_ = close + rng.normal(0, 0.3, n)
    # High/low must actually bound open AND close (a valid bar), otherwise the
    # frame is structurally invalid — the OHLC-relationship quality check would
    # (correctly) flag it.
    high = np.maximum(open_, close) + 0.8
    low = np.minimum(open_, close) - 0.8
    return pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.integers(base_vol // 2, base_vol * 2, n),
        },
        index=idx,
    )


def test_clean_frame_returns_no_issues():
    df = _ohlcv()
    issues = check_frame(df, ticker="AAPL", today=df.index.max().date())
    assert issues == []


def test_empty_frame_returns_error():
    issues = check_frame(pd.DataFrame(), ticker="X", today=date.today())
    assert any(i.code == "empty_frame" and i.severity == "error" for i in issues)


def test_insufficient_history_warns():
    df = _ohlcv(n=50)
    issues = check_frame(df, ticker="X", today=df.index.max().date(), cfg=QualityCheckConfig(min_bars=250))
    assert any(i.code == "insufficient_history" for i in issues)


def test_stale_data_warns():
    df = _ohlcv()
    last = df.index.max().date()
    # 10 trading days in the future = staleness 10
    today = (pd.Timestamp(last) + pd.tseries.offsets.BDay(10)).date()
    issues = check_frame(df, ticker="X", today=today)
    assert any(i.code == "stale_data" for i in issues)


def test_ohlc_high_below_low_is_error():
    df = _ohlcv()
    # Swap so high < low on one bar — structurally impossible.
    hi_col, lo_col = df.columns.get_loc("high"), df.columns.get_loc("low")
    df.iloc[7, hi_col], df.iloc[7, lo_col] = df.iloc[7, lo_col], df.iloc[7, hi_col]
    issues = check_frame(df, ticker="X", today=df.index.max().date())
    assert any(i.code == "ohlc_high_below_low" and i.severity == "error" for i in issues)


def test_ohlc_close_outside_bounds_warns():
    df = _ohlcv()
    # Push close above the bar's high on a single row -> out-of-bounds warning.
    df.iloc[9, df.columns.get_loc("close")] = df.iloc[9, df.columns.get_loc("high")] + 5.0
    issues = check_frame(df, ticker="X", today=df.index.max().date())
    assert any(i.code == "ohlc_out_of_bounds" for i in issues)


def test_negative_volume_is_error():
    df = _ohlcv()
    df.iloc[5, df.columns.get_loc("volume")] = -1
    issues = check_frame(df, ticker="X", today=df.index.max().date())
    assert any(i.code == "negative_volume" and i.severity == "error" for i in issues)


def test_suspicious_jump_with_low_volume_warns():
    df = _ohlcv()
    df.iloc[-1, df.columns.get_loc("close")] = df["close"].iloc[-2] * 1.30  # +30% jump
    df.iloc[-1, df.columns.get_loc("volume")] = int(df["volume"].iloc[-50:-1].mean() * 0.3)
    issues = check_frame(df, ticker="X", today=df.index.max().date())
    assert any(i.code == "suspicious_jump" for i in issues)


def test_trading_day_gap_warns():
    df = _ohlcv()
    df = df.drop(df.index[100:115])  # remove ~3 weeks
    issues = check_frame(df, ticker="X", today=df.index.max().date())
    assert any(i.code == "trading_day_gap" for i in issues)


def test_cross_provider_close_mismatch_errors_at_5pct():
    issues = check_cross_provider_quote(
        ticker="X",
        primary_close=100.0,
        primary_volume=None,
        primary_timestamp=None,
        secondary_close=106.0,
        secondary_volume=None,
        secondary_timestamp=None,
    )
    assert any(i.code == "close_mismatch" and i.severity == "error" for i in issues)


def test_cross_provider_close_warning_between_1_and_5pct():
    issues = check_cross_provider_quote(
        ticker="X",
        primary_close=100.0,
        primary_volume=None,
        primary_timestamp=None,
        secondary_close=101.5,
        secondary_volume=None,
        secondary_timestamp=None,
    )
    assert any(i.code == "close_warning" and i.severity == "warning" for i in issues)


def test_cross_provider_missing_secondary_returns_no_quote():
    issues = check_cross_provider_quote(
        ticker="X",
        primary_close=100.0,
        primary_volume=None,
        primary_timestamp=None,
        secondary_close=None,
        secondary_volume=None,
        secondary_timestamp=None,
    )
    assert any(i.code == "no_secondary_quote" for i in issues)
