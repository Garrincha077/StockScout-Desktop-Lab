from __future__ import annotations

from stock_scout.setups.actionability import (
    ClassificationInput,
    aggregate_actionability,
    classify,
)


def _ok(**overrides) -> ClassificationInput:
    base = ClassificationInput(
        setup_name="minervini",
        triggered=True,
        sub_state="near_pivot",
        extension_pct=-2.0,
        bars_since_breakout=None,
        base_length_bars=40,
        base_depth_pct=15.0,
        n_contractions=3,
        is_wide_and_loose=False,
        volume_dryup_pct=60.0,
        has_clear_pivot=True,
        disqualifiers=None,
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def test_disqualifier_routes_to_excluded():
    inp = _ok(disqualifiers=["m_and_a_high"])
    bucket, reason = classify(inp)
    assert bucket == "excluded"
    assert "m_and_a_high" in reason


def test_not_triggered_routes_to_not_valid():
    inp = _ok(triggered=False)
    bucket, _ = classify(inp)
    assert bucket == "not_valid"


def test_wide_and_loose_routes_to_excluded():
    inp = _ok(is_wide_and_loose=True)
    bucket, _ = classify(inp)
    assert bucket == "excluded"


def test_no_clear_pivot_routes_to_excluded():
    inp = _ok(has_clear_pivot=False)
    bucket, _ = classify(inp)
    assert bucket == "excluded"


def test_deep_base_routes_to_excluded():
    inp = _ok(base_depth_pct=40.0)
    bucket, _ = classify(inp)
    assert bucket == "excluded"


def test_within_actionable_window():
    inp = _ok(extension_pct=-1.0)
    bucket, _ = classify(inp)
    assert bucket == "actionable_now"


def test_near_actionable_window():
    inp = _ok(extension_pct=-4.0)
    bucket, _ = classify(inp)
    assert bucket == "near_actionable"


def test_extended_too_late_pct():
    inp = _ok(extension_pct=12.0)
    bucket, _ = classify(inp)
    assert bucket == "extended_too_late"


def test_extended_too_late_atr():
    inp = _ok(extension_pct=4.0, extension_atr_multiples=6.0)
    bucket, _ = classify(inp)
    assert bucket == "extended_too_late"


def test_stale_breakout_downgrades_to_near():
    inp = _ok(extension_pct=+1.5, bars_since_breakout=4)
    bucket, _ = classify(inp)
    assert bucket == "near_actionable"


def test_very_stale_breakout_downgrades_to_extended():
    inp = _ok(extension_pct=+1.5, bars_since_breakout=8)
    bucket, _ = classify(inp)
    assert bucket == "extended_too_late"


def test_far_below_pivot_routes_to_watch():
    # Low dry-up so the volume-based promotion to "forming" doesn't apply —
    # this exercises the plain far-below-pivot -> watch fallthrough.
    inp = _ok(extension_pct=-15.0, volume_dryup_pct=5.0)
    bucket, _ = classify(inp)
    assert bucket == "watch"


def test_forming_window_approaching_pivot():
    # Between forming_pct_min (-8) and near_pct_min (-5): setup taking shape.
    inp = _ok(extension_pct=-6.5)
    bucket, reason = classify(inp)
    assert bucket == "forming"
    assert "approaching_pivot" in reason


def test_pocket_pivot_promotes_watch_to_forming():
    # Far below pivot would be "watch", but a pocket pivot signals early
    # accumulation -> "forming".
    inp = _ok(extension_pct=-15.0, pocket_pivot=True)
    bucket, reason = classify(inp)
    assert bucket == "forming"
    assert "pocket_pivot" in reason


def test_aggregate_orders_forming_between_near_and_watch():
    assert aggregate_actionability(["watch", "forming"]) == "forming"
    assert aggregate_actionability(["near_actionable", "forming"]) == "near_actionable"


def test_glb_setup_uses_tighter_extension_threshold():
    inp = _ok(setup_name="glb", extension_pct=+6.0)
    bucket, _ = classify(inp)
    # GLB threshold is 5%, so 6% is already extended
    assert bucket == "extended_too_late"


def test_aggregate_picks_most_actionable():
    assert aggregate_actionability(["watch", "actionable_now", "extended_too_late"]) == "actionable_now"
    assert aggregate_actionability(["excluded", "watch"]) == "watch"
    assert aggregate_actionability([]) == "not_valid"
