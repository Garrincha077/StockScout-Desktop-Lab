"""The experiment runner must replay fixed parameters without touching OOS choices."""
from __future__ import annotations

from stock_scout.backtest.setup_experiment import ExperimentSpec, run_experiment


def _raw(atr_ratio: float) -> dict[str, object]:
    return {
        "history_bars": 120,
        "m_and_a_confidence": "low",
        "pivot_level": 100.0,
        "close": 99.0,
        "distance_to_pivot_pct": -1.0,
        "atr10": atr_ratio * 2.0,
        "atr50": 2.0,
        "atr10_over_atr50": atr_ratio,
        "ema10": 98.0,
        "ema20": 97.0,
        "sma50": 96.0,
        "avg_dollar_volume_50d": 20_000_000.0,
        "volume_dryup_score": 60.0,
        "clv5": 0.8,
        "extension_pct": -1.0,
        "extension_atr_multiples": -0.5,
        "bars_since_cross": None,
        "pocket_pivot": False,
        "higher_lows": 0,
    }


def _opportunity(ticker: str, as_of: str, rs: float, atr_ratio: float) -> dict[str, object]:
    raw = _raw(atr_ratio)
    return {
        "ticker": ticker,
        "date": as_of,
        "path_key": f"{ticker}|{as_of}",
        "rs_rating": rs,
        "setup_evaluations": {
            "tight_breakout": {
                "setup_id": "tight_breakout",
                "triggered": False,
                "raw_features": raw,
                "failed_conditions": ["no_atr_contraction"],
            },
        },
    }


def test_fixed_tight_breakout_replay_reports_before_after_and_rs_controls():
    spec = ExperimentSpec.from_mapping({
        "experiment_id": "fixture-tight-breakout",
        "preregistration": "docs/prereg/fixture.md",
        "setup_id": "tight_breakout",
        "parameters": {"atr_contraction_ratio": 0.85},
        "train_end": "2024-01-31",
        "oos_start": "2024-07-01",
        "purge_calendar_days": 126,
        "rs_match_tolerance": 5.0,
    })
    opportunities = [
        _opportunity("IS_PICK", "2024-01-31", 80.0, 0.5),
        _opportunity("IS_CTRL", "2024-01-31", 81.0, 0.9),
        _opportunity("OOS_PICK", "2024-07-31", 82.0, 0.5),
        _opportunity("OOS_CTRL", "2024-07-31", 83.0, 0.9),
    ]
    paths = {
        "IS_PICK|2024-01-31": [1.02] * 126,
        "IS_CTRL|2024-01-31": [1.01] * 126,
        "OOS_PICK|2024-07-31": [1.02] * 126,
        "OOS_CTRL|2024-07-31": [1.01] * 126,
    }
    entries = {key: 100.0 for key in paths}

    report = run_experiment(spec, opportunities, paths, entries)

    assert report["blocks"]["is"]["before"]["coverage"]["selected"] == 0
    after = report["blocks"]["oos"]["after"]
    assert after["coverage"]["selected"] == 1
    assert after["horizons"]["3m"]["control_n"] == 1
    assert after["horizons"]["3m"]["mean_r_excess_vs_rs_control"] is not None
    assert report["blocks"]["oos"]["cell_stability"]["after"]["2024"]["selected"] == 1


def test_experiment_spec_rejects_unregistered_parameter():
    try:
        ExperimentSpec.from_mapping({
            "experiment_id": "fixture",
            "preregistration": "docs/prereg/fixture.md",
            "setup_id": "tight_breakout",
            "parameters": {"headline_ranking": 1},
            "train_end": "2024-01-31",
            "oos_start": "2024-07-01",
        })
    except ValueError as exc:
        assert "unsupported tight_breakout parameters" in str(exc)
    else:
        raise AssertionError("unregistered parameter was accepted")
