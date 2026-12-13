from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from stock_scout.config.schema import Settings
from stock_scout.data.market_store import MarketDataStore
from stock_scout.data import marketdata
from stock_scout.pipeline import mobile_session


def bars(*dates):
    return pd.DataFrame({"open": 10., "high": 11., "low": 9., "close": 10., "volume": 1000},
                        index=pd.to_datetime(list(dates)))


def settings_for(root):
    settings = Settings(project_root=root)
    settings.marketdata.price_basis = "split_only"
    return settings


def test_delta_uses_explicit_session_scope_and_ignores_future_bars(tmp_path, monkeypatch):
    settings = settings_for(tmp_path)
    store = MarketDataStore.from_settings(settings)
    store.upsert_ohlcv("AAA", bars("2026-10-13", "2026-10-15"), "yfinance", adjusted=False)
    assert store.latest_bar_dates(["AAA"], as_of=date(2026, 10, 14)) == {"AAA": date(2026, 10, 13)}
    store.close()
    requests = []

    class Provider:
        name = "yfinance"

        def get_bulk_daily_ohlcv(self, tickers, start, end, adjusted=True):
            requests.append((tickers, start, end, adjusted))
            frame = bars("2026-10-14", "2026-10-15")
            frame.loc[pd.Timestamp("2026-10-15"), "close"] = 10.5
            return {"AAA": frame}

    monkeypatch.setattr(marketdata, "_provider_chain", lambda *_: [Provider()])
    monkeypatch.setattr(marketdata, "sync_universe_registry", lambda *_: pytest.fail("explicit scope must not rebuild universe"))
    monkeypatch.setattr(marketdata, "last_trading_day", lambda: pytest.fail("completed session must not use host date"))
    result = marketdata.backfill_marketdata(settings, update_only=True, as_of=date(2026, 10, 14),
                                          tickers_override=["AAA"], provider_names=["yfinance"])
    assert requests == [(["AAA"], date(2026, 10, 14), date(2026, 10, 14), False)]
    assert result.stored_bars == 1
    store = MarketDataStore.from_settings(settings, read_only=True)
    try:
        assert store.latest_bar_dates(["AAA"], as_of=date(2026, 10, 14))["AAA"] == date(2026, 10, 14)
        # A provider's later bar cannot overwrite a different stored session.
        assert store._conn.execute("SELECT close FROM ohlcv_daily WHERE ticker='AAA' AND date='2026-10-15'").fetchone()[0] == 10
    finally:
        store.close()


def test_explicit_scope_does_not_turn_nan_into_real_nan_security(tmp_path):
    with pytest.raises(ValueError, match="invalid_explicit_market_universe"):
        marketdata.backfill_marketdata(settings_for(tmp_path), tickers_override=["nan"], as_of=date(2026, 10, 14))


def test_preparation_retries_only_missing_symbols_and_keeps_scanner_scope(tmp_path, monkeypatch):
    settings = settings_for(tmp_path)
    store = MarketDataStore.from_settings(settings)
    for ticker in ["AAA", "BBB", "SPY", "QQQ"]:
        store.upsert_ohlcv(ticker, bars("2026-10-13"), "yfinance", adjusted=False)
    store.close()
    calls = []

    def refresh(received, **kwargs):
        calls.append(kwargs)
        store = MarketDataStore.from_settings(received)
        try:
            for ticker in ("AAA", "SPY", "QQQ") if len(calls) == 1 else ("BBB",):
                store.upsert_ohlcv(ticker, bars("2026-10-14"), "yfinance", adjusted=False)
        finally:
            store.close()
        return SimpleNamespace(to_dict=lambda: {"stored": len(calls)})

    monkeypatch.setattr(mobile_session, "backfill_marketdata", refresh)
    monkeypatch.setattr(mobile_session.time, "sleep", lambda _: None)
    scanner = ["AAA", "BBB", "nan"]
    result = mobile_session.prepare_session_prices(settings, scanner, date(2026, 10, 14))
    assert scanner == ["AAA", "BBB", "nan"]
    assert calls[0]["tickers_override"] == ["AAA", "BBB", "SPY", "QQQ"]
    assert calls[1]["tickers_override"] == ["BBB"]
    assert [c["batch_size"] for c in calls] == [20, 10]
    assert all(c["as_of"] == date(2026, 10, 14) for c in calls)
    assert result["fresh"] == 4 and result["remaining"] == 0


def test_unreachable_fallback_has_one_bounded_attempt_not_duplicate_deep_history():
    first = SimpleNamespace(name="stooq", timeout_seconds=30, retry_attempts=3)
    second = SimpleNamespace(name="stooq", timeout_seconds=30, retry_attempts=3)
    runner = SimpleNamespace(fallback=first, deep_history=second, tertiary=None)
    mobile_session.bound_cloud_fallbacks(runner)
    assert runner.deep_history is first
    assert first.timeout_seconds == 8 and first.retry_attempts == 1
