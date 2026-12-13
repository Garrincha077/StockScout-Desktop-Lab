from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from stock_scout.data.cache import ParquetCache


def _frame(start: str, n: int) -> pd.DataFrame:
    dates = pd.date_range(start=start, periods=n, freq="B")
    return pd.DataFrame(
        {
            "open": np.linspace(100, 120, n),
            "high": np.linspace(101, 121, n),
            "low": np.linspace(99, 119, n),
            "close": np.linspace(100.5, 120.5, n),
            "volume": np.full(n, 1_000_000),
        },
        index=dates,
    )


def test_cache_round_trip(tmp_path):
    cache = ParquetCache(tmp_path)
    df = _frame("2024-01-02", 60)
    meta = cache.write(df, provider="test", ticker="AAA")
    assert meta.rows == 60

    back = cache.read("test", "AAA")
    assert len(back) == 60
    assert list(back.columns) == ["open", "high", "low", "close", "volume"]


def test_cache_metadata_roundtrip(tmp_path):
    cache = ParquetCache(tmp_path)
    df = _frame("2024-01-02", 30)
    cache.write(df, provider="test", ticker="BBB", adjusted=True)
    meta = cache.read_metadata("test", "BBB")
    assert meta is not None
    assert meta.ticker == "BBB"
    assert meta.provider == "test"
    assert meta.rows == 30
    assert meta.adjusted is True


def test_cache_merge_append_dedupes(tmp_path):
    cache = ParquetCache(tmp_path)
    df1 = _frame("2024-01-02", 30)
    cache.write(df1, "test", "CCC")
    # Overlapping append: last 5 of df1 + 10 new
    overlap_start = df1.index[-5].strftime("%Y-%m-%d")
    df2 = _frame(overlap_start, 15)
    cache.merge_append(df2, "test", "CCC")
    back = cache.read("test", "CCC")
    # Should have 30 + 10 = 40 unique dates (5 overlapped)
    assert len(back) == 40
    assert back.index.is_unique


def test_cache_force_invalidate(tmp_path):
    cache = ParquetCache(tmp_path)
    df = _frame("2024-01-02", 30)
    cache.write(df, "test", "DDD")
    assert cache.path("test", "DDD").exists()
    n = cache.force_invalidate("test", "DDD")
    assert n >= 1
    assert not cache.path("test", "DDD").exists()
