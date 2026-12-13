from __future__ import annotations

from scripts.run_ma_cluster_rvol_thrust_pilot import _dedupe_issuers, run


def _opportunity(ticker: str, as_of: str, *, tier: int | None, rs: float) -> dict:
    return {
        "ticker": ticker,
        "date": as_of,
        "path_key": f"{ticker}|{as_of}",
        "rs_rating": rs,
        "setup_evaluations": {
            "ma_cluster_volume_breakout": {
                "raw_features": {
                    "ma_cluster_thrust_daily": {
                        "available": True,
                        "tier": tier,
                        "nearest_score": 90.0,
                        "research_stop_level": 95.0,
                    }
                }
            }
        },
    }


def test_pilot_uses_point_in_time_tiers_and_same_date_rs_controls() -> None:
    spec = {
        "experiment_id": "test",
        "preregistration": "docs/prereg/2026-08-08-ma-cluster-rvol-thrust-pilot.md",
        "setup_id": "ma_cluster_rvol_thrust",
        "parameters": {"max_tier": 3},
        "train_end": "2022-06-30",
        "oos_start": "2023-01-01",
        "purge_calendar_days": 200,
        "rs_match_tolerance": 5.0,
        "horizons": ["3m", "6m"],
    }
    opportunities = [
        _opportunity("PICK", "2022-01-31", tier=1, rs=80.0),
        _opportunity("CTRL", "2022-01-31", tier=None, rs=79.0),
        _opportunity("OOSPICK", "2023-01-31", tier=2, rs=90.0),
        _opportunity("OOSCTRL", "2023-01-31", tier=None, rs=91.0),
    ]
    paths = {
        "PICK|2022-01-31": [1.1] * 126,
        "CTRL|2022-01-31": [1.02] * 126,
        "OOSPICK|2023-01-31": [0.94] * 126,
        "OOSCTRL|2023-01-31": [1.01] * 126,
    }
    entries = {key: 100.0 for key in paths}

    report = run(spec, opportunities, paths, entries)

    in_sample = report["blocks"]["is"]["primary"]
    held_out = report["blocks"]["oos"]["primary"]
    assert in_sample["coverage"]["selected"] == 1
    assert in_sample["horizons"]["3m"]["mean_r_excess_vs_rs_control"] > 0
    assert report["blocks"]["is"]["by_tier"]["1"]["horizons"]["3m"]["control_n"] == 1
    assert held_out["coverage"]["selected"] == 1
    assert held_out["horizons"]["3m"]["stop_out_rate"] == 1.0


def test_issuer_dedupe_keeps_one_alphabet_share_class_per_date() -> None:
    rows = [
        {"ticker": "GOOG", "date": "2025-06-30", "selected": True, "tier": 2, "nearest_score": 90.0},
        {"ticker": "GOOGL", "date": "2025-06-30", "selected": True, "tier": 3, "nearest_score": 99.0},
    ]

    retained, removed = _dedupe_issuers(rows)

    assert removed == 1
    assert [row["ticker"] for row in retained] == ["GOOG"]
