from __future__ import annotations

from stock_scout.config.schema import PrefilterConfig
from stock_scout.pipeline.prefilter import prefilter


def _base_features():
    return {
        "bars_available": 300,
        "close": 50.0,
        "sma50": 45.0,
        "sma150": 40.0,
        "sma200": 38.0,
        "distance_to_52w_high_pct": -10.0,
        "avg_volume_50d": 1_000_000,
        "avg_dollar_volume_50d": 50_000_000,
        "rs_score_3m": 5.0,
    }


def test_prefilter_passes_when_all_conditions_met():
    cfg = PrefilterConfig()
    result = prefilter(_base_features(), cfg)
    assert result.passed, f"expected pass, failed: {result.failed_conditions}"


def test_prefilter_fails_on_low_price():
    cfg = PrefilterConfig()
    f = _base_features()
    f["close"] = 2.0
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("price" in fc for fc in result.failed_conditions)


def test_prefilter_relaxes_near_sub_5_for_liquid_accumulation():
    cfg = PrefilterConfig()
    f = _base_features()
    f["close"] = 4.25
    f["avg_dollar_volume_50d"] = 25_000_000
    result = prefilter(f, cfg)
    assert result.passed
    assert any("price_relaxed_for_accumulation" in t for t in result.trend_flags)


def test_prefilter_does_not_relax_illiquid_sub_5():
    cfg = PrefilterConfig()
    f = _base_features()
    f["close"] = 4.25
    f["avg_dollar_volume_50d"] = 6_000_000
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("price" in fc for fc in result.failed_conditions)


def test_prefilter_hard_gate_fails_on_too_far_below_52w_high():
    # In legacy "hard" trend mode, far-from-high is a fatal exclusion.
    cfg = PrefilterConfig(trend_gate="hard")
    f = _base_features()
    f["distance_to_52w_high_pct"] = -50.0
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("52w_high" in fc for fc in result.failed_conditions)


def test_prefilter_soft_gate_lets_sub_trend_name_through():
    # Default "soft" mode: a liquid name below SMA150/200 and far from its 52w
    # high (a basing / early Stage-1 candidate) PASSES the prefilter so the
    # detectors get a chance — the trend misses are recorded as flags.
    cfg = PrefilterConfig()  # trend_gate defaults to "soft"
    f = _base_features()
    f["close"] = 39.0          # below sma150 (40) and below... sma200 (38)? 39>38 ok
    f["sma150"] = 42.0
    f["sma200"] = 41.0         # close 39 < 200 → trend miss
    f["distance_to_52w_high_pct"] = -45.0
    f["rs_score_3m"] = -3.0
    result = prefilter(f, cfg)
    assert result.passed, f"soft gate should pass; fails: {result.failed_conditions}"
    assert any("sma200" in t or "sma150" in t for t in result.trend_flags)
    assert any("52w_high" in t for t in result.trend_flags)


def test_prefilter_hard_gate_excludes_same_sub_trend_name():
    cfg = PrefilterConfig(trend_gate="hard")
    f = _base_features()
    f["close"] = 39.0
    f["sma150"] = 42.0
    f["sma200"] = 41.0
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("sma200" in fc for fc in result.failed_conditions)


def test_prefilter_soft_gate_still_hard_fails_on_liquidity():
    # Soft trend gate must NOT relax liquidity/price/history hard gates.
    cfg = PrefilterConfig()
    f = _base_features()
    f["avg_dollar_volume_50d"] = 100_000  # illiquid
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("$vol" in fc for fc in result.failed_conditions)


def test_prefilter_fails_on_insufficient_history():
    cfg = PrefilterConfig()
    f = _base_features()
    f["bars_available"] = 50
    result = prefilter(f, cfg)
    assert not result.passed
    assert any("insufficient_history" in fc for fc in result.failed_conditions)
