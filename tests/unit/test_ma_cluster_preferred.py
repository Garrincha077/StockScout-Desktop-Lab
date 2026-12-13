from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.research.ma_cluster_preferred import (
    build_ma_cluster_research_profile,
    choose_ma_cluster_research_profile,
)


def _frame(rows: int = 253) -> pd.DataFrame:
    index = pd.bdate_range("2025-01-02", periods=rows)
    close = np.linspace(80.0, 100.0, rows)
    return pd.DataFrame(
        {
            "open": close - 0.2,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.full(rows, 1_000_000.0),
        },
        index=index,
    )


def _assessment() -> dict:
    return {
        "available": True,
        "ma_width_pct": 5.0,
        "bundle_top": 99.0,
        "research_stop_level": 94.0,
        "relative_volume": 1.4,
        "extension_above_bundle_pct": 1.0,
        "above_bundle": True,
    }


def test_profile_uses_only_information_available_at_signal_close() -> None:
    frame = _frame()
    # A signal-bar high/volume must not enter the prior-252 high, ATR20 or
    # prior-50 volume denominators.
    frame.iloc[-1, frame.columns.get_loc("high")] = 130.0
    frame.iloc[-1, frame.columns.get_loc("volume")] = 1_400_000.0
    profile = build_ma_cluster_research_profile(
        frame, timeframe="daily", assessment=_assessment()
    )

    assert profile["coverage"] == 6
    assert profile["metrics"]["signal_volume_ratio_50"] == 1.4
    assert profile["metrics"]["distance_to_prior_52w_high_pct"] < 0
    assert profile["metrics"]["trigger_reference_level"] == 130.13


def test_score_requires_all_six_components_and_marks_far_below_high() -> None:
    short = _frame(80)
    unavailable = build_ma_cluster_research_profile(
        short, timeframe="daily", assessment=_assessment()
    )
    assert unavailable["coverage"] == 5
    assert unavailable["points"] is None
    assert unavailable["score"] is None
    assert "insufficient_research_data" in unavailable["warnings"]

    frame = _frame()
    frame.iloc[-1, frame.columns.get_loc("close")] = 70.0
    frame.iloc[-1, frame.columns.get_loc("high")] = 70.5
    frame.iloc[-1, frame.columns.get_loc("low")] = 69.5
    assessment = _assessment() | {"bundle_top": 69.0, "research_stop_level": 64.0}
    profile = build_ma_cluster_research_profile(
        frame, timeframe="daily", assessment=assessment
    )
    assert profile["coverage"] == 6
    assert "far_below_prior_52w_high" in profile["warnings"]


def test_archetype_is_explanatory_and_does_not_change_points() -> None:
    frame = _frame()
    base = build_ma_cluster_research_profile(
        frame, timeframe="daily", assessment=_assessment()
    )
    recovery = build_ma_cluster_research_profile(
        frame,
        timeframe="daily",
        assessment=_assessment(),
        context={"drawdown_5y_pct": 70.0, "base_age_weeks": 60},
    )
    assert recovery["archetype"] == "recovery_reclaim"
    assert recovery["points"] == base["points"]


def test_choose_profile_prefers_complete_higher_score_then_daily() -> None:
    weekly = {"timeframe": "weekly", "score": 66.7}
    daily = {"timeframe": "daily", "score": 66.7}
    missing = {"timeframe": "daily", "score": None}
    assert choose_ma_cluster_research_profile([weekly, missing, daily]) is daily
