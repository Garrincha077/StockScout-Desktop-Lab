from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.pipeline.market_stress import compute_market_stress


def _flat_weekly(level: float = 100.0, n: int = 40) -> pd.Series:
    # A flat series → RSI ~50 (neither overbought nor oversold).
    return pd.Series(np.full(n, level, dtype=float))


def _oversold_weekly(n: int = 40) -> pd.Series:
    # Steady decline → low weekly RSI.
    return pd.Series(np.linspace(200, 100, n))


def test_level_3_systemic_panic_requires_all_three():
    s = compute_market_stress(_oversold_weekly(), vix=45.0, hy_spread=8.5)
    assert s["level"] == 3
    assert s["label"] == "Systemic panic"


def test_level_3_not_triggered_if_one_missing():
    # RSI oversold + VIX extreme but HY benign → not all three → falls to 2.
    s = compute_market_stress(_oversold_weekly(), vix=45.0, hy_spread=3.0)
    assert s["level"] == 2


def test_level_2_two_of_three():
    # VIX 32 + HY 6.5 (two conditions) with calm RSI → level 2.
    s = compute_market_stress(_flat_weekly(), vix=32.0, hy_spread=6.5)
    assert s["level"] == 2


def test_level_1_two_of_three():
    s = compute_market_stress(_flat_weekly(), vix=26.0, hy_spread=4.7)
    assert s["level"] == 1


def test_level_1_single_condition_is_not_enough():
    # Only VIX>=25, nothing else → fewer than 2 conditions → calm.
    s = compute_market_stress(_flat_weekly(), vix=26.0, hy_spread=2.0)
    assert s["level"] == 0


def test_level_0_calm():
    s = compute_market_stress(_flat_weekly(), vix=15.0, hy_spread=3.0)
    assert s["level"] == 0
    assert s["label"] == "Calm"


def test_missing_inputs_degrade_gracefully():
    # No VIX / HY data and calm RSI → level 0, no crash.
    s = compute_market_stress(_flat_weekly(), vix=None, hy_spread=None)
    assert s["level"] == 0
    assert s["vix"] is None and s["hy_spread"] is None
