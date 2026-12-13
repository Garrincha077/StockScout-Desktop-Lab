"""Regression tests for the 1970-01-01 corruption (RangeIndex -> epoch nanos).

The bug: when a provider returned a DataFrame whose index was a RangeIndex
instead of a DatetimeIndex, `normalize_ohlcv` silently coerced 0..N integers
into nanosecond timestamps via `pd.to_datetime`, producing 1970-01-01 +
nanoseconds. 100 smoke tickers were contaminated before this guard was added."""
from __future__ import annotations

import pandas as pd
import pytest

from stock_scout.data.base import DataIntegrityError, normalize_ohlcv
from stock_scout.data.cache import ParquetCache
from stock_scout.data.quality import QualityCheckConfig, check_frame


def _good_frame(n: int = 100) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=n, freq="B")
    return pd.DataFrame(
        {
            "open": [100.0] * n,
            "high": [101.0] * n,
            "low": [99.0] * n,
            "close": [100.5] * n,
            "volume": [1_000_000] * n,
        },
        index=idx,
    )


def test_normalize_rejects_integer_range_index():
    """The exact case that produced 1970-01-01 corruption."""
    df = pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [10]},
    )  # default RangeIndex(0, 1)
    with pytest.raises(DataIntegrityError, match="Refusing to coerce numeric index"):
        normalize_ohlcv(df)


def test_normalize_rejects_epoch_nanosecond_index():
    """The corruption is caught by its signature, not by a year cutoff."""
    df = _good_frame(5)
    df.index = pd.to_datetime([0, 1, 2, 3, 4])  # epoch nanos -> 1970
    with pytest.raises(DataIntegrityError, match="1970-01-01"):
        normalize_ohlcv(df)


def test_normalize_rejects_converted_range_index():
    """pd.to_datetime(RangeIndex) arrives as a DatetimeIndex, past the dtype guard."""
    df = _good_frame(100)
    df.index = pd.to_datetime(pd.RangeIndex(100))
    with pytest.raises(DataIntegrityError, match="1970-01-01"):
        normalize_ohlcv(df)


def test_normalize_rejects_bars_on_the_epoch_date():
    df = _good_frame(3)
    df.index = pd.DatetimeIndex(["1970-01-01", "2024-01-02", "2024-01-03"])
    with pytest.raises(DataIntegrityError, match="1970-01-01"):
        normalize_ohlcv(df)


def test_normalize_keeps_genuine_deep_history():
    """Stooq carries AAPL from 1984 and index series from the 1930s."""
    for start in ("1938-01-03", "1984-09-07"):
        df = _good_frame(5)
        df.index = pd.bdate_range(start=start, periods=5)
        out = normalize_ohlcv(df)
        assert len(out) == 5
        assert out.index[0] == pd.Timestamp(start)


def test_normalize_rejects_implausibly_old_dates():
    df = _good_frame(3)
    df.index = pd.DatetimeIndex(["1850-01-01", "1850-01-02", "1850-01-03"])
    with pytest.raises(DataIntegrityError, match="implausible"):
        normalize_ohlcv(df)


def test_normalize_rejects_far_future_dates():
    df = _good_frame(3)
    df.index = pd.DatetimeIndex(
        [pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(days=400)] * 3
    )
    with pytest.raises(DataIntegrityError, match="future"):
        normalize_ohlcv(df)


def test_normalize_rejects_nat_index():
    df = _good_frame(3)
    df.index = pd.DatetimeIndex([pd.NaT, pd.Timestamp("2025-01-01"), pd.NaT])
    with pytest.raises(DataIntegrityError, match="NaT"):
        normalize_ohlcv(df)


def test_normalize_accepts_string_dates():
    df = _good_frame(3)
    df.index = pd.Index(["2025-01-01", "2025-01-02", "2025-01-03"])
    out = normalize_ohlcv(df)
    assert isinstance(out.index, pd.DatetimeIndex)
    assert out.index[0] == pd.Timestamp("2025-01-01")


def test_quality_check_detects_epoch_corruption():
    df = _good_frame(50)
    # Inject 5 epoch rows by force.
    bad_idx = pd.to_datetime([0, 1, 2, 3, 4])
    bad = pd.DataFrame(
        {c: df.iloc[0][c] for c in df.columns},
        index=bad_idx,
    )
    contaminated = pd.concat([bad, df]).sort_index()
    issues = check_frame(contaminated, ticker="ABCD", cfg=QualityCheckConfig(min_bars=10))
    codes = [i.code for i in issues]
    assert "epoch_corruption" in codes
    err = next(i for i in issues if i.code == "epoch_corruption")
    assert err.severity == "error"


def test_cache_write_rejects_corrupted_frame(tmp_path):
    cache = ParquetCache(tmp_path)
    # RangeIndex frame — the original bug input.
    bad = pd.DataFrame(
        {"open": [1.0, 2.0], "high": [1.0, 2.0], "low": [1.0, 2.0], "close": [1.0, 2.0], "volume": [10, 20]}
    )
    meta = cache.write(bad, "yfinance", "ABCD", "daily")
    assert meta.quality_status == "INTEGRITY_REJECTED"
    assert meta.rows == 0
    # And no parquet on disk.
    assert not cache.path("yfinance", "ABCD", "daily").exists()


def test_cache_read_drops_pre1990_rows(tmp_path):
    """A legacy contaminated parquet on disk should be filtered by read()."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    cache = ParquetCache(tmp_path)
    p = cache.path("yfinance", "OLDCONT", "daily")
    p.parent.mkdir(parents=True, exist_ok=True)
    # Build a frame that looks like the corruption pattern: 5 bars with
    # nanosecond epoch + 2 valid 2026 bars (mimics GOOGL).
    dates = list(pd.to_datetime([0, 1, 2, 3, 4])) + [
        pd.Timestamp("2026-05-15"),
        pd.Timestamp("2026-05-18"),
    ]
    df = pd.DataFrame(
        {
            "date": dates,
            "open": [1.0] * 7,
            "high": [1.0] * 7,
            "low": [1.0] * 7,
            "close": [1.0] * 7,
            "volume": [10] * 7,
        }
    )
    table = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(table, p)

    out = cache.read("yfinance", "OLDCONT", "daily")
    assert len(out) == 2
    assert out.index.min() >= pd.Timestamp("2026-05-15")
