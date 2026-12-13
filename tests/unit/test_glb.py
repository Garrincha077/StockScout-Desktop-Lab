from __future__ import annotations

from stock_scout.config.schema import GLBSetupConfig
from stock_scout.indicators.patterns import find_glb_level
from stock_scout.pipeline.enrich import compute_indicators, latest_features
from stock_scout.setups.glb import GLBDetector


def test_glb_level_found_in_textbook_pattern(textbook_glb_ohlcv):
    glb = find_glb_level(textbook_glb_ohlcv["close"], min_days_without_new_high=63)
    assert glb is not None
    # The synthetic peak is exactly at 100; the level should be close to 100
    assert 99.0 <= glb.level <= 102.0


def test_glb_detector_triggers_on_breakout(textbook_glb_ohlcv, benchmark_close):
    cfg = GLBSetupConfig()
    detector = GLBDetector(cfg)
    # Compute features (no benchmark RS required for GLB)
    enriched = compute_indicators(textbook_glb_ohlcv, benchmark_close=None)
    features = latest_features(enriched)
    result = detector.detect(textbook_glb_ohlcv, df_weekly=None, features=features)
    assert result.triggered, f"GLB should trigger; failed={result.failed_conditions}"
    assert result.sub_state in (
        "pre_breakout",
        "at_pivot",
        "breakout_day",
        "early_breakout",
        "extended",
    )
    assert result.actionability in (
        "actionable_now",
        "near_actionable",
        "watch",
        "extended_too_late",
    )
    assert result.trigger_level is not None
    assert result.invalidation_level is not None


def test_glb_no_level_in_pure_uptrend():
    """A continuously rising series should never establish a GLB."""
    import numpy as np
    import pandas as pd

    dates = pd.date_range(end="2026-05-17", periods=300, freq="B")
    closes = np.linspace(50, 200, 300)
    glb = find_glb_level(pd.Series(closes, index=dates), min_days_without_new_high=63)
    assert glb is None
