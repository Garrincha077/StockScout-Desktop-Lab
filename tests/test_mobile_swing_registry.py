from __future__ import annotations

import json
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from scripts import run_mobile_nightly
from stock_scout.config.schema import Settings
from stock_scout.mobile_policy import MIN_COVERAGE_PCT


@pytest.mark.parametrize("limit,expected_status", [(0, "healthy"), (1, "verification")])
def test_nightly_captures_full_registry_once_and_preserves_scanner_selection(tmp_path, monkeypatch, limit, expected_status):
    """Adding Swing cannot reorder/expand the scanner or lose its pre-cache scope."""
    session = date(2026, 10, 9)
    settings = Settings(project_root=tmp_path)
    settings.ai_ranker.enabled = False
    settings.alerts.enabled = False
    settings.reports.send_telegram = False
    settings.reports.send_email = False
    settings.providers.broker_provider = None
    registry = SimpleNamespace(tickers=["ZZZ", "AAA", "IPO"], records=[
        {"ticker": ticker, "name": ticker + " Inc", "exchange": "NASDAQ",
         "is_common_stock": True, "raw_source": "nasdaq_trader"} for ticker in ("AAA", "IPO", "ZZZ")])
    calls = {"registry": 0, "rank": 0}

    def universe(*_):
        calls["registry"] += 1
        return registry

    class Runner:
        market_store = None
        fallback = deep_history = tertiary = None

        def __init__(self, received):
            assert received is settings

        def run(self, tickers, *, as_of):
            calls["scan_tickers"] = list(tickers)
            assert as_of == session
            return "unchanged-result"

    report_dir = tmp_path / "reports" / session.isoformat()
    metadata = {"scan_date": session.isoformat(), "market_data_date": session.isoformat(),
                "base_date": session.isoformat(), "data_status": "OK", "partial": False,
                "release_eligible": True, "coverage_pct": 100, "candidate_count": 1}

    def persist(received, result, *, ai_enabled, min_release_coverage_pct):
        assert received is settings and result == "unchanged-result" and ai_enabled is False
        assert min_release_coverage_pct == MIN_COVERAGE_PCT
        calls["rank"] += 1
        report_dir.mkdir(parents=True)
        (report_dir / "run_metadata.json").write_text(json.dumps(metadata))
        (report_dir / "candidates.csv").write_text("ticker,score\nZZZ,42\n")

    monkeypatch.setattr("stock_scout.cli._bootstrap", lambda *_: settings)
    monkeypatch.setattr("stock_scout.cli._persist_and_rank", persist)
    monkeypatch.setattr("stock_scout.data.universe.build_universe_registry", universe)
    monkeypatch.setattr("stock_scout.pipeline.orchestrator.PipelineRunner", Runner)
    monkeypatch.setattr("stock_scout.pipeline.mobile_session.prepare_session_prices", lambda *_: {})
    monkeypatch.setattr("stock_scout.notifications.telegram.suppress_sends", lambda *_: None)
    monkeypatch.setattr("stock_scout.reporting.runs.list_report_runs", lambda *_: [
        {"base_date": session.isoformat(), "run_id": session.isoformat(), "version": 0}])
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: session)
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", ["nightly", "--manifest", str(tmp_path / "absent.json"),
                                    "--status-file", str(status), "--limit", str(limit)])
    assert run_mobile_nightly.main() == 0
    assert calls["registry"] == 1 and calls["rank"] == 1
    assert calls["scan_tickers"] == (registry.tickers[:limit] if limit else registry.tickers)
    assert registry.tickers == ["ZZZ", "AAA", "IPO"]
    captured = json.loads((report_dir / "swing-universe.json").read_text())
    assert captured["tickers"] == ["ZZZ", "AAA", "IPO"]
    assert [row["ticker"] for row in captured["rows"]] == registry.tickers
    assert json.loads(status.read_text())["status"] == expected_status
    assert (report_dir / "candidates.csv").read_text() == "ticker,score\nZZZ,42\n"
