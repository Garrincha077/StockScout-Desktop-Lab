"""Regress the mobile EOD source choice and the real candidate-freshness gate."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import json
import sys

import duckdb
import pandas as pd
import pytest

from scripts.audit_mobile_candidate_freshness import candidate_freshness
from stock_scout.pipeline.orchestrator import PipelineRunner


def candles(dates):
    idx = pd.to_datetime(dates)
    return pd.DataFrame({"open": [10.0] * len(idx), "high": [11.0] * len(idx),
                         "low": [9.0] * len(idx), "close": [10.0] * len(idx),
                         "volume": [100.0] * len(idx)}, index=idx)


def runner_with_history(local, primary, fallback):
    runner = object.__new__(PipelineRunner)
    yfinance = SimpleNamespace(name="yfinance")
    stooq = SimpleNamespace(name="stooq")
    runner._active_primary = yfinance
    runner.primary = yfinance
    runner.fallback = stooq
    runner.tertiary = None
    runner.deep_history = stooq
    runner.settings = SimpleNamespace(
        cache=SimpleNamespace(weekly_history_years=2),
        marketdata=SimpleNamespace(scan_provider_fallback=True),
        stage_analysis=SimpleNamespace(weekly_sma_period=30, slope_lookback_weeks=5),
    )
    runner._local_daily_weekly = lambda *_: (local, pd.DataFrame())
    calls = []

    def fetch(provider, *_):
        calls.append(provider.name)
        return (primary if provider.name == "yfinance" else fallback), False

    runner._ensure_history_for = fetch
    return runner, calls


def test_yesterday_primary_does_not_shadow_fresh_secondary_and_weeklies_use_fresh_history():
    local = candles(["2026-10-08", "2026-10-09"])
    primary = candles(["2026-10-08", "2026-10-09", "2026-10-12"])
    fresh = candles(["2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13"])
    runner, calls = runner_with_history(local, primary, fresh)
    daily, weekly, provider, source = runner._fetch_with_fallback("AAPL", date(2026, 10, 1), date(2026, 10, 13))
    assert daily.index[-1].date() == date(2026, 10, 13)
    assert weekly.index[-1].date() >= date(2026, 10, 13)
    assert provider == "stooq" and source == "fallback"
    assert calls == ["yfinance", "stooq"]


def test_all_stale_sources_preserve_freshest_without_manufacturing_session_bar():
    local = candles(["2026-10-08"])
    primary = candles(["2026-10-08", "2026-10-12"])
    fallback = candles(["2026-10-08", "2026-10-09"])
    runner, calls = runner_with_history(local, primary, fallback)
    daily, weekly, provider, source = runner._fetch_with_fallback("AAPL", date(2026, 10, 1), date(2026, 10, 13))
    assert daily.index[-1].date() == date(2026, 10, 12)
    assert provider == "yfinance" and source == "primary"
    assert calls == ["yfinance", "stooq"]


def test_candidate_freshness_audit_uses_real_store_dates_and_fail_closed(tmp_path):
    report = tmp_path / "report"
    report.mkdir()
    (report / "candidates.json").write_text(json.dumps([
        {"ticker": "AAPL"}, {"ticker": "MSFT"}, {"ticker": "NVDA"}
    ]), encoding="utf-8")
    database = tmp_path / "market.duckdb"
    with duckdb.connect(str(database)) as conn:
        conn.execute("CREATE TABLE ohlcv_daily (ticker VARCHAR, date DATE)")
        conn.execute("INSERT INTO ohlcv_daily VALUES ('AAPL', '2026-10-13'), ('MSFT', '2026-10-12')")
    status = candidate_freshness(report, database, "2026-10-13")
    assert status["candidates"] == 3 and status["fresh"] == 1
    assert status["staleOrMissing"] == 2 and status["staleExamples"] == ["MSFT", "NVDA"]
    with pytest.raises(ValueError, match="invalid_session"):
        candidate_freshness(report, database, "2026-10-13;DELETE")
    (report / "candidates.json").write_text('[{"ticker":"AAPL"},{"ticker":"AAPL"}]', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_candidate_tickers"):
        candidate_freshness(report, database, "2026-10-13")


@pytest.mark.parametrize("fresh,expected", [(94, 1), (95, 0), (96, 0), (100, 0)])
def test_real_freshness_boundary_updates_diagnostics_without_changing_ranking(tmp_path, monkeypatch, fresh, expected):
    from scripts.audit_mobile_candidate_freshness import main
    report = tmp_path / "report"
    report.mkdir()
    candidate_bytes = json.dumps([{"ticker": f"T{i}"} for i in range(100)]).encode()
    (report / "candidates.json").write_bytes(candidate_bytes)
    database = tmp_path / "market.duckdb"
    with duckdb.connect(str(database)) as connection:
        connection.execute("CREATE TABLE ohlcv_daily (ticker VARCHAR, date DATE)")
        connection.executemany("INSERT INTO ohlcv_daily VALUES (?, '2026-10-14')", [(f"T{i}",) for i in range(fresh)])
    status = tmp_path / "status.json"
    status.write_text('{"status":"healthy","releaseEligible":true,"runId":"2026-10-14"}')
    monkeypatch.setattr(sys, "argv", ["audit", "--report-dir", str(report), "--market-db", str(database),
                                    "--session", "2026-10-14", "--status-file", str(status)])
    assert main() == expected
    state = json.loads(status.read_text())
    assert state["candidateFreshness"]["fresh"] == fresh
    assert state["releaseEligible"] is (expected == 0)
    if expected:
        assert state["status"] == "failed" and state["reason"] == "candidate_session_freshness_below_95"
    assert (report / "candidates.json").read_bytes() == candidate_bytes


def test_freshness_proof_rejects_a_false_healthy_flag_and_modified_ranking(tmp_path):
    from scripts.audit_mobile_candidate_freshness import record_freshness, verified_freshness
    (tmp_path / "candidates.json").write_text('[{"ticker":"AAA"}]')
    record_freshness(tmp_path, {"session": "2026-10-14", "candidates": 1, "fresh": 1})
    assert verified_freshness(tmp_path, "2026-10-14", 1)
    marker = tmp_path / "mobile_candidate_freshness.json"
    proof = json.loads(marker.read_text())
    proof["fresh"] = 0  # nominal eligible=true cannot override the real counts
    marker.write_text(json.dumps(proof))
    assert not verified_freshness(tmp_path, "2026-10-14", 1)
    proof["fresh"] = 1
    marker.write_text(json.dumps(proof))
    (tmp_path / "candidates.json").write_text('[{"ticker":"BBB"}]')
    assert not verified_freshness(tmp_path, "2026-10-14", 1)


def test_missing_audit_inputs_cannot_leave_a_healthy_diagnostic(tmp_path, monkeypatch):
    from scripts.audit_mobile_candidate_freshness import main
    status = tmp_path / "status.json"
    status.write_text('{"status":"healthy","releaseEligible":true}')
    monkeypatch.setattr(sys, "argv", ["audit", "--report-dir", str(tmp_path / "absent"),
                                    "--market-db", str(tmp_path / "missing.duckdb"), "--session", "2026-10-14",
                                    "--status-file", str(status)])
    assert main() == 1
    state = json.loads(status.read_text())
    assert state["status"] == "failed" and state["releaseEligible"] is False
    assert state["reason"] == "candidate_freshness_unavailable"
