"""Threshold replay tests for the tight-breakout pilot detector."""
from __future__ import annotations

from stock_scout.config.schema import TightBreakoutSetupConfig
from stock_scout.setups.tight_breakout import classify_tight_breakout_features


def _features() -> dict[str, object]:
    return {
        "history_bars": 120,
        "m_and_a_confidence": "low",
        "m_and_a_signals": [],
        "pivot_level": 100.0,
        "close": 99.0,
        "distance_to_pivot_pct": -1.0,
        "atr10": 1.0,
        "atr50": 2.0,
        "atr10_over_atr50": 0.5,
        "ema10": 98.0,
        "ema20": 97.0,
        "sma50": 96.0,
        "avg_dollar_volume_50d": 20_000_000.0,
        "volume_dryup_score": 60.0,
        "clv5": 0.8,
        "extension_pct": -1.0,
        "extension_atr_multiples": -0.5,
        "bars_since_cross": None,
        "pocket_pivot": False,
        "higher_lows": 0,
    }


def test_tight_breakout_can_be_reclassified_from_cached_features():
    features = _features()
    original = classify_tight_breakout_features(features, TightBreakoutSetupConfig())
    stricter = classify_tight_breakout_features(
        features, TightBreakoutSetupConfig(atr_contraction_ratio=0.45),
    )

    assert original.triggered
    assert original.actionability == "actionable_now"
    assert original.raw_features["pivot_level"] == 100.0
    assert original.trigger_level == 100.0 and original.invalidation_level == 98.5
    assert not stricter.triggered
    assert stricter.actionability_reason == "no_atr_contraction"
    assert stricter.failed_conditions == ["no_atr_contraction(0.50)"]
