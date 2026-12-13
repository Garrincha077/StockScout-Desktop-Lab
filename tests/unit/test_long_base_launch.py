from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import LongBaseLaunchSetupConfig
from stock_scout.setups.long_base_launch import LongBaseLaunchDetector


def _weekly_frame(close_vals: list[float], volume_vals: list[int] | None = None) -> pd.DataFrame:
    idx = pd.date_range("2023-01-06", periods=len(close_vals), freq="W-FRI")
    close = np.array(close_vals, dtype=float)
    if volume_vals is None:
        volume_vals = [1_000_000] * len(close)
    return pd.DataFrame(
        {
            "open": close * 0.985,
            "high": close * 1.015,
            "low": close * 0.965,
            "close": close,
            "volume": volume_vals,
        },
        index=idx,
    )


def _daily_from_weekly(weekly: pd.DataFrame) -> pd.DataFrame:
    rows = []
    dates = []
    prev_close = float(weekly["close"].iloc[0])
    for week_end, row in weekly.iterrows():
        days = pd.bdate_range(pd.Timestamp(week_end) - pd.offsets.BDay(4), periods=5)
        closes = np.linspace(prev_close, float(row["close"]), len(days))
        for d, c in zip(days, closes):
            dates.append(d)
            rows.append(
                {
                    "open": c * 0.995,
                    "high": c * 1.015,
                    "low": c * 0.985,
                    "close": c,
                    "volume": float(row["volume"]) / 5.0,
                }
            )
        prev_close = float(row["close"])
    df = pd.DataFrame(rows, index=pd.DatetimeIndex(dates))
    return df[~df.index.duplicated(keep="last")].sort_index()


def _features(ticker: str = "VFF") -> dict:
    return {
        "ticker": ticker,
        "rs_score_3m": 12.0,
        "rs_score_6m": 3.0,
        "rs_line_at_50d_high": True,
        "atr20": 0.25,
    }


def test_long_base_launch_triggers_on_demand_spikes_quiet_pullbacks_and_launch():
    decline = list(np.linspace(12.0, 5.2, 38))
    x = np.arange(58)
    base = list(5.45 + 0.28 * np.sin(x / 4.0) + x * 0.006)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)

    for offset in (8, 20, 34):
        i = base_start + offset
        close[i] = close[i - 1] * 1.07
        volume[i] = 2_500_000
    for offset in (13, 25, 42, 48, 51):
        i = base_start + offset
        close[i] = close[i - 1] * 0.985
        volume[i] = 650_000
    for i in range(len(close) - 7, len(close) - 1):
        volume[i] = 520_000
    close[-1] = max(close[-12:]) * 1.06
    volume[-1] = 2_300_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = LongBaseLaunchDetector(LongBaseLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features())

    assert result.triggered
    assert result.sub_state in {"compression", "drying_up", "launching", "accumulating"}
    assert result.raw_features["demand_spike_count"] >= 2
    assert result.raw_features["low_volume_pullback_count"] >= 2
    assert result.raw_features["demand_supply_ratio"] >= 1.05
    assert result.raw_features["support_hold_after_demand"] is True


def test_long_base_launch_rejects_one_off_news_spike():
    close = list(np.linspace(8.0, 5.5, 35))
    x = np.arange(42)
    close += list(5.4 + 0.12 * np.sin(x / 4.0))
    volume = [1_000_000] * len(close)
    close[-12] = close[-13] * 1.12
    volume[-12] = 4_500_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = LongBaseLaunchDetector(LongBaseLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features())

    assert not result.triggered
    assert "one_off_volume_spike" in result.failed_conditions or "insufficient_demand_spikes" in result.failed_conditions


def test_long_base_launch_flags_extended_vertical_move():
    decline = list(np.linspace(10.0, 4.8, 35))
    x = np.arange(48)
    base = list(5.0 + 0.18 * np.sin(x / 4.0) + x * 0.004)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)
    for offset in (7, 18, 30):
        i = base_start + offset
        close[i] = close[i - 1] * 1.06
        volume[i] = 2_400_000
    for offset in (11, 24, 37):
        i = base_start + offset
        close[i] = close[i - 1] * 0.985
        volume[i] = 620_000
    close[-1] = max(close[-25:]) * 1.55
    volume[-1] = 3_500_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = LongBaseLaunchDetector(LongBaseLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features("CVNA"))

    assert not result.triggered
    assert result.sub_state == "extended"
    assert result.actionability == "extended_too_late"
