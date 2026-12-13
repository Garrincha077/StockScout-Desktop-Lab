"""Structural-stop attribution must remain capacity-aware and OOS-reject-only."""
from __future__ import annotations

from datetime import date as calendar_date
from datetime import timedelta

from stock_scout.backtest.position_aware_tactical_stops import (
    PositionAwareConfig,
    prepare_position_aware_trades,
    simulate_position_aware_trades,
)
from stock_scout.backtest.structural_stop_attribution import (
    build_structural_stop_attribution_report,
)


def _point(
    ticker: str,
    signal_date: str,
    *,
    regime: str = "confirmed_uptrend",
    path_value: float = 1.10,
) -> dict[str, object]:
    date_value = calendar_date.fromisoformat(signal_date)
    return {
        "ticker": ticker,
        "date": signal_date,
        "entry": 100.0,
        "path": [path_value] * 126,
        "forward_dates": [
            (date_value + timedelta(days=index + 1)).isoformat()
            for index in range(126)
        ],
        "avg_dollar_volume_50d": 100_000_000.0,
        "attribution": {
            "primary_setup": "glb",
            "market_regime": regime,
            "trigger_extension_atr": 0.05,
            "nearest_ma_support": 95.0,
            "ma_support_extension_atr": 0.50,
            "structural_entry_risk_pct": 10.0,
            "avg_dollar_volume_50d": 100_000_000.0,
        },
        "stops": {
            "structural_invalidation": 90.0,
            # The attribution cohort is structural-only and must not silently
            # depend on validity of unrelated tactical alternatives.
            "confirmed_swing_low": 110.0,
            "trigger_candle_low": 110.0,
            "ma_support": 110.0,
        },
    }


def _block(*, dates: int, bad_path: float, good_path: float) -> list[dict[str, object]]:
    points = []
    for day in range(1, dates + 1):
        signal_date = f"2025-01-{day:02d}"
        for position in range(5):
            points.append(_point(f"BAD{day:02d}_{position}", signal_date, regime="correction", path_value=bad_path))
            points.append(_point(f"GOOD{day:02d}_{position}", signal_date, regime="confirmed_uptrend", path_value=good_path))
    return points


def test_structural_attribution_cohort_does_not_require_other_stop_variants():
    trades, exclusions = prepare_position_aware_trades(
        [_point("ONE", "2025-01-01")],
        horizon="6m",
    )
    summary = simulate_position_aware_trades(trades, include_trade_rows=True)

    assert exclusions == {}
    assert len(trades) == 1
    assert summary["trade_rows"][0]["attribution"]["market_regime"] == "confirmed_uptrend"


def test_is_filter_hypothesis_is_selected_without_using_oos_then_rejected_by_oos():
    # IS correction trades lose and are a large enough pre-entry bucket to
    # nominate removal.  OOS reverses that relation, so it may reject but not
    # choose an alternative candidate.
    report = build_structural_stop_attribution_report(
        points_by_block={
            "is": _block(dates=24, bad_path=0.95, good_path=1.10),
            "oos": _block(dates=12, bad_path=1.20, good_path=1.05),
        },
        input_summary={"fixture": True},
        config=PositionAwareConfig(max_position_pct=0.002),
    )

    is_regime = report["blocks"]["is"]["horizons"]["6m"]["segments"]["market_regime"]
    assert is_regime["correction"]["full_book_membership_completed_trades"] == 120
    assert is_regime["confirmed_uptrend"]["standalone_book"]["completed_trades"] == 120
    hypothesis = report["hypothesis"]
    assert hypothesis["selected"]["dimension"] == "market_regime"
    assert hypothesis["selected"]["removed_bucket"] == "correction"
    assert hypothesis["status"] == "rejected_in_oos"
    assert "oos_net_ev_delta_negative" in hypothesis["oos_rejection_reasons"]


def test_missing_ma_support_is_reported_as_a_segment_not_filled_from_price():
    point = _point("NO_MA", "2025-01-01")
    point["attribution"]["ma_support_extension_atr"] = None
    report = build_structural_stop_attribution_report(
        points_by_block={"is": [], "oos": [point]},
        input_summary={"fixture": True},
    )

    segments = report["blocks"]["oos"]["horizons"]["6m"]["segments"]["ma_support_extension_atr"]
    assert segments["missing"]["full_book_membership_completed_trades"] == 1
    assert segments["missing"]["standalone_book"]["completed_trades"] == 1
