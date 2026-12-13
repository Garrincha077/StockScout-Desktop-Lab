from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from stock_scout.config.loader import load_config
from stock_scout.config.schema import ScoringWeights, Settings, StageAnalysisConfig


def test_load_config_from_example(tmp_path):
    # Synthesise a minimal valid config
    cfg = {
        "providers": {
            "primary_data_provider": "yfinance",
            "fallback_provider": "csv",
        },
        "prefilter": {
            "min_price": 10.0,
        },
    }
    p = tmp_path / "config.yaml"
    p.write_text(yaml.dump(cfg), encoding="utf-8")
    settings = load_config(p)
    assert isinstance(settings, Settings)
    assert settings.providers.primary_data_provider == "yfinance"
    assert settings.prefilter.min_price == 10.0


def test_load_config_defaults_when_missing():
    """If no config.yaml exists at the default location, defaults should apply."""
    settings = load_config("nonexistent.yaml")
    assert settings.providers.primary_data_provider == "yfinance"
    assert settings.scoring.weights.trend == 0.25


def test_stage_analysis_defaults_valid():
    cfg = StageAnalysisConfig()
    assert cfg.flat_slope_threshold_pct < cfg.flat_near_band_pct


def test_stage_analysis_rejects_flat_band_inversion():
    # The flat-slope band must sit strictly inside the price-near-MA band, or
    # the Stage 1/3 (near, flat) vs Stage 2/4 (extended) routing collapses.
    with pytest.raises(ValueError):
        StageAnalysisConfig(flat_slope_threshold_pct=12.0, flat_near_band_pct=10.0)


def test_scoring_weights_reject_total_over_100_percent():
    with pytest.raises(ValueError):
        ScoringWeights(
            liquidity=0.2,
            trend=0.2,
            relative_strength=0.2,
            setup_quality=0.2,
            tightness=0.2,
            volume_confirmation=0.1,
        )
