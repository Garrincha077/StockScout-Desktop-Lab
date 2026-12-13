from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# Make `src/` importable without installation.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture
def flat_then_rising_ohlcv() -> pd.DataFrame:
    """300-bar synthetic frame: 100 flat at $100, then 200 bars trending up."""
    dates = pd.date_range(end="2026-05-17", periods=300, freq="B")
    closes = np.concatenate([np.full(100, 100.0), np.linspace(100.0, 200.0, 200)])
    df = pd.DataFrame(
        {
            "open": closes,
            "high": closes * 1.01,
            "low": closes * 0.99,
            "close": closes,
            "volume": np.full(300, 1_000_000.0),
        },
        index=dates,
    )
    return df


@pytest.fixture
def textbook_glb_ohlcv() -> pd.DataFrame:
    """Build a fixture where price tops at $100, holds for >3 months without a new high,
    then breaks out on the last bar."""
    dates = pd.date_range(end="2026-05-17", periods=400, freq="B")
    # 100 bars rising to 100
    rise1 = np.linspace(50, 100, 100)
    # Narrowing VCP-style base below 100: three distinct contraction phases
    # that get progressively tighter — a Wish-style textbook GLB also requires
    # the contractions to narrow.
    rng = np.random.default_rng(42)
    # First contraction: wide swings 90..99
    osc_wide = 94 + 6 * np.sin(np.linspace(0, 4 * np.pi, 100)) + rng.normal(0, 0.4, 100)
    # Second contraction: medium swings 94..99
    osc_med = 96 + 3 * np.sin(np.linspace(0, 4 * np.pi, 100)) + rng.normal(0, 0.3, 100)
    # Third (tight) contraction: 97..99 (also touches 100 a few times as resistance test)
    osc_tight = 98 + 1 * np.sin(np.linspace(0, 4 * np.pi, 99)) + rng.normal(0, 0.15, 99)
    # Final bar: breakout above 100
    breakout = np.array([102.0])
    closes = np.concatenate([rise1, osc_wide, osc_med, osc_tight, breakout])
    df = pd.DataFrame(
        {
            "open": closes,
            "high": closes * 1.005,
            "low": closes * 0.995,
            "close": closes,
            "volume": np.full(400, 1_000_000.0),
        },
        index=dates,
    )
    # Bump volume on the final breakout bar for the volume-ratio check
    df.iloc[-1, df.columns.get_loc("volume")] = 2_500_000.0
    return df


@pytest.fixture
def benchmark_close(flat_then_rising_ohlcv) -> pd.Series:
    """A flat-then-rising benchmark — useful to compute RS against the fixture."""
    # Make benchmark rise more slowly so the candidate's RS comes out positive.
    closes = np.concatenate([np.full(100, 100.0), np.linspace(100.0, 130.0, 200)])
    return pd.Series(closes, index=flat_then_rising_ohlcv.index, name="benchmark")
