from __future__ import annotations

import hashlib
import json
import multiprocessing
import pickle
import time
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from stock_scout.config.schema import Settings
from stock_scout.data.market_store import MarketDataStore, market_store_path
from stock_scout.pipeline.mobile_swing import (
    SCHEMA, _bounded_bulk_fetch, capture_swing_universe, clean_bars, enrich_mobile_swing, nyse_sessions, swing_metrics,
)

SESSION = date(2026, 10, 9)


@pytest.fixture(scope="module")
def sessions():
    return nyse_sessions(SESSION)


def _bars(index, close=100.0, volume=1_000_000):
    prices = np.full(len(index), close) if np.isscalar(close) else np.asarray(close)
    return pd.DataFrame({"open": prices, "high": prices + 1, "low": prices - 1,
                         "close": prices, "volume": np.full(len(index), volume)}, index=index)


def _meta(ticker="AAA"):
    return {"ticker": ticker, "name": ticker + " Inc", "exchange": "NASDAQ", "securityType": "common"}


def _capture(root, tickers=("AAA",), session=SESSION):
    registry = SimpleNamespace(tickers=list(tickers), records=[
        {"ticker": ticker, "name": ticker + " Inc", "exchange": "NASDAQ", "is_common_stock": True,
         "raw_source": "nasdaq_trader"} for ticker in tickers])
    report = root / "reports" / session.isoformat()
    capture_swing_universe(report, registry, session)
    return report


def _seed(root, frames):
    settings = Settings(project_root=root)
    store = MarketDataStore(market_store_path(settings))
    try:
        for ticker, frame in frames.items():
            store.upsert_ohlcv(ticker, frame, "fixture", adjusted=False)
    finally:
        store.close()
    return settings


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class Provider:
    def __init__(self, frames=None, fail=False):
        self.frames = frames or {}
        self.calls = []
        self.fail = fail

    def get_bulk_daily_ohlcv(self, tickers, start, end, adjusted=True):
        self.calls.append((list(tickers), start, end, adjusted))
        if self.fail:
            raise OSError("fixture outage")
        return {ticker: self.frames[ticker] for ticker in tickers if ticker in self.frames}


def _blocked_bulk_worker(settings, names, beginning, session, output):
    time.sleep(10)
    with open(output, "wb") as handle:
        pickle.dump({"frames": {}, "error": None}, handle)


def _fixture_bulk_worker(settings, names, beginning, session, output):
    with open(output, "wb") as handle:
        pickle.dump({"frames": {names[0]: _bars(pd.DatetimeIndex([pd.Timestamp(session)]))}, "error": None}, handle)


def test_rvol_and_liquidity_exclude_current_and_use_exact_previous_sessions(sessions):
    bars = _bars(sessions)
    bars.loc[sessions[-1], "volume"] = 3_000_000
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["rvol20"] == 3
    assert row["avgVolume20"] == 1_000_000
    assert row["avgDollarVolume20"] == 100_000_000
    assert row["quality"]["status"] == "fresh"


def test_daily_gain_and_opening_gap_are_different(sessions):
    bars = _bars(sessions)
    bars.loc[sessions[-1], ["high", "close"]] = [121, 120]
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["return1dPct"] == pytest.approx(20)
    assert row["gapPct"] == 0
    bars.loc[sessions[-1], ["open", "high", "close"]] = [110, 111, 105]
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["gapPct"] == pytest.approx(10)
    assert row["return1dPct"] == pytest.approx(5)


def test_ytd_uses_previous_calendar_year_close_and_ipo_has_no_guessed_baseline(sessions):
    bars = _bars(sessions)
    baseline = sessions[sessions.year < SESSION.year][-1]
    bars.loc[baseline, ["open", "high", "low", "close"]] = [40, 41, 39, 40]
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["ytdReturnPct"] == pytest.approx(150)
    ipo = bars.loc[bars.index.year == SESSION.year]
    assert swing_metrics(_meta(), ipo, _bars(sessions), sessions)["ytdReturnPct"] is None


def test_first_session_of_year_uses_actual_december31_anchor():
    sessions = nyse_sessions(date(2026, 1, 2))
    bars = _bars(sessions)
    previous_year_close = pd.Timestamp("2025-12-31")
    bars.loc[previous_year_close, ["open", "high", "low", "close"]] = [40, 41, 39, 40]
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["ytdReturnPct"] == pytest.approx(150)
    assert row["return1dPct"] == pytest.approx(150)


def test_new_high_requires_all_previous252_sessions_and_strict_price_break(sessions):
    bars = _bars(sessions)
    assert swing_metrics(_meta(), bars, _bars(sessions), sessions)["new52WeekHigh"] is False
    bars.loc[sessions[-1], "high"] = 101.01
    assert swing_metrics(_meta(), bars, _bars(sessions), sessions)["new52WeekHigh"] is True
    assert swing_metrics(_meta(), bars.tail(252), _bars(sessions), sessions)["new52WeekHigh"] is None


def test_beta_uses252_aligned_one_session_returns_and_no_forward_fill(sessions):
    rng = np.random.default_rng(11)
    market_returns = rng.normal(0.001, 0.005, len(sessions) - 1)
    spy = _bars(sessions, np.r_[100, 100 * np.cumprod(1 + market_returns)])
    stock = _bars(sessions, np.r_[50, 50 * np.cumprod(1 + 2 * market_returns)])
    row = swing_metrics(_meta(), stock, spy, sessions)
    assert row["beta252SPY"] == pytest.approx(2, abs=1e-10)
    assert swing_metrics(_meta(), stock.tail(252), spy, sessions)["beta252SPY"] is None
    assert swing_metrics(_meta(), stock.drop(sessions[-40]), spy, sessions)["beta252SPY"] is None
    assert swing_metrics(_meta(), stock, spy.drop(sessions[-40]), sessions)["beta252SPY"] is None
    assert swing_metrics(_meta(), stock, _bars(sessions), sessions)["beta252SPY"] is None


def test_missing_previous_session_never_bridges_gap_and_future_bars_ignored(sessions):
    bars = _bars(sessions).drop(sessions[-2])
    future = _bars(pd.DatetimeIndex([pd.Timestamp("2026-10-12")]), close=999)
    row = swing_metrics(_meta(), pd.concat([bars, future]), _bars(sessions), sessions)
    assert row["close"] == 100 and row["asOf"] == SESSION.isoformat()
    assert row["return1dPct"] is None and row["gapPct"] is None and row["rvol20"] is None
    assert row["quality"]["unavailableMetrics"]["return1dPct"] == "missing_previous_session"


def test_twenty_one_bar_ipo_can_surface_volume_and_gap_without_beta(sessions):
    bars = _bars(sessions[-21:])
    bars.loc[sessions[-1], "volume"] = 2_000_000
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["rvol20"] == 2 and row["gapPct"] == 0
    assert row["beta252SPY"] is None and row["new52WeekHigh"] is None
    assert row["ytdReturnPct"] is None


@pytest.mark.parametrize("volume", [np.nan, -1, np.inf])
def test_invalid_volume_is_null_not_invented_zero(sessions, volume):
    bars = _bars(sessions)
    bars["volume"] = bars["volume"].astype(float)
    bars.loc[sessions[-1], "volume"] = volume
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["rvol20"] is None
    assert row["avgVolume20"] == 1_000_000
    assert "invalid_volume" in row["quality"]["issues"]


def test_observed_zero_volume_and_zero_baseline_are_distinguished(sessions):
    bars = _bars(sessions)
    bars.loc[sessions[-1], "volume"] = 0
    assert swing_metrics(_meta(), bars, _bars(sessions), sessions)["rvol20"] == 0
    bars.loc[sessions[-21:-1], "volume"] = 0
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["avgVolume20"] == 0 and row["rvol20"] is None


def test_stale_and_invalid_prices_are_explicit(sessions):
    bars = _bars(sessions)
    bars.loc[sessions[-1], "close"] = np.inf
    row = swing_metrics(_meta(), bars, _bars(sessions), sessions)
    assert row["quality"]["status"] == "stale"
    assert row["asOf"] == sessions[-2].date().isoformat()
    assert row["close"] == 100 and row["rvol20"] is None
    assert clean_bars(None, sessions).empty


def test_missing_registry_is_unavailable_without_creating_swing_store(tmp_path):
    report = tmp_path / "reports" / SESSION.isoformat()
    result = enrich_mobile_swing(Settings(project_root=tmp_path), SESSION, report, refresh=False)
    assert result["coverage"]["status"] == "unavailable" and result["rows"] == []
    assert result["universe"]["reason"] == "run_universe_not_captured"
    assert not (tmp_path / "data/market/swing.duckdb").exists()


def test_main_database_and_ranked_artifacts_are_unchanged(tmp_path, sessions):
    report = _capture(tmp_path, ("AAA", "YOUNG", "STALE"))
    frames = {"AAA": _bars(sessions), "YOUNG": _bars(sessions[-21:]), "STALE": _bars(sessions[:-1]),
              "SPY": _bars(sessions), "QQQ": _bars(sessions)}
    settings = _seed(tmp_path, frames)
    ranks = {"candidates.csv": b"ticker,score\nAAA,42\n", "ranked.json": b'[{"ticker":"AAA","score":42}]'}
    for name, body in ranks.items():
        (report / name).write_bytes(body)
    before = hashlib.sha256(market_store_path(settings).read_bytes()).hexdigest()
    result = enrich_mobile_swing(settings, SESSION, report, refresh=False)
    assert hashlib.sha256(market_store_path(settings).read_bytes()).hexdigest() == before
    assert all((report / name).read_bytes() == body for name, body in ranks.items())
    assert result["schemaVersion"] == SCHEMA
    assert result["coverage"]["requested"] == 3
    assert result["coverage"]["fresh"] == 2 and result["coverage"]["stale"] == 1
    assert result["coverage"]["insufficientHistory"] == 1
    assert result["defaultPersonalLiquidity"] == {"minPrice": 5, "minAvgDollarVolume20": 5_000_000}
    assert result["benchmarks"]["SPY"]["asOf"] == SESSION.isoformat()
    assert (tmp_path / "data/market/swing.duckdb").is_file()
    assert not (tmp_path / "data/cache").exists()
    assert all("score" not in row and "trade_plan" not in row for row in result["rows"])
    assert json.loads((report / "swing.json").read_text())["coverage"] == result["coverage"]


def test_refresh_caps_future_data_and_writes_only_swing_store(tmp_path, sessions):
    report = _capture(tmp_path)
    settings = _seed(tmp_path, {"AAA": _bars(sessions[:-1]), "SPY": _bars(sessions), "QQQ": _bars(sessions)})
    before = market_store_path(settings).read_bytes()
    incoming = pd.concat([_bars(sessions[-5:]), _bars(pd.DatetimeIndex([pd.Timestamp("2026-10-12")]), close=999)])
    provider = Provider({"AAA": incoming})
    result = enrich_mobile_swing(settings, SESSION, report, provider=provider)
    assert result["rows"][0]["asOf"] == SESSION.isoformat() and result["rows"][0]["close"] == 100
    assert result["refresh"]["updated"] == 1
    assert provider.calls[0][1] == sessions[-2].date() - timedelta(days=5)
    assert provider.calls[0][3] is False
    assert market_store_path(settings).read_bytes() == before
    store = MarketDataStore(tmp_path / "data/market/swing.duckdb", read_only=True)
    try:
        assert store.latest_bar_date("AAA") == SESSION
    finally:
        store.close()


def test_three_empty_batches_stop_and_attempt_order_prevents_starvation(tmp_path):
    report = _capture(tmp_path, ("AAA", "BBB", "CCC", "DDD"))
    settings = Settings(project_root=tmp_path)
    clock, provider = Clock(), Provider(fail=True)
    result = enrich_mobile_swing(settings, SESSION, report, provider=provider, batch_size=1,
                                 monotonic=clock.monotonic, sleep=clock.sleep)
    assert result["refresh"]["stopReason"] == "empty_provider_batches"
    assert result["refresh"]["attempted"] == 3 and result["refresh"]["deferred"] == 3
    assert [call[0][0] for call in provider.calls] == ["AAA", "BBB", "CCC"]
    assert clock.sleeps == [20, 20]
    next_provider, next_clock = Provider(), Clock()
    enrich_mobile_swing(settings, SESSION, report, provider=next_provider, batch_size=1,
                        monotonic=next_clock.monotonic, sleep=next_clock.sleep)
    assert next_provider.calls[0][0] == ["DDD"]


def test_time_budget_defers_before_next_batch_and_minimum_interval_is_enforced(tmp_path):
    report = _capture(tmp_path, ("AAA", "BBB"))
    clock, provider = Clock(), Provider()
    result = enrich_mobile_swing(Settings(project_root=tmp_path), SESSION, report, provider=provider,
                                 time_budget_seconds=20, batch_size=1, batch_interval_seconds=0,
                                 monotonic=clock.monotonic, sleep=clock.sleep)
    assert len(provider.calls) == 1 and clock.sleeps == []
    assert result["refresh"]["stopReason"] == "time_budget_exhausted"
    assert result["refresh"]["deferred"] == 3


def test_batch_cooldown_starts_after_slow_provider_finishes(tmp_path):
    report = _capture(tmp_path, ("AAA", "BBB"))
    clock = Clock()

    class SlowProvider(Provider):
        starts = []

        def get_bulk_daily_ohlcv(self, *args, **kwargs):
            self.starts.append(clock.now)
            clock.now += 25
            return super().get_bulk_daily_ohlcv(*args, **kwargs)

    provider = SlowProvider()
    enrich_mobile_swing(Settings(project_root=tmp_path), SESSION, report, provider=provider,
                        batch_size=1, monotonic=clock.monotonic, sleep=clock.sleep)
    assert provider.starts == [0, 45, 90]
    assert clock.sleeps == [20, 20]


def test_bounded_network_worker_terminates_without_later_writes(tmp_path):
    before = {child.pid for child in multiprocessing.active_children()}
    started = time.monotonic()
    frames, error, timed_out = _bounded_bulk_fetch(Settings(project_root=tmp_path), ["AAA"], SESSION, SESSION,
                                                  1, tmp_path, worker=_blocked_bulk_worker)
    assert timed_out and error == "TimeoutError" and frames == {}
    assert time.monotonic() - started < 5
    assert {child.pid for child in multiprocessing.active_children()} == before
    assert not list(tmp_path.glob(".swing-refresh-*"))


def test_bounded_worker_returns_frames_and_removes_private_temporary_data(tmp_path):
    frames, error, timed_out = _bounded_bulk_fetch(Settings(project_root=tmp_path), ["AAA"], SESSION, SESSION,
                                                  10, tmp_path, worker=_fixture_bulk_worker)
    assert not timed_out and error is None
    assert frames["AAA"].index[-1].date() == SESSION
    assert not list(tmp_path.glob(".swing-refresh-*"))


def test_known_ipo_with_fresh_twenty_one_bars_is_not_refetched_for_preipo_history(tmp_path, sessions):
    report = _capture(tmp_path)
    settings = _seed(tmp_path, {"AAA": _bars(sessions[-21:]), "SPY": _bars(sessions), "QQQ": _bars(sessions)})
    pd.DataFrame([{"ticker": "AAA", "ipo_date": sessions[-21].date()}]).to_parquet(tmp_path / "data/ipo_cache.parquet")
    provider = Provider()
    result = enrich_mobile_swing(settings, SESSION, report, provider=provider)
    assert provider.calls == [] and result["rows"][0]["rvol20"] == 1
    assert result["rows"][0]["beta252SPY"] is None


def test_unknown_short_history_gets_one_probe_then_cooldown(tmp_path, sessions):
    report = _capture(tmp_path)
    settings = _seed(tmp_path, {"AAA": _bars(sessions[-21:]), "SPY": _bars(sessions), "QQQ": _bars(sessions)})
    first = Provider({"AAA": _bars(sessions[-21:])})
    enrich_mobile_swing(settings, SESSION, report, provider=first)
    assert first.calls[0][1] == SESSION - timedelta(days=420)
    second = Provider()
    result = enrich_mobile_swing(settings, SESSION, report, provider=second)
    assert second.calls == []
    assert result["coverage"]["insufficientHistory"] == 1


def test_failed_history_probe_is_retried_instead_of_entering_thirty_day_cooldown(tmp_path, sessions):
    report = _capture(tmp_path)
    settings = _seed(tmp_path, {"AAA": _bars(sessions[-21:]), "SPY": _bars(sessions), "QQQ": _bars(sessions)})
    first = Provider(fail=True)
    result = enrich_mobile_swing(settings, SESSION, report, provider=first)
    assert result["refresh"]["failed"] == 1
    store = MarketDataStore(tmp_path / "data/market/swing.duckdb", read_only=True)
    try:
        attempted_at, history_probe = store._conn.execute(
            "SELECT attempted_at,history_probe FROM mobile_swing_refresh WHERE ticker='AAA'").fetchone()
        assert attempted_at and history_probe is None
    finally:
        store.close()
    second = Provider({"AAA": _bars(sessions)})
    result = enrich_mobile_swing(settings, SESSION, report, provider=second)
    assert second.calls[0][0] == ["AAA"]
    assert second.calls[0][1] == SESSION - timedelta(days=420)
    assert result["rows"][0]["new52WeekHigh"] is False


def test_other_price_basis_is_not_silently_merged(tmp_path, sessions):
    report = _capture(tmp_path)
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore(market_store_path(settings))
    store.upsert_ohlcv("AAA", _bars(sessions), "fixture", adjusted=True)
    store.close()
    result = enrich_mobile_swing(settings, SESSION, report, refresh=False)
    assert result["rows"][0]["close"] is None
    assert "source_price_basis_conflict" in result["rows"][0]["quality"]["issues"]


def test_registry_capture_preserves_order_and_adr_cached_metadata(tmp_path):
    registry = SimpleNamespace(tickers=["ZZZ", "ADR", "AAA"], records=[
        {"ticker": "AAA", "name": "AAA Inc", "exchange": "NYSE", "is_common_stock": True, "raw_source": "nasdaq_trader"},
        {"ticker": "ADR", "name": "Company American Depositary Shares", "exchange": "NASDAQ", "is_common_stock": True, "raw_source": "nasdaq_trader"},
        {"ticker": "ZZZ", "name": None, "exchange": "cached", "is_common_stock": True, "raw_source": "cached_latest"},
    ])
    payload = capture_swing_universe(tmp_path, registry, SESSION)
    assert payload["tickers"] == ["ZZZ", "ADR", "AAA"] == registry.tickers
    assert payload["rows"][1]["securityType"] == "adr" and payload["rows"][1]["isADR"] is True
    assert payload["rows"][0]["securityType"] == "unknown"
    assert payload["status"] == "cached" and payload["count"] == 3


def test_cached_registry_recovers_known_identity_without_mutating_prior_store(tmp_path):
    prior = tmp_path / "swing.duckdb"
    store = MarketDataStore(prior)
    store.upsert_security_registry([
        {"ticker": "AAA", "name": "Example Inc", "exchange": "NYSE", "is_common_stock": True,
         "include_in_scan": True, "etf": False},
        {"ticker": "ADR", "name": "Example American Depositary Shares", "exchange": "NASDAQ", "is_common_stock": True,
         "include_in_scan": True, "etf": False},
    ])
    store.close()
    before = prior.read_bytes()
    registry = SimpleNamespace(tickers=["AAA", "ADR"], records=[
        {"ticker": ticker, "name": None, "exchange": "cached", "is_common_stock": True,
         "raw_source": "cached_latest"} for ticker in ("AAA", "ADR")])
    result = capture_swing_universe(tmp_path / "report", registry, SESSION, prior_store=prior)
    assert [row["securityType"] for row in result["rows"]] == ["common", "adr"]
    assert result["rows"][0]["exchange"] == "NYSE"
    assert result["rows"][1]["metadataSource"] == "prior_swing_registry"
    assert result["status"] == "cached" and prior.read_bytes() == before


@pytest.mark.parametrize("session", [date(2026, 10, 10), date(2026, 12, 25)])
def test_non_market_session_is_rejected(session):
    with pytest.raises(ValueError, match="nyse_session"):
        nyse_sessions(session)
