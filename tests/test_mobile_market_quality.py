from __future__ import annotations

import importlib.util
import json
import urllib.error
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from stock_scout.config.schema import Settings
from stock_scout.data.market_store import MarketDataStore
from stock_scout.pipeline import market_stress as stress
from stock_scout.pipeline.etf_cohort import compute_etf_cohort

_SPEC = importlib.util.spec_from_file_location("mobile_enrichment", Path(__file__).parents[1] / "scripts/enrich_mobile_data.py")
enrichment = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(enrichment)
SESSION = date(2026, 10, 8)


def _bars(end: str, count: int = 350) -> pd.DataFrame:
    index = pd.bdate_range(end=end, periods=count)
    close = np.linspace(30, 45, count)
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1,
                         "close": close, "volume": np.full(count, 1_000_000)}, index=index)


def test_hy_api_skips_missing_and_future_observations(monkeypatch, tmp_path):
    urls = []

    def response(url, _timeout):
        urls.append(url)
        return json.dumps({"observations": [
            {"date": "2026-10-09", "value": "9.9"},
            {"date": "2026-10-08", "value": "."},
            {"date": "2026-10-07", "value": "3.25"},
        ]})

    monkeypatch.setattr(stress, "_read_response", response)
    reading = stress.fetch_hy_observation("test-only-key", as_of=SESSION, cache_path=tmp_path / "hy.json")
    assert reading["value"] == 3.25
    assert reading["observed_at"] == "2026-10-07"
    assert reading["source"] == "fred_api"
    assert "observation_end=2026-10-08" in urls[0]
    assert "test-only-key" not in (tmp_path / "hy.json").read_text()


def test_hy_retries_keyless_csv_and_preserves_date(monkeypatch, tmp_path):
    calls = []

    def response(_url, _timeout):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("request URL with a private credential")
        return "observation_date,BAMLH0A0HYM2\n2026-10-07,3.20\n2026-10-08,.\n2026-10-09,9.9\n"

    monkeypatch.setattr(stress, "_read_response", response)
    monkeypatch.setattr(stress.time, "sleep", lambda *_: None)
    reading = stress.fetch_hy_observation("", as_of=SESSION, cache_path=tmp_path / "hy.json")
    assert len(calls) == 2
    assert reading["value"] == 3.2
    assert reading["observed_at"] == "2026-10-07"
    assert reading["error_code"] == "timeout"
    assert "credential" not in json.dumps(reading)


def test_hy_failed_fetch_uses_only_date_capped_valid_cache(monkeypatch, tmp_path):
    cache = tmp_path / "hy.json"
    cache.write_text(json.dumps({"series": "BAMLH0A0HYM2", "observations": [
        {"date": "2026-10-07", "value": 3.2},
        {"date": "2026-10-08", "value": float("nan")},
        {"date": "2026-10-09", "value": 9.9},
    ]}))
    monkeypatch.setattr(stress, "_read_response", lambda *_: (_ for _ in ()).throw(urllib.error.HTTPError("secret-url", 503, "error", {}, None)))
    reading = stress.fetch_hy_observation("", as_of=SESSION, cache_path=cache, attempts=1)
    assert reading["value"] == 3.2
    assert reading["status"] == "cached"
    assert reading["cache_used"] is True
    assert reading["error_code"] == "http_503"
    assert "secret-url" not in json.dumps(reading)


def test_missing_and_stale_hy_never_become_zero(monkeypatch, tmp_path):
    monkeypatch.setattr(stress, "_read_response", lambda *_: "observation_date,BAMLH0A0HYM2\n2026-10-08,.\n")
    reading = stress.fetch_hy_observation("", as_of=SESSION, attempts=1)
    assert reading["value"] is None and reading["status"] == "missing"
    stale = stress.observation(3.2, "2026-09-01", "fred_cache", SESSION, cache_used=True)
    assert stale["status"] == "stale" and stale["age_days"] == 37
    result = stress.compute_market_stress(pd.Series(np.full(40, 100.0)), float("inf"), float("nan"))
    assert result["vix"] is None and result["hy_spread"] is None


def test_public_stress_hides_hy_and_reports_two_visible_components():
    values = stress.compute_market_stress(pd.Series(np.linspace(100, 50, 40)), 45, 8.5)
    private = stress.add_stress_quality(values, as_of=SESSION, rsi_date="2026-10-08",
                                       vix=stress.observation(45, "2026-10-08", "vix", SESSION),
                                       hy=stress.observation(8.5, "2026-10-07", "fred_api", SESSION))
    assert private["level"] == 3 and private["data_status"] == "complete"
    public = stress.stress_public_snapshot(private)
    assert public["hy_spread"] is None
    assert public["components"]["hy_spread"]["value"] is None
    assert public["components"]["hy_spread"]["status"] == "restricted"
    assert public["available_components"] == 2
    assert public["current_components"] == 2
    assert public["level_provisional"] is True and public["data_status"] == "provisional"
    assert public["rule_tiers"][0] == {"level": 3, "rsi_max": 30.0, "vix_min": 40.0, "hy_min": 8.0, "required": 3}
    assert private["hy_spread"] == 8.5


def test_public_legacy_stress_preserves_known_values_with_unknown_dates():
    public = stress.stress_public_snapshot({"weekly_rsi": 55, "vix": 16, "vix_source": "vix", "hy_spread": 3.2})
    assert public["available_components"] == 2 and public["current_components"] == 0
    assert public["components"]["vix"]["status"] == "unknown_date"
    assert public["rule_tiers"][0]["level"] == 3
    assert public["hy_spread"] is None


def test_vix_excludes_future_bar_and_distinguishes_proxy(monkeypatch, tmp_path):
    class Provider:
        def get_daily_ohlcv(self, *_args):
            return _bars("2026-10-09", 3)

    monkeypatch.setattr("stock_scout.data.factory.build_provider", lambda *_args: Provider())
    reading = stress.fetch_vix_observation(Settings(project_root=tmp_path), as_of=SESSION)
    assert reading["observed_at"] == "2026-10-08"
    assert reading["value"] == 37.5
    assert reading["source"] == "vix"
    proxy = stress.observation(15, "2026-10-08", "realized_proxy", SESSION)
    result = stress.add_stress_quality(stress.compute_market_stress(pd.Series(np.ones(40))), as_of=SESSION,
                                       rsi_date="2026-10-08", vix=proxy,
                                       hy=stress.observation(3, "2026-10-07", "fred_api", SESSION))
    assert result["level_provisional"] is True and result["vix_source"] == "realized_proxy"


def test_etf_classifier_does_not_relabel_stale_etfs_using_fresh_spy(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("SPY", _bars("2026-10-09"), "test", adjusted=False)
        store.upsert_ohlcv("AAA", _bars("2026-07-23"), "test", adjusted=False)
        store.upsert_security_registry([{"ticker": "AAA", "name": "Example ordinary fund ETF", "etf": True}])
        store.write_etf_kinds([{"ticker": "AAA", "kind": "plain"}])
    finally:
        store.close()
    monkeypatch.setattr("stock_scout.pipeline.etf_cohort.classify_stage", lambda *_: {"stage": 2})
    cohort = compute_etf_cohort(settings, as_of=SESSION).to_dict()
    assert cohort["as_of"] == "2026-07-23"
    assert cohort["data_status"] == "stale"
    assert cohort["rows"][0]["last_bar"] == "2026-07-23"
    assert cohort["fresh_count"] == 0 and cohort["stale_count"] == 1


def test_etf_refresh_fetches_only_stale_delta_and_caps_future_bars(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    artifact = tmp_path / "data" / "etf_stages.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(json.dumps({"as_of": "2026-07-23", "rows": [
        {"ticker": "AAA", "name": "Example ordinary fund ETF", "etf_kind": "plain"},
        {"ticker": "BBB", "name": "Other ordinary fund ETF", "etf_kind": "plain"},
        {"ticker": "BAD", "name": "Direxion Daily Bull 3x ETF", "etf_kind": "leveraged"},
    ]}))
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("SPY", _bars("2026-10-08"), "test", adjusted=False)
        store.upsert_ohlcv("AAA", _bars("2026-07-23"), "test", adjusted=False)
        store.upsert_ohlcv("BBB", _bars("2026-10-08"), "test", adjusted=False)
    finally:
        store.close()
    calls = []

    class Provider:
        def get_bulk_daily_ohlcv(self, tickers, start, end, adjusted):
            calls.append((tickers, start, end, adjusted))
            return {"AAA": _bars("2026-10-09", 58)}

    monkeypatch.setattr(enrichment, "build_provider", lambda *_: Provider())
    monkeypatch.setattr("stock_scout.pipeline.etf_cohort.classify_stage", lambda *_: {"stage": 2})
    result = enrichment.refresh_etfs(settings, SESSION)
    assert len(calls) == 1 and calls[0][0] == ["AAA"]
    assert calls[0][1] == date(2026, 7, 18)
    assert calls[0][2] == SESSION and calls[0][3] is False
    assert result["fresh_count"] == 2 and result["data_status"] == "fresh"
    assert result["refresh"]["skipped_current"] == 1
    store = MarketDataStore.from_settings(settings, read_only=True)
    try:
        assert store.latest_bar_date("AAA") == SESSION
    finally:
        store.close()
    full_artifact = json.loads(artifact.read_text())
    verification = enrichment.refresh_etfs(settings, SESSION, refresh=False, limit=1)
    assert verification["data_status"] == "verification"
    assert json.loads(artifact.read_text()) == full_artifact
    assert artifact.with_name("etf_stages.verification.json").exists()


def test_delisted_funds_do_not_stop_refresh_before_active_funds(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    artifact = tmp_path / "data" / "etf_stages.json"
    artifact.parent.mkdir(parents=True)
    dead = {"DEAD1": "2026-06-08", "DEAD2": "2026-07-08", "DEAD3": "2026-07-09"}
    active = ["LIVE1", "LIVE2", "LIVE3", "LIVE4"]
    artifact.write_text(json.dumps({"rows": [
        {"ticker": ticker, "name": "Example ordinary ETF", "etf_kind": "plain"}
        for ticker in [*dead, *active]
    ]}))
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("SPY", _bars(SESSION.isoformat()), "test", adjusted=False)
        for ticker in [*dead, *active]:
            store.upsert_ohlcv(ticker, _bars(dead.get(ticker, "2026-07-23")), "test", adjusted=False)
    finally:
        store.close()
    calls = []

    class Provider:
        def get_bulk_daily_ohlcv(self, tickers, start, end, adjusted):
            calls.append((tickers, start))
            return {ticker: _bars(SESSION.isoformat()) for ticker in tickers if ticker in active}

    monkeypatch.setattr(enrichment, "build_provider", lambda *_: Provider())
    monkeypatch.setattr("stock_scout.pipeline.etf_cohort.classify_stage", lambda *_: {"stage": 2})
    result = enrichment.refresh_etfs(settings, SESSION)
    assert len(calls) == 1 and set(calls[0][0]) == {*dead, *active}
    assert calls[0][1] == date(2026, 6, 3)
    assert result["refresh"]["attempted"] == 7
    assert result["refresh"]["updated"] == 4 and result["refresh"]["failed"] == 3
    assert result["refresh"]["deferred"] == 0 and result["refresh"]["stop_reason"] is None
    assert result["fresh_count"] == 4 and result["stale_count"] == 3


def test_etf_provider_cooldown_recovers_and_stops_within_budget(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    artifact = tmp_path / "data" / "etf_stages.json"
    artifact.parent.mkdir(parents=True)
    tickers = [f"ETF{i}" for i in range(7)]
    artifact.write_text(json.dumps({"rows": [
        {"ticker": ticker, "name": "Example ordinary ETF", "etf_kind": "plain"} for ticker in tickers
    ]}))
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("SPY", _bars(SESSION.isoformat()), "test", adjusted=False)
        for ticker in tickers:
            store.upsert_ohlcv(ticker, _bars("2026-07-23"), "test", adjusted=False)
    finally:
        store.close()
    clock = [0.0]
    calls = []
    monkeypatch.setattr(enrichment.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(enrichment.time, "sleep", lambda pause: clock.__setitem__(0, clock[0] + pause))

    class Provider:
        def get_bulk_daily_ohlcv(self, names, start, end, adjusted):
            calls.append(clock[0])
            return {names[0]: _bars(SESSION.isoformat())} if len(calls) == 3 else {}

    monkeypatch.setattr(enrichment, "build_provider", lambda *_: Provider())
    monkeypatch.setattr("stock_scout.pipeline.etf_cohort.classify_stage", lambda *_: {"stage": 2})
    result = enrichment.refresh_etfs(settings, SESSION, batch_size=1)
    assert calls == [0, 60, 120, 130, 190, 250]
    assert result["refresh"]["updated"] == 1
    assert result["refresh"]["cooldowns"] == 4
    assert result["refresh"]["deferred"] == 1
    assert result["refresh"]["stop_reason"] == "empty_provider_batches"
    clock[0] = 0
    calls.clear()
    result = enrichment.refresh_etfs(settings, SESSION, batch_size=1, time_budget_seconds=50)
    assert calls == [0]
    assert result["refresh"]["stop_reason"] == "time_budget_exhausted"
    assert result["refresh"]["duration_seconds"] < 50


def test_metadata_quality_uses_source_dates_and_expires_past_earnings(tmp_path):
    cache = tmp_path / "data"
    cache.mkdir()
    pd.DataFrame([
        {"ticker": "AAA", "fetched_at": "2026-07-23T10:00:00Z", "earnings_date": "2026-08-01"},
        {"ticker": "BBB", "fetched_at": "2026-10-08T23:00:00Z", "earnings_date": None},
    ]).to_parquet(cache / "earnings_cache.parquet", index=False)
    pd.DataFrame([{"ticker": "AAA", "sector": "Technology", "evaluated_at": "2026-07-23T10:00:00Z"}]).to_parquet(cache / "sector_cache.parquet", index=False)
    result = enrichment.metadata_quality(tmp_path, SESSION, now=datetime(2026, 10, 9, 0, 0, tzinfo=UTC))
    assert result["sources"]["sectors"]["status"] == "stale"
    assert result["sources"]["sectors"]["newest_observed_at"] == "2026-07-23T10:00:00+00:00"
    assert result["per_ticker"]["AAA"]["earnings"]["status"] == "expired_event"
    assert result["per_ticker"]["BBB"]["earnings"]["status"] == "unavailable"
    assert result["sources"]["fundamentals"]["status"] == "missing"


def test_treasury_curve_date_cap_and_exact_date_spread(tmp_path, monkeypatch):
    requested = []

    def fetch_year(year, _session):
        requested.append(year)
        return ([{"date": "2025-12-31", "yields": {"2Y": 3.5, "10Y": 4.0}}] if year == 2025 else [
            {"date": "2026-10-07", "yields": {"2Y": 3.6, "10Y": 4.2}},
            {"date": "2026-10-08", "yields": {"2Y": 3.7, "10Y": 4.1}},
        ]), None

    monkeypatch.setattr(enrichment, "_fetch_treasury_year", fetch_year)
    result = enrichment.refresh_yield_curve(tmp_path, SESSION, years=1)
    assert sorted(requested) == [2025, 2026]
    assert result["as_of"] == "2026-10-08"
    assert result["spread_2s10s"][-1] == {"time": "2026-10-08", "value": 0.4}
    assert result["status"] == "partial"  # only two observed tenors, not twelve
    assert result["inverted"] is False
    assert all(row["as_of"] == "2026-10-08" for row in result["curve"])
    requested.clear()
    enrichment.refresh_yield_curve(tmp_path, SESSION, years=1)
    assert requested == [2026]  # immutable older years are cached


def test_treasury_parser_skips_missing_tenors_and_future_days():
    body = '''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">
    <entry><content><m:properties><d:NEW_DATE>2026-10-08T00:00:00</d:NEW_DATE><d:BC_2YEAR>3.7</d:BC_2YEAR><d:BC_10YEAR>4.1</d:BC_10YEAR><d:BC_30YEAR m:null="true"/></m:properties></content></entry>
    <entry><content><m:properties><d:NEW_DATE>2026-10-09T00:00:00</d:NEW_DATE><d:BC_10YEAR>9.9</d:BC_10YEAR></m:properties></content></entry></feed>'''
    records = enrichment._parse_treasury_xml(body, SESSION)
    assert records == [{"date": "2026-10-08", "yields": {"2Y": 3.7, "10Y": 4.1}}]


def test_treasury_failed_network_retains_old_value_and_explicit_staleness(tmp_path, monkeypatch):
    cache = tmp_path / "data" / "cache" / "macro" / "treasury_yields.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({"schema_version": "stockscout-treasury-cache/v1", "records": [
        {"date": "2026-09-01", "yields": {"2Y": 4.2, "10Y": 4.0}},
        {"date": "2026-10-09", "yields": {"2Y": 4.2, "10Y": 4.5}},
    ]}))
    monkeypatch.setattr(enrichment, "_fetch_treasury_year", lambda *_: ([], "http_503"))
    result = enrichment.refresh_yield_curve(tmp_path, SESSION, years=0)
    assert result["as_of"] == "2026-09-01"
    assert result["status"] == "stale" and result["cache_used"] is True
    assert result["inverted"] is True
    assert result["fetch_errors"] == {"2026": "http_503"}
