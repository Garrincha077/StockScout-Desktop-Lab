from __future__ import annotations

from stock_scout.backtest.calibration import (
    aggregate_any_triggered_setup,
    aggregate_by_key,
    baseline_stats,
    build_calibration_report,
    evaluate_accumulation_grid,
    evaluate_focus_grid,
    evaluate_guppy_grid,
    focus_topk_portfolios,
    markdown_report,
)


def _baseline():
    return {
        "2024-01-31": {"1m": [0.01, 0.02], "3m": [0.02, 0.03], "6m": [0.04, 0.05]},
        "2024-02-29": {"1m": [0.00, 0.01], "3m": [0.01, 0.02], "6m": [0.03, 0.04]},
    }


def _record(
    ticker: str,
    date: str,
    setup: str,
    ret_3m: float,
    ret_6m: float,
    focus: float = 80.0,
    triggered: list[str] | None = None,
) -> dict:
    triggered_setups = triggered or [setup]
    return {
        "ticker": ticker,
        "date": date,
        "primary_setup": setup,
        "triggered_setups": triggered_setups,
        "setup_combo": "+".join(triggered_setups),
        "score": focus - 5,
        "focus_score": focus,
        "setup_quality": 70.0,
        "actionability": "near_actionable",
        "rs_rating": 80.0,
        "rs_score_3m": 5.0,
        "fwd": {"1m": 0.03, "3m": ret_3m, "6m": ret_6m},
        "sfwd": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
        "accumulation_score": 70.0,
        "accumulation_phase": "transitioning",
        "institutional_footprint_score": 65.0,
        "support_volume_events": 3,
        "dryup_after_accumulation": True,
        "long_base_score": 74.0,
        "long_base_phase": "compression",
        "demand_spike_count": 3,
        "low_volume_pullback_count": 4,
        "demand_supply_ratio": 1.8,
        "demand_supply_ratio_bucket": "1p5_2",
        "dryup_near_pivot": True,
        "weekly_base_length_bars": 44,
        "monthly_base_length_bars": 0,
        "monthly_secular_base": False,
        "support_hold_after_demand": True,
        "guppy_compression_state": "compression_short_rising",
        "rwb_squeeze_score": 78.0,
        "rwb_squeeze_phase": "thrusting",
        "weekly_rwb_state": "compression",
        "weekly_rwb_band_width_pct": 5.5,
        "weekly_short_group_width_pct": 2.0,
        "weekly_long_group_width_pct": 4.0,
        "weekly_rwb_spread_pct": 1.2,
        "weekly_30w_slope_pct": 0.2,
        "price_above_rwb_band": True,
        "rwb_thrust_rel_volume": 1.8,
        "rwb_thrust_close_location": 0.76,
        "prior_rwb_thrust_attempts": 2,
        "weekly_trendline_breakout": False,
        "rwb_extension_above_band_pct": 8.0,
        "launch_30w_slope_pct": 0.8,
        "launch_30w_slope_state": "upward",
        "rwb_squeeze_sub_state": "thrusting",
        "rwb_squeeze_raw_features": {
            "rwb_squeeze_phase": "thrusting",
            "weekly_rwb_band_width_pct": 5.5,
            "rwb_thrust_rel_volume": 1.8,
            "prior_rwb_thrust_attempts": 2,
        },
        "ema_stack_launch_score": 82.0,
        "ema_stack_phase": "stack_thrust",
        "recent_coil_bars_ago": 3,
        "weekly_stack_width_pct": 8.5,
        "current_thrust_rel_volume": 1.9,
        "ema_stack_sub_state": "stack_thrust",
        "ema_stack_raw_features": {
            "ema_stack_phase": "stack_thrust",
            "recent_coil_bars_ago": 3,
            "weekly_stack_width_pct": 8.5,
            "current_thrust_rel_volume": 1.9,
        },
        "guppy_sub_state": "rwb_cross_fresh",
        "guppy_raw_features": {
            "bars_since_guppy_rwb_cross": 3,
            "guppy_spread_pct": 1.2,
            "guppy_rlc": 6,
        },
        "regime_state": "confirmed_uptrend",
    }


def test_calibration_aggregates_primary_and_any_triggered_setup():
    records = [
        _record("AAA", "2024-01-31", "guppy", 0.10, 0.14, triggered=["guppy", "accumulation_base"]),
        _record("BBB", "2024-02-29", "accumulation_base", 0.08, 0.12),
    ]
    baseline = baseline_stats(_baseline())

    by_primary = aggregate_by_key(records, lambda r: r["primary_setup"], _baseline(), baseline, min_sample=2)
    by_any = aggregate_any_triggered_setup(records, _baseline(), baseline, min_sample=2)

    assert by_primary["guppy"]["3m"]["mean_pct"] == 10.0
    assert by_any["accumulation_base"]["3m"]["n"] == 2
    assert by_any["accumulation_base"]["release_grade"] is True


def test_focus_topk_uses_equal_weight_portfolios_by_rebalance_date():
    records = [
        _record("AAA", "2024-01-31", "guppy", 0.12, 0.16, focus=99),
        _record("BBB", "2024-01-31", "minervini", -0.10, -0.05, focus=10),
        _record("CCC", "2024-02-29", "guppy", 0.09, 0.13, focus=98),
        _record("DDD", "2024-02-29", "weinstein", -0.08, -0.04, focus=9),
    ]
    spy = {
        "2024-01-31": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
        "2024-02-29": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
    }

    topk = focus_topk_portfolios(records, _baseline(), spy, top_ks=(1,), min_sample=2)

    assert topk["top_1"]["positions_n"] == 2
    assert topk["top_1"]["3m"]["mean_pct"] == 10.5
    assert topk["top_1"]["release_grade"] is True


def test_threshold_grids_return_release_candidate_when_3m_and_6m_beat_baseline():
    records = [
        _record("AAA", "2024-01-31", "accumulation_base", 0.10, 0.16, triggered=["accumulation_base", "guppy"]),
        _record("BBB", "2024-02-29", "accumulation_base", 0.09, 0.15, triggered=["accumulation_base", "guppy"]),
    ]

    acc = evaluate_accumulation_grid(records, _baseline(), baseline_stats(_baseline()), min_sample=2)
    guppy = evaluate_guppy_grid(records, _baseline(), baseline_stats(_baseline()), min_sample=2)

    assert acc["status"] == "candidate"
    assert guppy["status"] == "candidate"
    assert acc["best"]["params"]["accumulation_score_min"] <= 70


def test_low_sample_guard_blocks_auto_tuning_recommendation():
    records = [_record("AAA", "2024-01-31", "accumulation_base", 0.30, 0.40)]

    acc = evaluate_accumulation_grid(records, _baseline(), baseline_stats(_baseline()), min_sample=2)

    assert acc["status"] == "insufficient_edge"
    assert acc["best"]["stats"]["low_sample"] is True


def test_build_calibration_report_includes_focus_and_tuning_summary():
    records = [
        _record("AAA", "2024-01-31", "guppy", 0.10, 0.16, focus=95, triggered=["guppy"]),
        _record("BBB", "2024-02-29", "accumulation_base", 0.09, 0.15, focus=94, triggered=["accumulation_base"]),
    ]
    spy = {
        "2024-01-31": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
        "2024-02-29": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
    }

    report = build_calibration_report(
        records,
        _baseline(),
        spy,
        metadata={"provider": "unit", "cadence": "monthly", "rebalance_dates": ["2024-01-31", "2024-02-29"]},
        min_sample=2,
    )

    assert report["mode"] == "calibration"
    assert "focus_topk_current" in report
    assert "tuning_summary" in report
    assert "by_long_base_phase" in report
    assert "compression" in report["by_long_base_phase"]
    assert "by_long_base_context" in report
    assert "by_rwb_squeeze_phase" in report
    assert "thrusting" in report["by_rwb_squeeze_phase"]
    assert "by_ema_stack_phase" in report
    assert "stack_thrust" in report["by_ema_stack_phase"]
    assert "by_launch_30w_slope_state" in report
    assert "upward" in report["by_launch_30w_slope_state"]
    assert report["by_primary_setup"]["guppy"]["low_sample"] is True


def test_launch_focus_markdown_highlights_edge_phase_buckets():
    records = [
        _record("AAA", "2024-01-31", "ema_stack_launch", 0.10, 0.16, triggered=["ema_stack_launch"]),
        _record("BBB", "2024-02-29", "rwb_squeeze_thrust", 0.09, 0.15, triggered=["rwb_squeeze_thrust"]),
    ]
    spy = {
        "2024-01-31": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
        "2024-02-29": {"1m": 0.01, "3m": 0.02, "6m": 0.04},
    }
    report = build_calibration_report(
        records,
        _baseline(),
        spy,
        metadata={
            "provider": "unit",
            "cadence": "weekly",
            "setup_focus": "launch",
            "rebalance_dates": ["2024-01-31", "2024-02-29"],
        },
        min_sample=2,
    )

    md = markdown_report(report)

    assert "## Launch Focus" in md
    assert "Stack Thrust" in md
    assert "RWB Thrust" in md
