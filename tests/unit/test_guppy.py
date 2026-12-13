from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.indicators.guppy import guppy_bottoming, guppy_state


def _series(vals) -> pd.Series:
    return pd.Series(np.asarray(vals, dtype=float))


def test_rwb_strong_uptrend():
    # Steady, accelerating uptrend → short EMAs above long EMAs (RWB), RLC 6.
    closes = np.linspace(50, 150, 120) ** 1.0
    st = guppy_state(_series(closes))
    assert st["state"] == "RWB"
    assert st["rlc"] == 6
    assert st["short_rising"] is True


def test_bwr_downtrend():
    closes = np.linspace(150, 50, 120)
    st = guppy_state(_series(closes))
    assert st["state"] == "BWR"
    assert st["rlc"] == 0


def test_compression_flat():
    # Flat oscillation around a level → all EMAs hover together, groups intertwine.
    x = np.linspace(0, 6 * np.pi, 160)
    closes = 100 + 2.0 * np.sin(x)
    st = guppy_state(_series(closes))
    assert st["state"] == "compression"


def test_bottoming_after_downtrend():
    # Long decline, then a modest recovery leg → short group turns up while it is
    # still inside / just crossing the long group: bottoming watch should trigger.
    down = np.linspace(150, 80, 120)
    up = np.linspace(80, 92, 12)
    closes = np.concatenate([down, up])
    res = guppy_bottoming(_series(closes))
    assert res["bottoming"] is True
    assert res["rlc"] >= 3


def test_no_bottoming_in_clean_uptrend_is_false_flag():
    # A clean RWB uptrend is NOT a "bottoming" (it's already up).
    closes = np.linspace(50, 150, 120)
    res = guppy_bottoming(_series(closes))
    assert res["bottoming"] is False


def test_unknown_when_insufficient_history():
    st = guppy_state(_series(np.linspace(10, 20, 20)))
    assert st["state"] == "unknown"
