from __future__ import annotations

import concurrent.futures
import time

import pytest

from stock_scout.config.schema import AlpacaConfig, Env
from stock_scout.data.providers.alpaca_provider import AlpacaDataProvider


def _provider(timeout: float) -> AlpacaDataProvider:
    return AlpacaDataProvider(AlpacaConfig(request_timeout_seconds=timeout), Env())


def test_with_timeout_returns_fast_result():
    p = _provider(1.0)
    assert p._with_timeout(lambda x: x + 1, 41) == 42


def test_with_timeout_aborts_slow_call():
    p = _provider(0.15)
    with pytest.raises(concurrent.futures.TimeoutError):
        p._with_timeout(lambda: time.sleep(5))


def test_timeout_disabled_runs_inline():
    p = _provider(0)  # 0 -> no timeout guard
    assert p._with_timeout(lambda: "ok") == "ok"
