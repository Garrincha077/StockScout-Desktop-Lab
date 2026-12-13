from __future__ import annotations

from stock_scout.setups.actionability import (
    ActionabilityConfig,
    ClassificationInput,
    classify,
)


def _inp(**kw) -> ClassificationInput:
    base = dict(setup_name="minervini", triggered=True, has_clear_pivot=True)
    base.update(kw)
    return ClassificationInput(**base)


def test_strong_dryup_promotes_watch_to_forming():
    # Far below pivot, no pocket pivot / higher lows -> normally "watch".
    watch, _ = classify(_inp(extension_pct=-20.0, volume_dryup_pct=5.0))
    assert watch == "watch"
    # Same, but a quiet (dried-up) base -> promoted to "forming".
    forming, reason = classify(_inp(extension_pct=-20.0, volume_dryup_pct=60.0))
    assert forming == "forming"
    assert "dryup" in reason


def test_actionable_unaffected_by_dryup_by_default():
    # At pivot, low dry-up, default config (gate off) -> still actionable_now.
    bucket, _ = classify(_inp(extension_pct=0.0, volume_dryup_pct=2.0))
    assert bucket == "actionable_now"


def test_wet_breakout_downgrade_when_gate_enabled():
    cfg = ActionabilityConfig(require_dryup_for_actionable=True, min_dryup_for_actionable=15.0)
    # Fresh breakout from a "wet" base (no dry-up) -> downgraded to near.
    bucket, reason = classify(_inp(extension_pct=0.5, volume_dryup_pct=3.0), cfg=cfg)
    assert bucket == "near_actionable"
    assert "wet_base" in reason
    # Same breakout but the base dried up -> stays actionable_now.
    ok, _ = classify(_inp(extension_pct=0.5, volume_dryup_pct=40.0), cfg=cfg)
    assert ok == "actionable_now"
