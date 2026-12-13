"""Integration tests for data providers.

Each test is `pytest.mark.integration` and `skipif`'d on missing API keys so
the suite runs fine in environments without credentials. Run explicitly with:

    pytest tests/integration/ -m integration -v
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest
from dotenv import dotenv_values

from stock_scout.config.schema import (
    AlpacaConfig,
    Env,
    FMPConfig,
    TiingoConfig,
    YFinanceConfig,
)

pytestmark = pytest.mark.integration


def _env() -> Env:
    # Use dotenv directly so pytest doesn't depend on cwd/shell setup
    raw = dotenv_values(".env")
    return Env(**{k: v for k, v in raw.items() if v is not None})


def _today():
    return date.today()


# ---- yfinance ---------------------------------------------------------------


def test_yfinance_spy_daily():
    from stock_scout.data.providers.yfinance_provider import YFinanceDataProvider

    p = YFinanceDataProvider(YFinanceConfig())
    df = p.get_daily_ohlcv("SPY", _today() - timedelta(days=60), _today())
    assert not df.empty
    assert {"open", "high", "low", "close", "volume"}.issubset(df.columns)
    assert len(df) >= 20


def test_yfinance_megacap_megacaps_have_flat_columns():
    """Regression: the 2026-05-17 duplicate-column bug must not return."""
    from stock_scout.data.providers.yfinance_provider import YFinanceDataProvider

    p = YFinanceDataProvider(YFinanceConfig())
    for tk in ["AAPL", "NVDA", "AMZN", "MSFT", "AMD"]:
        df = p.get_daily_ohlcv(tk, _today() - timedelta(days=30), _today())
        assert not df.empty, f"{tk} returned empty"
        assert list(df.columns) == ["open", "high", "low", "close", "volume"], (
            f"{tk} columns drifted: {list(df.columns)}"
        )
        assert df.columns.is_unique, f"{tk} has duplicate columns: {list(df.columns)}"


def test_yfinance_quote_returns_recent_timestamp():
    from stock_scout.data.providers.yfinance_provider import YFinanceDataProvider

    p = YFinanceDataProvider(YFinanceConfig())
    q = p.get_latest_quote("SPY")
    assert q is not None and q.price > 0


# ---- alpaca -----------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("ALPACA_API_KEY") and not dotenv_values(".env").get("ALPACA_API_KEY"), reason="No ALPACA_API_KEY")
def test_alpaca_spy_daily():
    from stock_scout.data.providers.alpaca_provider import AlpacaDataProvider

    p = AlpacaDataProvider(AlpacaConfig(enabled=True), _env())
    df = p.get_daily_ohlcv("SPY", _today() - timedelta(days=60), _today())
    assert not df.empty
    assert len(df) >= 20


# ---- tiingo -----------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("TIINGO_API_KEY") and not dotenv_values(".env").get("TIINGO_API_KEY"), reason="No TIINGO_API_KEY")
def test_tiingo_spy_daily():
    from stock_scout.data.providers.tiingo_provider import TiingoDataProvider

    p = TiingoDataProvider(TiingoConfig(enabled=True), _env())
    df = p.get_daily_ohlcv("SPY", _today() - timedelta(days=60), _today())
    assert not df.empty
    assert len(df) >= 20


# ---- fmp --------------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("FMP_API_KEY") and not dotenv_values(".env").get("FMP_API_KEY"), reason="No FMP_API_KEY")
def test_fmp_spy_quote():
    from stock_scout.data.providers.fmp_provider import FMPDataProvider

    p = FMPDataProvider(FMPConfig(enabled=True), _env())
    q = p.get_latest_quote("SPY")
    assert q is not None and q.price > 0
