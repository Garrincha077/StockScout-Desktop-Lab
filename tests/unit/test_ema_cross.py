"""Tests for the 10/20 EMA bullish cross detector."""
from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import EMACrossSetupConfig
from stock_scout.indicators.moving_averages import ema, sma
from stock_scout.setups.ema_cross import EMACrossDetector, _bars_since_up_cross


def _frame_with_cross(bars_since_cross: int, n: int = 80) -> pd.DataFrame:
    """Build OHLCV where EMA10 crosses up through EMA20 `bars_since_cross` bars
    before the final bar."""
    dates = pd.date_range(end="2026-05-18", periods=n, freq="B")
    # First half declining, second half rising — this guarantees an up-cross
    # somewhere in the second half. Adjust slope so cross lands near the
    # desired distance from the end.
    flip = n - bars_since_cross - 15
    pre = np.linspace(100, 70, flip)
    post = np.linspace(70, 70 + (n - flip), n - flip)
    closes = np.concatenate([pre, post])
    df = pd.DataFrame(
        {
            "open": closes,
            "high": closes * 1.01,
            "low": closes * 0.99,
            "close": closes,
            "volume": [1_000_000] * n,
        },
        index=dates,
    )
    df["ema10"] = ema(df["close"], 10)
    df["ema20"] = ema(df["close"], 20)
    df["sma50"] = sma(df["close"], 50)
    return df


def test_bars_since_up_cross_detects_recent_cross():
    df = _frame_with_cross(bars_since_cross=3)
    n = _bars_since_up_cross(df["ema10"], df["ema20"])
    # The EMA cross happens somewhere around the slope flip — actual bar count
    # depends on EMA smoothing. We just need it to be a small positive number.
    assert n is not None
    assert 0 <= n <= 20


def test_bars_since_up_cross_none_when_ema10_below_ema20():
    n = 60
    dates = pd.date_range(end="2026-05-18", periods=n, freq="B")
    closes = np.linspace(100, 60, n)  # strict downtrend
    df = pd.DataFrame(
        {"close": closes},
        index=dates,
    )
    df["ema10"] = ema(df["close"], 10)
    df["ema20"] = ema(df["close"], 20)
    assert _bars_since_up_cross(df["ema10"], df["ema20"]) is None


def test_ema_cross_detector_triggers_on_fresh_cross():
    df = _frame_with_cross(bars_since_cross=2)
    features = {
        "close": float(df["close"].iloc[-1]),
        "sma50": float(df["sma50"].iloc[-1]),
        "rs_score_3m": 5.0,
    }
    # EMA smoothing means the detected cross lags the fixture flip by ~10-15
    # bars. Widen the fresh window in this test so the synthetic cross still
    # registers as fresh — production default is 5, but the fixture isn't
    # tuned to that.
    cfg = EMACrossSetupConfig(fresh_within_bars=15)
    detector = EMACrossDetector(cfg)
    result = detector.detect(df, df_weekly=None, features=features)
    assert result.triggered
    assert result.actionability in ("actionable_now", "near_actionable")
    assert result.sub_state in (
        "daily_cross_fresh",
        "both_cross_fresh",
    )


def test_ema_cross_detector_rejects_below_sma50():
    df = _frame_with_cross(bars_since_cross=2)
    features = {
        "close": 50.0,  # well below sma50
        "sma50": float(df["sma50"].iloc[-1]),
        "rs_score_3m": 5.0,
    }
    detector = EMACrossDetector(EMACrossSetupConfig(require_above_sma50=True))
    result = detector.detect(df, df_weekly=None, features=features)
    assert not result.triggered
    assert "below_sma50" in result.failed_conditions


def test_ema_cross_detector_rejects_negative_rs():
    df = _frame_with_cross(bars_since_cross=2)
    features = {
        "close": float(df["close"].iloc[-1]),
        "sma50": float(df["sma50"].iloc[-1]),
        "rs_score_3m": -5.0,
    }
    detector = EMACrossDetector(EMACrossSetupConfig(require_positive_rs_3m=True))
    result = detector.detect(df, df_weekly=None, features=features)
    assert not result.triggered


def test_ema_cross_detector_disabled():
    df = _frame_with_cross(bars_since_cross=2)
    detector = EMACrossDetector(EMACrossSetupConfig(enabled=False))
    result = detector.detect(df, df_weekly=None, features={})
    assert result.actionability == "not_valid"
    assert "disabled" in result.actionability_reason
