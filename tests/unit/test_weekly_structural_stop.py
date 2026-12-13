from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.setups.ma_cluster_volume_breakout import MAClusterVolumeBreakoutDetector
from stock_scout.setups.weekly_structure import (
    completed_weekly_history,
    derive_weekly_structural_stop,
)


def _weekly_frame(periods: int = 40) -> pd.DataFrame:
    idx = pd.date_range("2025-01-03", periods=periods, freq="W-FRI")
    close = np.linspace(82.0, 104.0, periods)
    return pd.DataFrame(
        {
            "open": close - 0.5,
            "high": close + 1.5,
            "low": close - 2.0,
            "close": close,
            "volume": np.full(periods, 5_000_000.0),
        },
        index=idx,
    )


def _weekly_near_20(periods: int = 45) -> pd.DataFrame:
    idx = pd.date_range("2025-01-03", periods=periods, freq="W-FRI")
    close = np.linspace(18.6, 20.45, periods)
    return pd.DataFrame(
        {
            "open": close - 0.08,
            "high": close + 0.35,
            "low": close - 0.35,
            "close": close,
            "volume": np.full(periods, 5_000_000.0),
        },
        index=idx,
    )


def _daily_frame(periods: int = 280, *, breakout: bool = True) -> pd.DataFrame:
    idx = pd.bdate_range("2025-01-02", periods=periods)
    x = np.arange(periods, dtype=float)
    close = 18.8 + 0.006 * x + 0.22 * np.sin(x / 13.0)
    close[-45:] = 20.35 + 0.10 * np.sin(np.arange(45) / 3.5)
    open_ = close * 0.998
    high = np.maximum(open_, close) * 1.018
    low = np.minimum(open_, close) * 0.982
    volume = np.full(periods, 1_000_000.0)
    frame = pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=idx,
    )
    if breakout:
        frame.iloc[-2, frame.columns.get_loc("close")] = 19.85
        frame.iloc[-2, frame.columns.get_loc("open")] = 19.95
        frame.iloc[-2, frame.columns.get_loc("high")] = 20.15
        frame.iloc[-2, frame.columns.get_loc("low")] = 19.75
        frame.iloc[-1, frame.columns.get_loc("open")] = 19.90
        frame.iloc[-1, frame.columns.get_loc("high")] = 21.55
        frame.iloc[-1, frame.columns.get_loc("low")] = 19.90
        frame.iloc[-1, frame.columns.get_loc("close")] = 21.38
        frame.iloc[-1, frame.columns.get_loc("volume")] = 2_500_000.0
    return frame


def _features() -> dict:
    return {
        "ticker": "EXMP",
        "rs_score_weighted": 12.0,
        "rs_score_3m": 11.0,
        "rs_score_6m": 5.0,
        "rs_line_at_50d_high": True,
    }


def test_incomplete_week_is_not_confirmed_structure() -> None:
    weekly = _weekly_frame(12)
    monday = weekly.index[-1] + pd.Timedelta(days=3)
    weekly.loc[monday] = {
        "open": 104.0,
        "high": 105.0,
        "low": 70.0,
        "close": 103.0,
        "volume": 1_000_000.0,
    }

    completed = completed_weekly_history(weekly, as_of=monday)

    assert len(completed) == 12
    assert float(completed["low"].min()) > 70.0


def test_breakout_week_is_excluded_from_prior_structure() -> None:
    weekly = _weekly_frame(20)
    breakout_week = weekly.index[-1]
    weekly.loc[breakout_week, "low"] = 60.0

    stop = derive_weekly_structural_stop(
        weekly,
        reference_price=110.0,
        as_of=breakout_week,
        cutoff_date=breakout_week,
    )

    assert stop is not None
    assert stop.support_level > 60.0
    assert stop.support_week != breakout_week.date().isoformat()


def test_confirmed_weekly_pivot_is_preferred_and_buffered() -> None:
    weekly = _weekly_frame(40)
    lows = weekly.columns.get_loc("low")
    weekly.iloc[-6, lows] = 97.0
    weekly.iloc[-5, lows] = 96.0
    weekly.iloc[-4, lows] = 90.0
    weekly.iloc[-3, lows] = 95.0
    weekly.iloc[-2, lows] = 96.0
    weekly.iloc[-1, lows] = 97.0

    stop = derive_weekly_structural_stop(
        weekly,
        reference_price=110.0,
        as_of=weekly.index[-1],
    )

    assert stop is not None
    assert stop.support_source == "weekly_pivot_low"
    assert stop.support_level == 90.0
    assert stop.stop_level < stop.support_level
    assert stop.stop_distance_pct == pytest.approx(
        (110.0 - stop.stop_level) / 110.0 * 100.0
    )
    assert stop.weekly_ema10 is not None
    assert stop.weekly_sma30 is not None


def test_ma_cluster_uses_weekly_stop_and_keeps_daily_level_for_audit() -> None:
    daily = _daily_frame(breakout=True)
    weekly = _weekly_near_20()
    weekly.iloc[-5, weekly.columns.get_loc("low")] = 20.20
    weekly.iloc[-4, weekly.columns.get_loc("low")] = 20.05
    weekly.iloc[-3, weekly.columns.get_loc("low")] = 19.70
    weekly.iloc[-2, weekly.columns.get_loc("low")] = 20.15
    weekly.iloc[-1, weekly.columns.get_loc("low")] = 20.25
    weekly.index = pd.date_range(
        end=daily.index[-1] - pd.Timedelta(days=7), periods=45, freq="W-FRI"
    )

    result = MAClusterVolumeBreakoutDetector().detect(
        daily,
        df_weekly=weekly,
        features=_features(),
    )

    raw = result.raw_features
    assert raw["weekly_structural_support_source"] in {
        "weekly_pivot_low",
        "weekly_base_floor",
    }
    assert raw["weekly_structural_stop_level"] == pytest.approx(
        result.invalidation_level, abs=0.005
    )
    assert raw["daily_tactical_stop_level"] != raw["weekly_structural_stop_level"]
    assert raw["weekly_structural_support_level"] > raw["weekly_structural_stop_level"]
    expected = (result.trigger_level - result.invalidation_level) / result.trigger_level * 100.0
    assert raw["structural_stop_distance_pct"] == pytest.approx(expected, abs=0.05)


def test_pre_breakout_also_uses_weekly_structure() -> None:
    daily = _daily_frame(breakout=False)
    daily.iloc[-1, daily.columns.get_loc("close")] = 20.40
    daily.iloc[-1, daily.columns.get_loc("open")] = 20.34
    daily.iloc[-1, daily.columns.get_loc("high")] = 20.52
    daily.iloc[-1, daily.columns.get_loc("low")] = 20.22
    weekly = _weekly_near_20()
    weekly.iloc[-4, weekly.columns.get_loc("low")] = 19.30
    weekly.iloc[-3, weekly.columns.get_loc("low")] = 18.90
    weekly.iloc[-2, weekly.columns.get_loc("low")] = 19.40
    weekly.iloc[-1, weekly.columns.get_loc("low")] = 19.60
    weekly.index = pd.date_range(
        end=daily.index[-1] - pd.Timedelta(days=7), periods=45, freq="W-FRI"
    )

    result = MAClusterVolumeBreakoutDetector().detect(
        daily,
        df_weekly=weekly,
        features=_features(),
    )

    assert result.sub_state == "pre_breakout"
    assert result.raw_features["weekly_structural_stop_level"] == pytest.approx(
        result.invalidation_level, abs=0.005
    )
    assert result.raw_features["weekly_structural_support_week"] is not None
