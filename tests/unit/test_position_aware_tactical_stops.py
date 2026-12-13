"""The capacity simulation must respect its preregistered sizing contract."""
from __future__ import annotations

from datetime import date as calendar_date
from datetime import timedelta

import pytest

from stock_scout.backtest.position_aware_tactical_stops import (
    INITIAL_NAV,
    PositionAwareConfig,
    build_position_aware_report,
)


def _point(
    ticker: str,
    date: str,
    *,
    path: list[float] | None = None,
    adv: float = 1_000_000_000.0,
    stop: float = 99.9,
) -> dict[str, object]:
    values = path or [1.10] * 126
    signal_date = calendar_date.fromisoformat(date)
    return {
        "ticker": ticker,
        "date": date,
        "entry": 100.0,
        "path": values,
        "forward_dates": [
            (signal_date + timedelta(days=index + 1)).isoformat()
            for index in range(len(values))
        ],
        "avg_dollar_volume_50d": adv,
        "stops": {
            "structural_invalidation": stop,
            "confirmed_swing_low": stop,
            "trigger_candle_low": stop,
            "ma_support": stop,
        },
    }


def _portfolio(report, *, block: str = "oos", horizon: str = "6m", variant: str = "structural_invalidation"):
    return report["blocks"][block]["horizons"][horizon]["portfolios"][variant]


def test_tiny_stop_is_bounded_by_position_cap_not_unlimited_risk_size():
    report = build_position_aware_report(
        points_by_block={"is": [], "oos": [_point("TINY", "2025-01-01", adv=1_000_000_000.0)]},
        input_summary={"fixture": True},
    )
    row = _portfolio(report)["examples"]["largest_gain"]

    assert row["allocated_dollars"] == pytest.approx(INITIAL_NAV * 0.10)
    assert row["binding_constraint"] == "position_cap"
    assert _portfolio(report)["individual_cap_limited_rate"] == 1.0


def test_liquidity_cap_and_close_breach_apply_conservative_costs():
    report = build_position_aware_report(
        points_by_block={
            "is": [],
            "oos": [_point("LIQ", "2025-01-01", path=[0.98] + [1.0] * 125, adv=2_000_000.0, stop=99.0)],
        },
        input_summary={"fixture": True},
    )
    row = _portfolio(report)["examples"]["largest_loss"]

    assert row["allocated_dollars"] == pytest.approx(200_000.0)
    assert row["binding_constraint"] == "liquidity_cap"
    assert row["stop_out"] is True
    assert row["exit_fill"] == pytest.approx(97.804)
    assert row["net_pnl"] < -4_500.0


def test_missing_average_dollar_volume_is_excluded_instead_of_assumed():
    point = _point("NOADV", "2025-01-01")
    point.pop("avg_dollar_volume_50d")
    report = build_position_aware_report(
        points_by_block={"is": [], "oos": [point]},
        input_summary={"fixture": True},
    )
    horizon = report["blocks"]["oos"]["horizons"]["6m"]

    assert horizon["common_cohort_records"] == 0
    assert horizon["cohort_exclusions"] == {"missing_avg_dollar_volume_50d": 1}


def test_same_day_requests_are_pro_rated_to_available_cash_without_leverage():
    points = [
        _point("A", "2025-01-01"),
        _point("B", "2025-01-01"),
        _point("C", "2025-01-01"),
        _point("D", "2025-01-01"),
        _point("E", "2025-01-01"),
        _point("F", "2025-01-01"),
        _point("G", "2025-01-01"),
        _point("H", "2025-01-01"),
        _point("I", "2025-01-01"),
        _point("J", "2025-01-01"),
        _point("K", "2025-01-01"),
    ]
    report = build_position_aware_report(
        points_by_block={"is": [], "oos": points},
        input_summary={"fixture": True},
    )
    portfolio = _portfolio(report)

    assert portfolio["completed_trades"] == 11
    assert portfolio["same_date_gross_scaled_rate"] == 1.0
    assert portfolio["ending_nav"] > 0.0


def test_oos_decision_requires_positive_bootstrap_and_drawdown_guardrail():
    points = []
    for day in range(1, 25):
        for position in range(9):
            point = _point(
                f"T{day:02d}_{position}",
                f"2025-02-{day:02d}",
                path=[0.95] + [1.10] * 125,
                stop=99.9,
            )
            point["stops"] = {
                "structural_invalidation": 99.9,
                "confirmed_swing_low": 99.9,
                "trigger_candle_low": 99.9,
                "ma_support": 90.0,
            }
            points.append(point)
    report = build_position_aware_report(
        points_by_block={"is": [], "oos": points},
        input_summary={"fixture": True},
        config=PositionAwareConfig(max_position_pct=0.0045),
    )

    delta = report["blocks"]["oos"]["horizons"]["6m"]["paired_delta_vs_structural"]["ma_support"]
    assert delta["date_count"] == 24
    assert delta["ci95_pct"][0] > 0.0
    assert report["recommendation"]["status"] == "one_research_candidate"
    assert report["recommendation"]["recommended_stop"] == "structural_invalidation"
