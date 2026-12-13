from __future__ import annotations

import json

from stock_scout.backtest.report_aggregate import (
    aggregate_calibration_reports,
    calibration_aggregate_markdown,
)


def _metric(n: int, ex_mean: float, ex_median: float = 1.0, win: float = 60.0) -> dict:
    return {
        "n": n,
        "mean_pct": 8.0,
        "median_pct": 4.0,
        "win_rate_pct": win,
        "excess_vs_baseline": {
            "n": n,
            "mean_pct": ex_mean,
            "median_pct": ex_median,
            "win_rate_pct": 52.0,
        },
    }


def _report(setup_block: dict, *, cadence: str = "quarterly") -> dict:
    return {
        "mode": "calibration",
        "cadence": cadence,
        "tickers_scanned": 100,
        "signals": 200,
        "baseline_all_liquid": {
            "3m": {"n": 1000, "mean_pct": 4.0, "median_pct": 2.0, "win_rate_pct": 55.0},
            "6m": {"n": 1000, "mean_pct": 8.0, "median_pct": 5.0, "win_rate_pct": 58.0},
        },
        "by_primary_setup": setup_block,
    }


def test_aggregate_calibration_reports_marks_release_candidate(tmp_path):
    p1 = tmp_path / "one.json"
    p2 = tmp_path / "two.json"
    stable = {"3m": _metric(120, 2.0), "6m": _metric(120, 3.0)}
    p1.write_text(json.dumps(_report({"ema_stack_launch": stable})), encoding="utf-8")
    p2.write_text(json.dumps(_report({"ema_stack_launch": stable}, cadence="monthly")), encoding="utf-8")

    aggregate = aggregate_calibration_reports([p1, p2], min_sample=100)

    row = aggregate["sections"]["by_primary_setup"]["ema_stack_launch"]
    assert row["status"] == "release_candidate"
    assert row["runs_both_excess_positive"] == 2
    assert row["objective_excess_mean_pct"] == 2.5


def test_aggregate_calibration_reports_keeps_low_sample_as_watch_only(tmp_path):
    p1 = tmp_path / "one.json"
    explosive = {"3m": _metric(20, 12.0), "6m": _metric(20, 15.0)}
    p1.write_text(json.dumps(_report({"long_base_launch": explosive})), encoding="utf-8")

    aggregate = aggregate_calibration_reports([p1], min_sample=100)

    row = aggregate["sections"]["by_primary_setup"]["long_base_launch"]
    assert row["status"] == "watch_only_low_sample"


def test_calibration_aggregate_markdown_includes_recommendations(tmp_path):
    p1 = tmp_path / "one.json"
    weak = {"3m": _metric(120, -2.0, ex_median=-1.0, win=50.0), "6m": _metric(120, -3.0, ex_median=-2.0, win=50.0)}
    p1.write_text(json.dumps(_report({"glb": weak})), encoding="utf-8")

    aggregate = aggregate_calibration_reports([p1], min_sample=100)
    md = calibration_aggregate_markdown(aggregate)

    assert "downweight_candidate" in md
    assert "`glb`" in md

