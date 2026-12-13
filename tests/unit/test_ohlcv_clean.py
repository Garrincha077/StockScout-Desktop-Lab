from __future__ import annotations

import numpy as np
import pandas as pd

from api.main import clean_ohlcv_for_serving


def _frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    return df.set_index(pd.to_datetime(df.pop("date")))


def test_drops_epoch_and_nat_rows():
    df = _frame(
        [
            {"date": "1970-01-01", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"date": "2024-01-02", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
        ]
    )
    out = clean_ohlcv_for_serving(df)
    assert len(out) == 1
    assert out.iloc[0]["close"] == 10


def test_keeps_genuine_deep_history():
    """A 1938 index bar is real data, not corruption — it must reach the chart."""
    df = _frame(
        [
            {"date": "1938-01-03", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"date": "1984-09-07", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"date": "2024-01-02", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
        ]
    )
    out = clean_ohlcv_for_serving(df)
    assert len(out) == 3
    assert out.iloc[0]["date"] == pd.Timestamp("1938-01-03")


def test_drops_nonpositive_and_nonfinite():
    df = _frame(
        [
            {"date": "2024-01-01", "open": 0, "high": 11, "low": 9, "close": 10, "volume": 1},   # open 0 -> drop
            {"date": "2024-01-02", "open": 10, "high": np.nan, "low": 9, "close": 10, "volume": 1},  # NaN high -> drop
            {"date": "2024-01-03", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 1},   # keep
        ]
    )
    out = clean_ohlcv_for_serving(df)
    assert len(out) == 1
    assert out.iloc[0]["close"] == 11


def test_clamps_incoherent_high_low():
    # high below the body / low above the body -> clamped to enclose open & close.
    df = _frame(
        [
            {"date": "2024-01-02", "open": 10, "high": 9, "low": 11, "close": 12, "volume": 1},
        ]
    )
    out = clean_ohlcv_for_serving(df)
    row = out.iloc[0]
    assert row["high"] >= max(row["open"], row["close"])  # 12
    assert row["low"] <= min(row["open"], row["close"])    # 10
    assert row["high"] == 12 and row["low"] == 10


def test_sorted_ascending_and_empty_passthrough():
    df = _frame(
        [
            {"date": "2024-01-05", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
            {"date": "2024-01-01", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1},
        ]
    )
    out = clean_ohlcv_for_serving(df)
    assert list(out["date"]) == sorted(out["date"])
    assert clean_ohlcv_for_serving(pd.DataFrame()).empty
