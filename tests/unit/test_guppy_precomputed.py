from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.indicators.guppy import (
    LONG_PERIODS,
    SHORT_PERIODS,
    guppy_emas,
    guppy_state,
    guppy_state_at,
)


def _series(n: int = 300, seed: int = 3) -> pd.Series:
    rng = np.random.default_rng(seed)
    steps = rng.normal(0.001, 0.02, n).cumsum()
    return pd.Series(50 * np.exp(steps), index=pd.bdate_range("2020-01-01", periods=n))


@pytest.mark.parametrize("idx", [80, 120, 199, 250, -1])
def test_precomputed_state_equals_prefix_recomputation(idx):
    """The whole speedup rests on this equality.

    `ema` uses ewm(adjust=False), which is causal, so a full-series EMA read at
    bar i is the same number as an EMA computed over close[:i+1] and read at its
    last bar. If that ever stops holding, ema_stack_launch silently changes what
    it detects — so it is pinned rather than assumed.
    """
    close = _series()
    emas = guppy_emas(close)
    pos = idx if idx >= 0 else len(close) + idx

    fast = guppy_state_at(emas, close, idx)
    slow = guppy_state(close.iloc[: pos + 1])

    assert fast["state"] == slow["state"]
    assert fast["rlc"] == slow["rlc"]
    assert fast["short_rising"] == slow["short_rising"]
    assert fast["long_rising"] == slow["long_rising"]
    assert fast["spread_pct"] == pytest.approx(slow["spread_pct"])


def test_guppy_emas_covers_the_whole_stack():
    close = _series(120)
    emas = guppy_emas(close)
    assert list(emas.columns) == [f"ema{p}" for p in (*SHORT_PERIODS, *LONG_PERIODS)]
    assert len(emas) == len(close)


def test_state_at_out_of_range_is_unknown_not_a_crash():
    close = _series(120)
    emas = guppy_emas(close)
    assert guppy_state_at(emas, close, 999)["state"] == "unknown"
    assert guppy_state_at(emas, close, -999)["state"] == "unknown"


def test_short_history_yields_unknown_rather_than_a_partial_stack():
    """Fewer bars than the longest EMA means the stack cannot be judged."""
    close = _series(40)
    assert guppy_state(close)["state"] == "unknown"
    assert guppy_state_at(guppy_emas(close), close, -1)["state"] == "unknown"


def test_empty_series_is_handled():
    empty = pd.Series(dtype=float)
    assert guppy_state(empty)["state"] == "unknown"
