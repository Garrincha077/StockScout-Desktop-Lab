from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import GuppySetupConfig
from stock_scout.setups.guppy import GuppyDetector


def _ohlcv(closes: list[float] | np.ndarray) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=len(closes))
    close = np.array(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": close * 0.995,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": [1_000_000] * len(close),
        },
        index=idx,
    )


def test_guppy_triggers_on_fresh_rwb_cross():
    closes = list(np.linspace(100, 70, 110))
    closes += list(70 + np.sin(np.arange(35)) * 0.7)
    closes += list(np.linspace(70, 82, 15))
    detector = GuppyDetector(GuppySetupConfig())

    result = detector.detect(_ohlcv(closes), features={"rs_score_3m": 6.0})

    assert result.triggered
    assert result.sub_state == "rwb_cross_fresh"
    assert result.raw_features["bars_since_guppy_rwb_cross"] <= 10
    assert result.raw_features["guppy_rlc"] >= 4


def test_guppy_triggers_on_tight_rwb_pullback():
    closes = list(np.linspace(80, 100, 120))
    closes += list(100 + np.sin(np.arange(40)) * 0.5)
    closes += list(np.linspace(100, 104, 15))
    detector = GuppyDetector(GuppySetupConfig())

    result = detector.detect(_ohlcv(closes), features={"rs_score_3m": 2.0})

    assert result.triggered
    assert result.sub_state in {"rwb_tight_pullback", "guppy_tight_transition"}
    assert result.raw_features["guppy_tight"] is True


def test_guppy_rejects_stale_wide_rwb():
    closes = list(np.linspace(100, 70, 90))
    closes += list(np.linspace(70, 95, 35))
    closes += list(np.linspace(95, 105, 15))
    detector = GuppyDetector(GuppySetupConfig())

    result = detector.detect(_ohlcv(closes), features={"rs_score_3m": 8.0})

    assert not result.triggered
    assert "no_fresh_rwb_cross" in result.failed_conditions
    assert "guppy_groups_not_tight" in result.failed_conditions
