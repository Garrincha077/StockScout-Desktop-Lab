"""Tests for the post-pass RS-rating gate (Minervini #8, HighRS percentile)."""
from __future__ import annotations

from stock_scout.config.schema import SetupsConfig
from stock_scout.setups.base import SetupResult
from stock_scout.setups.rs_gate import apply_rs_rating_gate


def _cfg() -> SetupsConfig:
    # Defaults: minervini.min_rs_rating=70, high_rs.min_rs_percentile=70.
    return SetupsConfig()


def _triggered(name: str, bucket: str = "actionable_now", score: float = 90.0) -> SetupResult:
    r = SetupResult(setup_name=name, triggered=True, score=score)
    r.actionability = bucket
    return r


def test_minervini_above_threshold_passes_untouched():
    r = _triggered("minervini", "actionable_now", 90.0)
    apply_rs_rating_gate([r], rs_rating=85.0, cfg=_cfg())
    assert r.triggered is True
    assert r.actionability == "actionable_now"
    assert r.score == 90.0
    assert any("rs_rating>=70" in x for x in r.reasons)


def test_minervini_below_threshold_demoted_to_watch():
    r = _triggered("minervini", "actionable_now", 90.0)
    apply_rs_rating_gate([r], rs_rating=62.9, cfg=_cfg())
    # Stays triggered (watch is valid) but no longer a leader, score capped.
    assert r.triggered is True
    assert r.actionability == "watch"
    assert r.score <= 50.0
    assert any("rs_rating_below_70" in x for x in r.failed_conditions)
    assert "63" in r.actionability_reason  # 62.9 rounds to 63 via :.0f


def test_high_rs_below_threshold_demoted():
    r = _triggered("high_rs", "near_actionable", 80.0)
    apply_rs_rating_gate([r], rs_rating=64.4, cfg=_cfg())
    assert r.actionability == "watch"
    assert r.score <= 50.0


def test_none_rs_rating_does_not_gate():
    r = _triggered("minervini", "actionable_now", 90.0)
    apply_rs_rating_gate([r], rs_rating=None, cfg=_cfg())
    assert r.actionability == "actionable_now"
    assert r.score == 90.0


def test_non_rs_setups_untouched():
    w = _triggered("weinstein", "actionable_now", 88.0)
    g = _triggered("glb", "near_actionable", 70.0)
    apply_rs_rating_gate([w, g], rs_rating=10.0, cfg=_cfg())
    assert w.actionability == "actionable_now" and w.score == 88.0
    assert g.actionability == "near_actionable" and g.score == 70.0


def test_already_watch_stays_watch_but_flagged():
    r = _triggered("minervini", "watch", 45.0)
    apply_rs_rating_gate([r], rs_rating=30.0, cfg=_cfg())
    assert r.actionability == "watch"
    assert r.score <= 45.0
    assert any("rs_rating_below_70" in x for x in r.failed_conditions)


def test_not_triggered_setup_skipped():
    r = SetupResult(setup_name="minervini", triggered=False, score=20.0)
    r.actionability = "not_valid"
    apply_rs_rating_gate([r], rs_rating=30.0, cfg=_cfg())
    assert r.failed_conditions == []  # untouched
