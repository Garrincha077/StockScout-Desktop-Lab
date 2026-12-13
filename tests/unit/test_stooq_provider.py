from __future__ import annotations

from datetime import date

import pandas as pd

from stock_scout.data.providers import stooq_provider
from stock_scout.data.providers.stooq_provider import StooqDataProvider, _to_stooq_symbol


_SAMPLE_CSV = (
    "Date,Open,High,Low,Close,Volume\n"
    "2024-01-02,100.0,102.0,99.0,101.0,1000000\n"
    "2024-01-03,101.0,103.5,100.5,103.0,1200000\n"
    "2024-01-04,103.0,104.0,101.0,102.5,900000\n"
)


class _FakeResp:
    def __init__(self, text: str, status: int = 200):
        self.text = text
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_symbol_mapping():
    assert _to_stooq_symbol("AAPL") == "aapl.us"
    assert _to_stooq_symbol("BRK.B") == "brk-b.us"


def test_parses_csv_into_normalized_frame(monkeypatch):
    def fake_get(url, params=None, timeout=None, headers=None):
        return _FakeResp(_SAMPLE_CSV)

    monkeypatch.setattr(stooq_provider.requests, "get", fake_get)
    prov = StooqDataProvider()
    df = prov.get_daily_ohlcv("AAPL", date(2024, 1, 1), date(2024, 1, 5))
    assert not df.empty
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert isinstance(df.index, pd.DatetimeIndex)
    assert len(df) == 3
    assert float(df["close"].iloc[-1]) == 102.5


def test_empty_body_returns_empty_frame(monkeypatch):
    def fake_get(url, params=None, timeout=None, headers=None):
        return _FakeResp("No data\n")

    monkeypatch.setattr(stooq_provider.requests, "get", fake_get)
    prov = StooqDataProvider(retry_attempts=1)
    df = prov.get_daily_ohlcv("NOPE", date(2024, 1, 1), date(2024, 1, 5))
    assert df.empty


def test_weekly_falls_back_to_resampled_daily(monkeypatch):
    # Weekly endpoint returns nothing the first call, daily on the second.
    calls = {"n": 0}

    def fake_get(url, params=None, timeout=None, headers=None):
        calls["n"] += 1
        if params and params.get("i") == "w":
            return _FakeResp("No data\n")
        return _FakeResp(_SAMPLE_CSV)

    monkeypatch.setattr(stooq_provider.requests, "get", fake_get)
    prov = StooqDataProvider(retry_attempts=1)
    wk = prov.get_weekly_ohlcv("AAPL", date(2024, 1, 1), date(2024, 1, 5))
    assert not wk.empty
    assert list(wk.columns) == ["open", "high", "low", "close", "volume"]
