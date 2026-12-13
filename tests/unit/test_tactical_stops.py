"""The tactical-stop study must remain a fixed, realistic comparison."""
from __future__ import annotations

import pandas as pd
import pytest

from stock_scout.backtest.tactical_stops import (
    build_tactical_stop_report,
    confirmed_swing_low,
    evaluate_close_path,
    ma_support_stop,
    stop_levels,
    trigger_candle_low,
    valid_stop,
)


def _daily() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "low": [10.0, 9.0, 8.0, 9.0, 10.0, 9.0, 7.0, 9.0, 10.0],
        },
        index=pd.date_range("2024-01-01", periods=9, freq="D"),
    )


def test_fixed_stop_definitions_use_only_signal_time_structure():
    daily = _daily()

    assert confirmed_swing_low(daily) == 7.0
    assert trigger_candle_low(daily, "2024-01-09") == 10.0
    assert ma_support_stop(100.0, 96.0, 98.0) == 98.0
    assert stop_levels(
        entry=100.0,
        structural_invalidation=92.0,
        daily_through_signal=daily,
        as_of="2024-01-09",
        sma50=96.0,
        completed_weekly_sma30=98.0,
    ) == {
        "structural_invalidation": 92.0,
        "confirmed_swing_low": 7.0,
        "trigger_candle_low": 10.0,
        "ma_support": 98.0,
    }


def test_close_breach_realises_the_actual_breaching_close_not_minus_one():
    outcome = evaluate_close_path(
        entry=100.0,
        stop=95.0,
        path=[1.04, 0.949, 1.20],
        bars=3,
    )

    assert outcome is not None
    assert outcome.stop_out is True
    assert outcome.exit_bar == 2
    assert outcome.r_multiple == pytest.approx(-1.02)
    assert outcome.mae_r == pytest.approx(-1.02)
    assert outcome.mfe_r == pytest.approx(0.8)
    assert valid_stop(100.0, 89.0)[1] == "stop_risk_above_10pct"


def _point(ticker: str, date: str) -> dict[str, object]:
    return {
        "ticker": ticker,
        "date": date,
        "entry": 100.0,
        "path": [1.10] * 126,
        "forward_dates": ["2025-01-01"] * 126,
        "stops": {
            "structural_invalidation": 90.0,
            "confirmed_swing_low": 90.0,
            "trigger_candle_low": 90.0,
            "ma_support": 95.0,
        },
    }


def test_recommendation_needs_one_clear_oos_candidate_on_date_level_evidence():
    oos = [
        _point(f"T{day:02d}_{position}", f"2025-{day:02d}-01")
        for day in range(1, 25)
        for position in range(9)
    ]
    report = build_tactical_stop_report(
        points_by_block={"is": [], "oos": oos},
        input_summary={"fixture": True},
    )

    delta = report["blocks"]["oos"]["paired_delta_vs_structural"]["ma_support"]["6m"]
    assert delta["completed_paired_trades"] == 216
    assert delta["date_count"] == 24
    assert delta["ci95"][0] > 0
    assert report["recommendation"] == {
        "status": "one_clear_candidate",
        "eligible_alternatives": ["ma_support"],
        "recommended_stop": "ma_support",
        "reason": "One alternative cleared every pre-registered 6m OOS condition; separate implementation review required.",
    }
