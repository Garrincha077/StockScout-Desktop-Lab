from __future__ import annotations

import pandas as pd

from stock_scout.data.base import OHLCV_COLUMNS, normalize_ohlcv


def _idx(n: int = 5) -> pd.DatetimeIndex:
    return pd.date_range("2026-01-01", periods=n, freq="B")


def test_flat_columns_passthrough():
    df = pd.DataFrame(
        {"Open": [1.0]*5, "High": [2.0]*5, "Low": [0.5]*5, "Close": [1.5]*5, "Volume": [100]*5},
        index=_idx(),
    )
    out = normalize_ohlcv(df)
    assert list(out.columns) == OHLCV_COLUMNS
    assert len(out) == 5


def test_multiindex_columns_flatten():
    # yfinance occasionally returns this when concurrent fetches collide:
    # columns = MultiIndex([('Open','AAPL'), ('High','AAPL'), ...])
    cols = pd.MultiIndex.from_tuples(
        [("Open", "AAPL"), ("High", "AAPL"), ("Low", "AAPL"), ("Close", "AAPL"), ("Volume", "AAPL")]
    )
    df = pd.DataFrame(
        [[1.0, 2.0, 0.5, 1.5, 100]] * 5,
        index=_idx(),
        columns=cols,
    )
    out = normalize_ohlcv(df)
    assert list(out.columns) == OHLCV_COLUMNS
    assert out["close"].iloc[0] == 1.5


def test_duplicate_columns_after_flatten():
    # The 2026-05-17 bug: flat columns but duplicated names after MultiIndex
    # was lost. Caller already saw e.g. ['Date','open','open','high','high',...].
    df = pd.DataFrame(
        [[1.0, 1.1, 2.0, 2.1, 0.5, 0.6, 1.5, 1.6, 100, 101]] * 5,
        index=_idx(),
    )
    df.columns = ["open", "open", "high", "high", "low", "low", "close", "close", "volume", "volume"]
    out = normalize_ohlcv(df)
    assert list(out.columns) == OHLCV_COLUMNS
    # keep="first" — earlier duplicate wins
    assert out["close"].iloc[0] == 1.5
    assert out["volume"].iloc[0] == 100


def test_adj_close_renames_to_close_without_collision():
    df = pd.DataFrame(
        {
            "Open": [1.0]*5,
            "High": [2.0]*5,
            "Low": [0.5]*5,
            "Close": [1.5]*5,
            "Adj Close": [1.45]*5,
            "Volume": [100]*5,
        },
        index=_idx(),
    )
    out = normalize_ohlcv(df)
    # Both 'close' and 'adj close' → 'close'; first one (Close) wins
    assert list(out.columns) == OHLCV_COLUMNS
    assert out["close"].iloc[0] == 1.5


def test_empty_frame_returns_canonical_shape():
    out = normalize_ohlcv(pd.DataFrame())
    assert list(out.columns) == OHLCV_COLUMNS
    assert out.empty


def test_incoherent_high_low_is_clamped_not_rejected():
    """A wick that fails to enclose the body is a vendor glitch, not a reason
    to discard the ticker's whole frame.

    The nightly `marketdata verify` gate counts these, and 39 of them came in
    on a single network delta — enough to abort the run every night.
    """
    df = pd.DataFrame(
        {
            "Open": [10.0, 10.0, 10.0],
            # row 0: high below the body; row 1: fine; row 2: low above the body
            "High": [10.5, 12.0, 12.0],
            "Low": [9.0, 9.0, 10.5],
            "Close": [11.0, 11.0, 11.0],
            "Volume": [100, 100, 100],
        },
        index=_idx(3),
    )
    out = normalize_ohlcv(df)
    assert len(out) == 3, "no bar may be dropped"
    assert out["high"].iloc[0] == 11.0, "high raised to enclose the body"
    assert out["low"].iloc[0] == 9.0, "an already-valid low is untouched"
    assert out["high"].iloc[1] == 12.0 and out["low"].iloc[1] == 9.0, "valid bar unchanged"
    assert out["low"].iloc[2] == 10.0, "low lowered to undercut the body"
    body_high = out[["open", "close"]].max(axis=1)
    body_low = out[["open", "close"]].min(axis=1)
    assert (out["high"] >= body_high).all() and (out["low"] <= body_low).all()


def test_bar_without_a_close_is_dropped():
    """yfinance's bulk path only drops all-NaN rows, so a partially returned
    batch yields bars with a real open/high/low and no close.

    2166 of the 2852 bars written for 2026-07-24 looked like this, and
    `close <= 0` never catches them because that predicate is false for NULL.
    """
    df = pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [12.0, 12.0],
            "Low": [9.0, 9.0],
            "Close": [11.0, float("nan")],
            "Volume": [100, 100],
        },
        index=_idx(2),
    )
    out = normalize_ohlcv(df)
    assert len(out) == 1
    assert out["close"].iloc[0] == 11.0
    assert out.index[0] == _idx(2)[0]


def test_frame_of_only_closeless_bars_returns_empty_not_garbage():
    df = pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [12.0, 12.0],
            "Low": [9.0, 9.0],
            "Close": [float("nan"), float("nan")],
            "Volume": [100, 100],
        },
        index=_idx(2),
    )
    out = normalize_ohlcv(df)
    assert out.empty
    assert list(out.columns) == OHLCV_COLUMNS


def test_non_positive_low_is_rebuilt_from_the_body():
    """SPRC 2021-09-29 carried low=0.0 against a ~24570 body — a vendor
    artefact, not a trade at zero. The coherence clamp alone misses it: 0 is
    below the body, so it passes `low <= min(open, close)`.
    """
    df = pd.DataFrame(
        {"Open": [24570.0], "High": [26535.6], "Low": [0.0], "Close": [26535.6], "Volume": [1]},
        index=_idx(1),
    )
    out = normalize_ohlcv(df)
    assert len(out) == 1
    assert out["low"].iloc[0] == 24570.0
    assert out["high"].iloc[0] == 26535.6


def test_non_positive_close_drops_the_bar():
    df = pd.DataFrame(
        {
            "Open": [10.0, 10.0],
            "High": [12.0, 12.0],
            "Low": [9.0, 9.0],
            "Close": [11.0, 0.0],
            "Volume": [100, 100],
        },
        index=_idx(2),
    )
    out = normalize_ohlcv(df)
    assert len(out) == 1
    assert out["close"].iloc[0] == 11.0
