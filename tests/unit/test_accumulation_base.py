from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import AccumulationSetupConfig
from stock_scout.pipeline.enrich import compute_indicators, latest_features
from stock_scout.setups.accumulation_base import AccumulationBaseDetector


def _ohlcv(close_vals: list[float], volume_vals: list[int] | None = None) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=len(close_vals))
    close = np.array(close_vals, dtype=float)
    if volume_vals is None:
        volume_vals = [1_000_000] * len(close_vals)
    return pd.DataFrame(
        {
            "open": close * 0.995,
            "high": close * 1.015,
            "low": close * 0.985,
            "close": close,
            "volume": volume_vals,
        },
        index=idx,
    )


def _weekly(df: pd.DataFrame) -> pd.DataFrame:
    return df.resample("W-FRI").agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }
    ).dropna()


def _features(df: pd.DataFrame) -> dict:
    bench = pd.Series(np.linspace(100, 106, len(df)), index=df.index)
    enriched = compute_indicators(df, bench)
    feat = latest_features(enriched)
    feat["ticker"] = "NOK"
    return feat


def test_nok_style_accumulation_base_triggers():
    uptrend = list(np.linspace(3.1, 5.35, 130))
    x = np.arange(105)
    base = list(5.15 + 0.18 * np.sin(x / 5.5) + x * 0.0025)
    close = uptrend + base
    volume = [900_000] * len(close)

    base_start = len(uptrend)
    # Repeated high-volume up-days while price remains in the base.
    for offset in (12, 28, 44, 63):
        i = base_start + offset
        close[i] = close[i - 1] * 1.025
        volume[i] = 2_400_000
    # Quiet final contraction / dry-up.
    for i in range(len(close) - 12, len(close)):
        volume[i] = 480_000

    df = _ohlcv(close, volume)
    detector = AccumulationBaseDetector(AccumulationSetupConfig())
    result = detector.detect(df, _weekly(df), _features(df))

    assert result.triggered
    assert result.sub_state in {"accumulating", "tightening", "transitioning", "breakout_ready"}
    assert result.raw_features["support_volume_events"] >= 2
    assert result.raw_features["institutional_footprint_score"] >= 50
    assert result.raw_features["base_quality_score"] >= 45


def test_accumulation_rejects_single_random_volume_spike():
    close = list(np.linspace(5.0, 5.4, 240))
    volume = [1_000_000] * len(close)
    volume[180] = 5_000_000
    df = _ohlcv(close, volume)
    detector = AccumulationBaseDetector(AccumulationSetupConfig())
    result = detector.detect(df, _weekly(df), _features(df))

    assert not result.triggered
    assert "weak_accumulation_footprint" in result.failed_conditions or "no_valid_long_base" in result.failed_conditions


def test_accumulation_excludes_ma_flatline():
    close = list(np.linspace(6.0, 7.0, 130))
    close += [9.0] + [9.05 + 0.02 * np.sin(i) for i in range(45)]
    volume = [1_500_000] * 130 + [4_000_000] + [450_000] * 45
    df = _ohlcv(close, volume)
    df.loc[df.index[-25]:, "high"] = df.loc[df.index[-25]:, "close"] * 1.002
    df.loc[df.index[-25]:, "low"] = df.loc[df.index[-25]:, "close"] * 0.998
    detector = AccumulationBaseDetector(AccumulationSetupConfig())
    result = detector.detect(df, _weekly(df), _features(df))

    # This fixture gaps 7.0 -> 9.0, i.e. +28.6% in a day, and then sits at
    # 9.05 for 45 bars with a 0.4% daily range against 3.0% before. That is not
    # an ambiguous chart: it is an all-cash takeover, and its ratio of 0.13 is
    # within a hair of ACA's measured 0.143.
    #
    # It used to stop at `m_and_a_medium`, on the reasoning that price alone
    # cannot tell a locked deal from a utility that trades in a 1% band all
    # year. `_has_short_pin` is what answers that, and it answers it with the
    # *ratio* rather than the level: a utility is quiet against its own past
    # too, so its ratio sits near 1.0. See the test directly below, which is
    # the case that reasoning was protecting.
    assert "m_and_a_high" in result.disqualifiers
    assert result.actionability == "excluded"


def test_accumulation_keeps_a_permanently_quiet_stock():
    """The protection the test above used to provide, tested directly.

    SO, O and ED trade under a 2% daily range permanently, which is why an
    absolute range threshold flagged 36 names of which 27 were utilities that
    belonged in the results. Nothing here collapses - the range is the same at
    the end as at the start - so no M&A verdict may attach.
    """
    close = list(np.linspace(50.0, 51.0, 176))
    df = _ohlcv(close)
    df["high"] = df["close"] * 1.009   # a steady 1.8% daily range throughout
    df["low"] = df["close"] * 0.991
    detector = AccumulationBaseDetector(AccumulationSetupConfig())
    result = detector.detect(df, _weekly(df), _features(df))

    assert "m_and_a_high" not in result.disqualifiers
    assert result.actionability != "excluded"
