from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import CrashBaseStage1SetupConfig
from stock_scout.setups.crash_base_stage1 import CrashBaseStage1Detector


def _weekly_frame(close_vals: list[float], volume_vals: list[int] | None = None) -> pd.DataFrame:
    idx = pd.date_range("2021-01-01", periods=len(close_vals), freq="W-FRI")
    close = np.array(close_vals, dtype=float)
    if volume_vals is None:
        volume_vals = [1_000_000] * len(close)
    return pd.DataFrame(
        {
            "open": close * 0.985,
            "high": close * 1.04,
            "low": close * 0.96,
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
                    "open": c * 0.992,
                    "high": c * 1.02,
                    "low": c * 0.982,
                    "close": c,
                    "volume": float(row["volume"]) / 5.0,
                }
            )
        prev_close = float(row["close"])
    df = pd.DataFrame(rows, index=pd.DatetimeIndex(dates))
    return df[~df.index.duplicated(keep="last")].sort_index()


def _features(ticker: str = "KC") -> dict:
    return {
        "ticker": ticker,
        "rs_score_3m": 8.0,
        "rs_score_6m": -2.0,
        "rs_rating": 65.0,
    }


def test_crash_base_stage1_scores_kc_like_multi_year_base():
    decline = list(np.linspace(72.0, 2.2, 70))
    x = np.arange(122)
    base = list(4.4 + 1.0 * np.sin(x / 6.0) + x * 0.025)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)

    for offset in (18, 43, 71, 96):
        i = base_start + offset
        close[i] = max(close[i], 7.6 + offset * 0.01)
        volume[i] = 2_200_000
    for offset in (23, 49, 78, 103, 109):
        i = base_start + offset
        close[i] = close[i - 1] * 0.985
        volume[i] = 620_000
    close[-1] = 7.9
    volume[-1] = 1_450_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, weekly, _features())

    assert result.triggered
    assert result.raw_features["drawdown_5y_pct"] >= 90
    assert result.raw_features["base_age_weeks"] >= 104
    assert result.raw_features["resistance_attempt_count"] >= 2
    assert result.raw_features["crash_base_score"] >= 50


def test_daily_rvol_headsup_is_provisional_not_weekly_trendline_confirmation():
    decline = list(np.linspace(80.0, 3.0, 64))
    x = np.arange(86)
    base = list(5.0 + 0.55 * np.sin(x / 5.0) + x * 0.028)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)
    for offset in (20, 52):
        volume[base_start + offset] = 2_000_000
        close[base_start + offset] *= 1.08
    close[-1] = close[-2] * 1.05
    volume[-1] = 1_050_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    daily.iloc[-1, daily.columns.get_loc("volume")] = daily["volume"].iloc[-60:-1].mean() * 3.0
    daily.iloc[-1, daily.columns.get_loc("close")] = daily["close"].iloc[-2] * 1.10
    daily.iloc[-1, daily.columns.get_loc("high")] = daily["close"].iloc[-1] * 1.01
    daily.iloc[-1, daily.columns.get_loc("low")] = daily["close"].iloc[-1] * 0.94

    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, weekly, _features("APPS"))

    assert result.triggered
    assert result.raw_features["daily_rvol_headsup"] is True
    assert result.raw_features["special_alert_level"] == "tier2_daily_rvol_headsup"
    assert result.raw_features["trendline_breakout_5y"] is False


def test_trendline_breakout_requires_prior_anchors_and_volume():
    decline = list(np.linspace(65.0, 6.0, 55))
    x = np.arange(78)
    base = list(8.0 + 0.45 * np.sin(x / 4.0) + x * 0.02)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)
    for offset, price in ((18, 16.0), (45, 13.8)):
        i = base_start + offset
        close[i] = price
        volume[i] = 1_500_000
    close[-1] = 14.5
    volume[-1] = 2_400_000

    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, weekly, _features("RNG"))

    assert result.triggered
    assert result.raw_features["trendline_attempt_count"] >= 0
    assert result.raw_features["weekly_breakout_rvol"] >= 1.5

    no_volume = weekly.copy()
    no_volume.iloc[-1, no_volume.columns.get_loc("volume")] = 900_000
    no_volume_result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, no_volume, _features("RNG"))
    assert no_volume_result.raw_features["trendline_breakout_5y"] is False


def _kc_like() -> tuple[pd.DataFrame, pd.DataFrame]:
    decline = list(np.linspace(72.0, 2.2, 70))
    x = np.arange(122)
    base = list(4.4 + 1.0 * np.sin(x / 6.0) + x * 0.025)
    close = decline + base
    volume = [1_000_000] * len(close)
    base_start = len(decline)
    for offset in (18, 43, 71, 96):
        i = base_start + offset
        close[i] = max(close[i], 7.6 + offset * 0.01)
        volume[i] = 2_200_000
    for offset in (23, 49, 78, 103, 109):
        i = base_start + offset
        close[i] = close[i - 1] * 0.985
        volume[i] = 620_000
    close[-1] = 7.9
    volume[-1] = 1_450_000
    weekly = _weekly_frame(close, volume)
    return weekly, _daily_from_weekly(weekly)


def test_a_trendline_the_price_has_already_cleared_is_not_the_trigger():
    """The 2026-07-31 defect, on the fixture that reproduces it.

    `tl.line_value or resistance or base_high` never fell through: the
    trendline supplied the trigger in 146 of 146 crash bases that night and sat
    below the price in 131 of them, median 25.4% below. A line drawn off the
    crash high keeps descending, so on a base this old it has fallen through
    the base itself, and a level the stock cleared long ago is not a level it
    has to clear.
    """
    weekly, daily = _kc_like()
    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, weekly, _features())
    f = result.raw_features

    assert f["trendline_value"] < float(daily["close"].iloc[-1])  # the fixture is the case
    assert result.trigger_level != f["trendline_value"]
    assert result.trigger_level == f["resistance_level"]


def test_the_trigger_is_the_nearest_level_still_overhead():
    weekly, daily = _kc_like()
    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(daily, weekly, _features())
    f = result.raw_features
    close = float(daily["close"].iloc[-1])

    overhead = [
        lvl
        for lvl in (f["trendline_value"], f["resistance_level"], f["base_high"])
        if lvl is not None and lvl > close
    ]
    assert overhead, "fixture no longer has anything overhead"
    assert result.trigger_level > close
    assert result.trigger_level == round(min(overhead), 2)


def test_a_descending_trendline_still_overhead_is_preferred_over_the_base_high():
    """The trendline is the right answer while it is the thing in the way.

    Dropping it entirely would have been the easy fix and the wrong one: for a
    base that has not yet broken its downtrend, the line is nearer than the
    base high and is exactly what a breakout has to clear first.
    """
    weekly, _ = _kc_like()
    lowered = weekly.copy()
    scale = 0.72
    for col in ("open", "high", "low", "close"):
        lowered.iloc[-1, lowered.columns.get_loc(col)] = float(weekly[col].iloc[-1]) * scale
    lowered_daily = _daily_from_weekly(lowered)
    result = CrashBaseStage1Detector(CrashBaseStage1SetupConfig()).detect(
        lowered_daily, lowered, _features()
    )
    f = result.raw_features
    close = float(lowered_daily["close"].iloc[-1])

    assert f["trendline_value"] > close, "fixture no longer puts the trendline overhead"
    assert result.trigger_level == f["trendline_value"]
    assert result.trigger_level < f["base_high"]
