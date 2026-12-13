from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.pipeline.regime import (
    _distribution_days,
    apply_breadth_to_regime,
    compute_market_breadth,
    compute_regime,
)


def _index_frame(closes: np.ndarray, vols: np.ndarray | None = None) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="B")
    if vols is None:
        vols = np.full(len(closes), 1000.0)
    return pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": vols},
        index=idx,
    )


def test_confirmed_uptrend():
    # Steady rising index well above its SMAs, no distribution.
    closes = np.linspace(100, 200, 260)
    df = _index_frame(closes)
    r = compute_regime(df, df)
    assert r["state"] == "confirmed_uptrend"
    assert r["score_multiplier"] == 1.0


def test_nan_bar_does_not_fake_correction():
    # A single NaN OHLC bar inside the rolling-200 window must not poison the
    # 200-day SMA into NaN (price > NaN == False would read as "below 200" and
    # fake a correction in a clear uptrend). The regime path must sanitize it.
    closes = np.linspace(100, 200, 260)
    df = _index_frame(closes)
    df.iloc[-3, :] = np.nan  # one fully-NaN bar near the end
    r = compute_regime(df, df)
    assert r["state"] == "confirmed_uptrend"
    assert r["spy"]["above_sma200"] is True


def test_correction_below_200():
    # Rises then collapses below the 200-day average.
    up = np.linspace(100, 200, 220)
    down = np.linspace(200, 120, 40)
    closes = np.concatenate([up, down])
    df = _index_frame(closes)
    r = compute_regime(df, df)
    assert r["state"] == "correction"
    assert r["score_multiplier"] < 1.0


def test_distribution_day_count():
    # Build alternating down-on-higher-volume days.
    closes = np.array([100, 98, 99, 96, 97, 94], dtype=float)
    vols = np.array([100, 200, 100, 300, 100, 400], dtype=float)
    df = _index_frame(closes, vols)
    # 3 down days on higher volume (idx 1,3,5)
    assert _distribution_days(df, lookback=25) == 3


def test_distribution_day_expires_after_strong_rally():
    closes = np.array([100, 99, 106], dtype=float)
    vols = np.array([100, 200, 100], dtype=float)
    df = _index_frame(closes, vols)
    assert _distribution_days(df, lookback=25) == 0


def test_market_breadth_healthy():
    samples = [
        {"above_sma50": i < 60, "above_sma200": i < 55, "advanced": i < 52}
        for i in range(100)
    ]

    breadth = compute_market_breadth(samples)

    assert breadth["state"] == "healthy"
    assert breadth["sample_size"] == 100
    assert breadth["pct_above_sma50"] == 60.0
    assert breadth["pct_above_sma200"] == 55.0
    assert breadth["advancers_pct"] == 52.0
    assert breadth["low_confidence"] is False


def test_market_breadth_weak():
    samples = [
        {"above_sma50": i < 20, "above_sma200": i < 25, "advanced": i < 45}
        for i in range(100)
    ]

    breadth = compute_market_breadth(samples)

    assert breadth["state"] == "weak"
    assert breadth["pct_above_sma50"] == 20.0
    assert breadth["pct_above_sma200"] == 25.0
    assert breadth["advancers_pct"] == 45.0


def test_market_breadth_low_confidence_when_sample_is_small():
    samples = [
        {"above_sma50": True, "above_sma200": True, "advanced": True}
        for _ in range(10)
    ]

    breadth = compute_market_breadth(samples)

    assert breadth["state"] == "unknown"
    assert breadth["sample_size"] == 10
    assert breadth["low_confidence"] is True


def test_one_elevated_index_distribution_does_not_override_intact_uptrend():
    closes = np.concatenate([np.linspace(100, 190, 235), np.linspace(195, 200, 25)])
    vols = np.full(len(closes), 1000.0)
    for i in range(len(closes) - 12, len(closes), 2):
        closes[i] = closes[i - 1] * 0.996
        vols[i] = 2000.0
    spy = _index_frame(closes, vols)
    qqq = _index_frame(np.linspace(100, 205, 260))

    r = compute_regime(spy, qqq, max_distribution_days=5)

    assert r["spy"]["distribution_days"] > 5
    assert r["qqq"]["distribution_days"] <= 5
    assert r["state"] == "confirmed_uptrend"
    assert r["score_multiplier"] == 1.0


def test_weak_breadth_softens_confirmed_uptrend_multiplier():
    closes = np.linspace(100, 200, 260)
    df = _index_frame(closes)
    regime = compute_regime(df, df)
    breadth = compute_market_breadth(
        [
            {"above_sma50": i < 20, "above_sma200": i < 25, "advanced": i < 45}
            for i in range(100)
        ]
    )

    adjusted = apply_breadth_to_regime(regime, breadth)

    assert adjusted["state"] == "confirmed_uptrend"
    assert adjusted["score_multiplier"] == 0.95
    assert adjusted["breadth"]["state"] == "weak"
    assert "Breadth is weak" in adjusted["summary"]


def test_unknown_when_no_data():
    r = compute_regime(None, None)
    assert r["state"] == "unknown"
    assert r["score_multiplier"] == 1.0
