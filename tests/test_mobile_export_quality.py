"""Regression checks at the public snapshot/history integration boundary."""
from __future__ import annotations

import gzip
import importlib.util
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd

from stock_scout.pipeline.market_stress import (
    add_stress_quality,
    compute_market_stress,
    observation,
)

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("mobile_quality_exporter", ROOT / "scripts/export_mobile_snapshot.py")
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)
HISTORY_SPEC = importlib.util.spec_from_file_location("mobile_quality_history", ROOT / "scripts/mobile_snapshot_history.py")
history = importlib.util.module_from_spec(HISTORY_SPEC)
HISTORY_SPEC.loader.exec_module(history)
SESSION = "2026-10-08"


def _read(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


def _report(source: Path, stress: dict) -> Path:
    report = source / "reports" / SESSION
    report.mkdir(parents=True)
    payloads = {
        "candidates.json": [{"ticker": "ABC", "score": 75, "price": 12, "setups": {}, "actionability": "watch"}],
        "excluded.json": [], "stages.json": [{"ticker": "ABC", "stage": 1, "price": 12}],
        "run_metadata.json": {"created_at": f"{SESSION}T21:00:00Z", "data_status": "OK",
                              "partial": False, "release_eligible": True,
                              "regime": {"state": "confirmed_uptrend", "stress": stress}},
    }
    for name, value in payloads.items():
        (report / name).write_text(json.dumps(value), encoding="utf-8")
    return report


def _all_values(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from _all_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from _all_values(child)
    else:
        yield value


def test_exported_stats_excludes_raw_hy_but_keeps_public_formula_and_truthful_quality(tmp_path):
    unique_hy = 8.7654321
    session = date.fromisoformat(SESSION)
    stress = compute_market_stress(pd.Series(np.linspace(100, 50, 40)), 45, unique_hy)
    stress = add_stress_quality(stress, as_of=session, rsi_date=SESSION,
                               vix=observation(45, SESSION, "vix", session),
                               hy=observation(unique_hy, "2026-10-07", "fred_api", session))
    source, output = tmp_path / "source", tmp_path / "snapshot"
    report = _report(source, stress)
    (report / "mobile_data_quality.json").write_text(json.dumps({
        "sources": {"earnings": {"status": "stale", "newest_observed_at": "2026-07-23T00:00:00Z"}},
        "per_ticker": {"ABC": {"earnings": {"status": "expired_event"}}},
    }))
    before = (report / "run_metadata.json").read_bytes()
    exporter.export_tables(exporter.load_api(source), SESSION, output)
    public = _read(output / "stats.json.gz")
    public_stress = public["regime"]["stress"]
    assert public_stress["hy_spread"] is None
    assert public_stress["components"]["hy_spread"]["value"] is None
    assert unique_hy not in list(_all_values(public))
    assert round(unique_hy, 2) not in list(_all_values(public))
    assert public_stress["available_components"] == 2
    assert public_stress["data_status"] == "provisional"
    assert public_stress["rule_tiers"][0]["hy_min"] == 8
    assert public_stress["conditions_met"][-1] == "hy>=8"
    assert public["data_quality"]["earnings"]["status"] == "stale"
    assert _read(output / "data-quality.json.gz")["per_ticker"]["ABC"]["earnings"]["status"] == "expired_event"
    assert (report / "run_metadata.json").read_bytes() == before


def test_legacy_stats_known_values_do_not_acquire_fabricated_freshness(tmp_path):
    source, output = tmp_path / "source", tmp_path / "snapshot"
    _report(source, {"weekly_rsi": 55, "vix": 17.5, "vix_source": "vix", "hy_spread": 3.25, "level": 0})
    exporter.export_tables(exporter.load_api(source), SESSION, output)
    stress = _read(output / "stats.json.gz")["regime"]["stress"]
    assert stress["available_components"] == 2
    assert stress["current_components"] == 0
    assert stress["components"]["weekly_rsi"]["observed_at"] is None
    assert stress["components"]["weekly_rsi"]["status"] == "unknown_date"
    assert stress["components"]["vix"]["observed_at"] is None
    assert stress["hy_spread"] is None and stress["level_provisional"] is True


def test_treasury_common_export_never_contains_observations_after_snapshot_date(tmp_path):
    source, output = tmp_path / "source", tmp_path / "snapshot"
    data = source / "data"
    data.mkdir(parents=True)
    (data / "yield_curve.json").write_text(json.dumps({
        "curve": [{"tenor": "2Y", "yield_pct": 3.7, "as_of": "2026-10-09"},
                  {"tenor": "10Y", "yield_pct": 4.1, "as_of": "2026-10-09"}],
        "spread_2s10s": [{"time": "2026-10-08", "value": 0.4}, {"time": "2026-10-09", "value": 0.5}],
        "as_of": "2026-10-09", "observed_at": "2026-10-09", "target_session": "2026-10-09",
        "status": "fresh", "source": "US Treasury", "age_days": 0,
    }))
    api = SimpleNamespace(GROUP_HISTORY_PATH=data / "group_history.parquet")
    exporter.common_artifacts(api, source, output, SESSION)
    curve = _read(output / "data/common/yield-curve.json.gz")
    assert all(row["as_of"] <= SESSION for row in curve["curve"])
    assert all(row["time"] <= SESSION for row in curve["spread_2s10s"])
    assert curve.get("as_of") is None or curve["as_of"] <= SESSION
    assert curve.get("observed_at") is None or curve["observed_at"] <= SESSION
    if not curve["curve"]:
        assert curve["status"] in {"unavailable", "partial"}
    assert curve["spread_2s10s"][-1] == {"time": SESSION, "value": 0.4}


def test_extended_weekly_export_is_bounded_and_preserves_exact_ohlcv_before_asof(tmp_path):
    database = tmp_path / "market-copy.duckdb"
    rows = [{"ticker": f"T{index:03}", "long_base_score": 60, "focus_score": index} for index in range(120)]
    names = [row["ticker"] for row in rows] + ["SPY", "QQQ"]
    with duckdb.connect(str(database)) as connection:
        connection.execute("CREATE TABLE ohlcv_daily(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT)")
        connection.executemany("INSERT INTO ohlcv_daily VALUES(?,?,?,?,?,?,?)", [
            (ticker, stamp, opening, high, low, close, volume)
            for ticker in names for stamp, opening, high, low, close, volume in (
                ("2026-10-05", 10, 12, 9, 11, 100),
                ("2026-10-08", 11, 14, 10, 13, 200),
                ("2026-10-09", 999, 1000, 998, 999, 1_000_000_000),
            )
        ])
    api = SimpleNamespace(_load_candidates=lambda _run_id: rows)
    destination = tmp_path / "snapshot"
    available = exporter.export_extended_weekly(api, SESSION, database, destination, SESSION)
    assert len(available) == 100
    assert {"SPY", "QQQ"}.issubset(available)
    assert "T000" not in available and "T119" in available
    bars = _read(destination / "weekly-extended/T119.json.gz")
    assert bars == [{"time": SESSION, "open": 10.0, "high": 14.0, "low": 9.0, "close": 13.0, "volume": 300}]


def _snapshot(root: Path, day: str, rows: list[dict]) -> None:
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({"marketDataDate": day, "latestRun": day,
                                                   "sourceReleaseEligible": True, "sourcePartial": False}))
    report = root / "data/runs" / day
    report.mkdir(parents=True)
    (report / "candidates.json").write_text(json.dumps(rows))


def test_history_retains_first_seen_when_name_returns_after_retention_window(tmp_path):
    old, day2, day3, returned = [tmp_path / name for name in ("old", "day2", "day3", "returned")]
    _snapshot(old, "2026-10-05", [{"ticker": "ABC", "actionability": "watch"}])
    history.merge_history(old, max_sessions=2)
    _snapshot(day2, "2026-10-06", [{"ticker": "OTHER", "actionability": "watch"}])
    history.merge_history(day2, old, max_sessions=2)
    _snapshot(day3, "2026-10-07", [{"ticker": "OTHER", "actionability": "watch"}])
    history.merge_history(day3, day2, max_sessions=2)
    _snapshot(returned, SESSION, [{"ticker": "ABC", "actionability": "watch"}])
    result = history.merge_history(returned, day3, max_sessions=2)
    assert result["tracking"]["ABC"]["first_seen"] == "2026-10-05"
    assert result["tracking"]["ABC"]["consecutive_sessions"] == 1


def test_history_does_not_claim_continuous_phase_across_missing_observation(tmp_path):
    first, missing, returned = [tmp_path / name for name in ("first", "missing", "returned")]
    _snapshot(first, "2026-10-06", [{"ticker": "ABC", "actionability": "watch", "long_base_phase": "forming"}])
    history.merge_history(first)
    _snapshot(missing, "2026-10-07", [{"ticker": "OTHER", "actionability": "watch"}])
    history.merge_history(missing, first)
    _snapshot(returned, SESSION, [{"ticker": "ABC", "actionability": "watch", "long_base_phase": "forming"}])
    result = history.merge_history(returned, missing)
    assert result["tracking"]["ABC"]["consecutive_sessions"] == 1
    assert result["tracking"]["ABC"]["phase_started"] == SESSION
    assert result["tracking"]["ABC"]["status_started"] == SESSION
