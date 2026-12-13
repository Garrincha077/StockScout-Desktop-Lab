from __future__ import annotations

from types import SimpleNamespace

import pytest

from stock_scout.cli import (
    _apply_ai_mode,
    _apply_scan_data_mode,
    _report_publish_reasons,
    _resolve_report_date,
    _resolve_scan_universe_source,
)
from stock_scout.config.schema import AIRankerConfig


def _settings(tmp_path):
    return SimpleNamespace(
        project_root=tmp_path,
        reports=SimpleNamespace(output_dir="reports"),
        ai_ranker=AIRankerConfig(),
    )


def test_resolve_report_date_latest_uses_newest_folder_with_candidates(tmp_path):
    settings = _settings(tmp_path)
    reports = tmp_path / "reports"
    (reports / "2026-05-21").mkdir(parents=True)
    (reports / "2026-05-21" / "candidates.json").write_text('[{"ticker": "AAA"}]', encoding="utf-8")
    (reports / "2026-05-22").mkdir()
    (reports / "2026-05-22" / "candidates.json").write_text('[{"ticker": "BBB"}]', encoding="utf-8")
    (reports / "2026-05-23").mkdir()

    assert _resolve_report_date(settings, "latest") == "2026-05-22"
    assert _resolve_report_date(settings, "2026-05-21") == "2026-05-21"


def test_resolve_report_date_latest_requires_candidates(tmp_path):
    settings = _settings(tmp_path)

    with pytest.raises(ValueError, match="No report folders"):
        _resolve_report_date(settings, "latest")


def test_resolve_report_date_latest_skips_empty_and_failed_reports(tmp_path):
    settings = _settings(tmp_path)
    reports = tmp_path / "reports"
    (reports / "2026-05-21").mkdir(parents=True)
    (reports / "2026-05-21" / "candidates.json").write_text('[{"ticker": "AAA"}]', encoding="utf-8")
    (reports / "2026-05-22").mkdir()
    (reports / "2026-05-22" / "candidates.json").write_text("[]", encoding="utf-8")
    (reports / "2026-05-23").mkdir()
    (reports / "2026-05-23" / "candidates.json").write_text('[{"ticker": "CCC"}]', encoding="utf-8")
    (reports / "2026-05-23" / "run_metadata.json").write_text('{"data_status": "FAILED"}', encoding="utf-8")

    assert _resolve_report_date(settings, "latest") == "2026-05-21"


def test_apply_scan_data_mode_local_first_yfinance_limits_ohlcv_chain(tmp_path):
    settings = _settings(tmp_path)
    settings.marketdata = SimpleNamespace(scan_provider_fallback=False)
    settings.fetch = SimpleNamespace(sector_enrich_from_profiles=True)
    settings.providers = SimpleNamespace(
        primary_data_provider="alpaca",
        fallback_provider="alpaca",
        tertiary_fallback_provider="tiingo",
        deep_history_provider="stooq",
    )

    mode = _apply_scan_data_mode(settings, "local-first-yfinance")

    assert mode == "local-first-yfinance"
    assert settings.marketdata.scan_provider_fallback is True
    assert settings.providers.primary_data_provider == "yfinance"
    assert settings.providers.fallback_provider is None
    assert settings.providers.tertiary_fallback_provider is None
    assert settings.providers.deep_history_provider is None
    assert settings.fetch.sector_enrich_from_profiles is False


def test_resolve_scan_universe_source_defaults_and_aliases():
    assert _resolve_scan_universe_source("auto", "local-first-yfinance") == "eligible"
    assert _resolve_scan_universe_source("auto", "provider-chain") == "legacy"
    assert _resolve_scan_universe_source("liquidity-eligible", "provider-chain") == "eligible"
    assert _resolve_scan_universe_source("built", "local-only") == "legacy"


def test_report_publish_reasons_reject_empty_failed_run(tmp_path):
    report = tmp_path / "reports_pending" / "2026-06-01"
    report.mkdir(parents=True)
    (report / "candidates.json").write_text("[]", encoding="utf-8")
    (report / "run_metadata.json").write_text(
        '{"coverage_pct": 0, "data_status": "FAILED", "universe_size": 100, '
        '"failed_tickers_count": 100, "prefilter_passed": 0}',
        encoding="utf-8",
    )

    reasons = _report_publish_reasons(report, min_coverage_pct=95, max_failed_pct=2)

    assert "data_status=FAILED" in reasons
    assert "coverage_pct<95" in reasons
    assert "prefilter_passed<=0" in reasons
    assert "candidates_empty" in reasons


def test_report_publish_reasons_accept_healthy_run(tmp_path):
    report = tmp_path / "reports_pending" / "2026-06-01"
    report.mkdir(parents=True)
    (report / "candidates.json").write_text('[{"ticker": "AAA"}]', encoding="utf-8")
    (report / "run_metadata.json").write_text(
        '{"coverage_pct": 99, "data_status": "OK", "universe_size": 100, '
        '"failed_tickers_count": 1, "prefilter_passed": 10}',
        encoding="utf-8",
    )

    assert _report_publish_reasons(report, min_coverage_pct=95, max_failed_pct=2) == []


def test_apply_ai_mode_fast_and_deep_defaults():
    fast = SimpleNamespace(ai_ranker=AIRankerConfig(max_candidates=15))
    _apply_ai_mode(fast, "fast", None)
    assert fast.ai_ranker.compact_input is True
    assert fast.ai_ranker.include_raw_features is False
    assert fast.ai_ranker.max_candidates == 8

    deep = SimpleNamespace(ai_ranker=AIRankerConfig(max_candidates=15))
    _apply_ai_mode(deep, "deep", None)
    assert deep.ai_ranker.compact_input is False
    assert deep.ai_ranker.include_raw_features is False
    assert deep.ai_ranker.max_candidates == 5

    _apply_ai_mode(deep, "deep", 12)
    assert deep.ai_ranker.max_candidates == 12
