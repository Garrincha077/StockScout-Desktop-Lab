from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import EMAStackLaunchSetupConfig
from stock_scout.setups.ema_stack_launch import EMAStackLaunchDetector


def _weekly_frame(close_vals: list[float], volume_vals: list[int] | None = None) -> pd.DataFrame:
    idx = pd.date_range("2023-01-06", periods=len(close_vals), freq="W-FRI")
    close = np.array(close_vals, dtype=float)
    if volume_vals is None:
        volume_vals = [1_000_000] * len(close)
    return pd.DataFrame(
        {
            "open": close * 0.985,
            "high": close * 1.020,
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


def _features(ticker: str = "AEVA") -> dict:
    return {
        "ticker": ticker,
        "rs_score_3m": 12.0,
        "rs_score_6m": 2.0,
        "rs_line_at_50d_high": True,
        "rs_line_at_52w_high": False,
    }


def _coil_series() -> tuple[list[float], list[int]]:
    x = np.arange(90)
    pre = list(10.0 - 0.035 * x + 0.12 * np.sin(x / 5.0))
    coil = list(6.8 + 0.08 * np.sin(np.arange(14) / 2.0) + np.arange(14) * 0.006)
    close = pre + coil
    volume = [1_000_000] * len(close)
    base_start = len(pre)
    for offset in (3, 8):
        i = base_start + offset
        close[i] = close[i - 1] * 1.055
        volume[i] = 2_000_000
    return close, volume


def test_ema_stack_launch_surfaces_recent_coil_as_watch_before_thrust():
    close, volume = _coil_series()
    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = EMAStackLaunchDetector(EMAStackLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features("AEVA"))

    assert result.triggered
    assert result.sub_state == "coil_watch"
    assert result.actionability == "watch"
    assert result.raw_features["weekly_short_ema_width_pct"] <= 8.0
    assert result.raw_features["weekly_long_ema_width_pct"] <= 18.0
    assert result.raw_features["prior_stack_thrust_attempts"] >= 1


def test_ema_stack_launch_turns_high_volume_week_into_stack_thrust():
    close, volume = _coil_series()
    close[-1] = max(close[-12:]) * 1.22
    volume[-1] = 3_500_000
    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = EMAStackLaunchDetector(EMAStackLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features("FSLY"))

    assert result.triggered
    assert result.sub_state == "stack_thrust"
    assert result.actionability in {"near_actionable", "actionable_now"}
    assert result.raw_features["ema_stack_ignition"] is True
    assert result.raw_features["current_thrust_rel_volume"] >= 1.5
    assert result.raw_features["price_above_stack_top"] is True


def test_ema_stack_launch_keeps_vertical_winner_as_extended_rank_only():
    close, volume = _coil_series()
    close[-1] = max(close[-12:]) * 2.2
    volume[-1] = 4_000_000
    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    cfg = EMAStackLaunchSetupConfig(max_extension_above_stack_pct=30.0)
    detector = EMAStackLaunchDetector(cfg)

    result = detector.detect(daily, weekly, _features("AEVA"))

    assert result.triggered
    assert result.sub_state == "extended_leader"
    assert result.actionability == "watch"
    assert result.raw_features["extension_above_stack_pct"] > 100.0


def test_ema_stack_launch_rejects_wide_falling_context():
    close = list(np.linspace(30.0, 5.0, 105))
    volume = [1_000_000] * len(close)
    close[-1] = close[-2] * 1.15
    volume[-1] = 3_500_000
    weekly = _weekly_frame(close, volume)
    daily = _daily_from_weekly(weekly)
    detector = EMAStackLaunchDetector(EMAStackLaunchSetupConfig())

    result = detector.detect(daily, weekly, _features("BAD"))

    assert not result.triggered
    assert result.actionability == "not_valid"
