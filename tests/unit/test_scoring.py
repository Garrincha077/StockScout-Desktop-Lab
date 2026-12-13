from __future__ import annotations

from stock_scout.config.schema import ScoringConfig
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.base import SetupResult


def _base_features(**overrides):
    features = {
        "as_of": "2026-05-17",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "sma200_rising": True,
        "distance_to_52w_high_pct": -8.0,
        "rs_rating": 82.0,
        "rs_score_3m": 8.0,
        "rs_score_6m": 12.0,
        "avg_dollar_volume_50d": 40_000_000,
        "atr20": 2.0,
        "volume_ratio_50d": 1.4,
        "range_contraction_10_50": 0.65,
    }
    features.update(overrides)
    return features


def test_scoring_is_in_range():
    scorer = CandidateScorer(ScoringConfig())
    features = {
        "as_of": "2026-05-17",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "sma200_rising": True,
        "distance_to_52w_high_pct": -5.0,
        "rs_score_3m": 10.0,
        "rs_score_6m": 15.0,
        "avg_dollar_volume_50d": 30_000_000,
        "atr20": 2.0,
        "volume_ratio_50d": 1.5,
        "range_contraction_10_50": 0.7,
    }
    setups = [
        SetupResult(setup_name="glb", triggered=True, sub_state="breakout-day", score=88.0,
                    trigger_level=100.0, invalidation_level=93.0),
        SetupResult(setup_name="minervini", triggered=True, score=75.0,
                    trigger_level=105.0, invalidation_level=87.0),
    ]
    cand = scorer.score("AAA", features, setups, provider_used="yfinance")
    assert 0.0 <= cand.score <= 100.0
    assert cand.primary_setup == "glb"  # higher setup score wins as primary
    # Score breakdown should be populated
    assert cand.score_breakdown.liquidity > 0
    assert cand.score_breakdown.trend > 0
    assert cand.score_breakdown.setup_quality == 88.0


def test_scoring_no_triggered_setups():
    scorer = CandidateScorer(ScoringConfig())
    features = {
        "as_of": "2026-05-17",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "sma200_rising": True,
        "distance_to_52w_high_pct": -15.0,
        "rs_score_3m": -2.0,
        "rs_score_6m": -5.0,
        "avg_dollar_volume_50d": 8_000_000,
        "atr20": 2.0,
        "volume_ratio_50d": 0.8,
        "range_contraction_10_50": 1.1,
    }
    cand = scorer.score("BBB", features, setups=[], provider_used="yfinance")
    # Setup quality should be 0 if nothing triggers
    assert cand.score_breakdown.setup_quality == 0.0
    assert cand.primary_setup is None


def test_launch_slope_uses_highest_scoring_launch_setup():
    scorer = CandidateScorer(ScoringConfig())
    features = {
        "as_of": "2026-05-17",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "sma200_rising": True,
        "distance_to_52w_high_pct": -10.0,
        "rs_score_3m": 8.0,
        "rs_score_6m": 12.0,
        "avg_dollar_volume_50d": 30_000_000,
        "atr20": 2.0,
        "volume_ratio_50d": 1.2,
        "range_contraction_10_50": 0.8,
    }
    setups = [
        SetupResult(
            setup_name="rwb_squeeze_thrust",
            triggered=True,
            score=75.0,
            raw_features={
                "rwb_squeeze_score": 75.0,
                "rwb_squeeze_phase": "thrusting",
                "weekly_30w_slope_pct": -1.0,
            },
            actionability="near_actionable",
        ),
        SetupResult(
            setup_name="ema_stack_launch",
            triggered=True,
            score=84.0,
            raw_features={
                "ema_stack_launch_score": 84.0,
                "ema_stack_phase": "stack_thrust",
                "weekly_30w_slope_pct": 0.9,
            },
            actionability="actionable_now",
        ),
    ]

    cand = scorer.score("AAA", features, setups, provider_used="yfinance")

    assert cand.launch_30w_slope_pct == 0.9
    assert cand.launch_30w_slope_state == "upward"


def test_stack_thrust_focus_bonus_beats_coil_watch():
    scorer = CandidateScorer(ScoringConfig())
    features = _base_features()

    coil = scorer.score(
        "COIL",
        features,
        [
            SetupResult(
                setup_name="ema_stack_launch",
                triggered=True,
                score=84.0,
                raw_features={
                    "ema_stack_launch_score": 84.0,
                    "ema_stack_phase": "coil_watch",
                    "weekly_30w_slope_pct": 0.8,
                    "extension_above_stack_pct": 2.0,
                },
                actionability="watch",
            )
        ],
        provider_used="yfinance",
    )
    thrust = scorer.score(
        "THRU",
        features,
        [
            SetupResult(
                setup_name="ema_stack_launch",
                triggered=True,
                score=84.0,
                raw_features={
                    "ema_stack_launch_score": 84.0,
                    "ema_stack_phase": "stack_thrust",
                    "weekly_30w_slope_pct": 0.8,
                    "current_thrust_rel_volume": 1.9,
                    "extension_above_stack_pct": 2.0,
                },
                actionability="actionable_now",
            )
        ],
        provider_used="yfinance",
    )

    assert coil.focus_score <= 62.0
    assert thrust.focus_score > coil.focus_score
    assert any(r.text == "focus_ema_stack_stack_thrust_bonus" for r in thrust.reasons)


def test_broad_accumulation_does_not_raise_focus_without_edge_phase():
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score(
        "BASE",
        _base_features(),
        [
            SetupResult(
                setup_name="accumulation_base",
                triggered=True,
                score=88.0,
                raw_features={
                    "accumulation_score": 92.0,
                    "accumulation_phase": "early_base",
                    "institutional_footprint_score": 90.0,
                    "support_volume_events": 4,
                },
                actionability="watch",
            )
        ],
        provider_used="yfinance",
    )

    assert cand.focus_score <= 62.0
    assert any(f.code == "focus_downweight:broad_accumulation_base" for f in cand.flags)


def test_explosive_watch_phases_are_capped_until_confirmed():
    scorer = CandidateScorer(ScoringConfig())
    early = scorer.score(
        "IGNT",
        _base_features(),
        [
            SetupResult(
                setup_name="ema_stack_launch",
                triggered=True,
                score=92.0,
                raw_features={
                    "ema_stack_launch_score": 94.0,
                    "ema_stack_phase": "early_ignition",
                    "weekly_30w_slope_pct": 0.9,
                    "current_thrust_rel_volume": 2.2,
                },
                actionability="near_actionable",
            )
        ],
        provider_used="yfinance",
    )
    rwb = scorer.score(
        "RWBX",
        _base_features(),
        [
            SetupResult(
                setup_name="rwb_squeeze_thrust",
                triggered=True,
                score=92.0,
                raw_features={
                    "rwb_squeeze_score": 94.0,
                    "rwb_squeeze_phase": "thrusting",
                    "weekly_30w_slope_pct": 0.9,
                    "rwb_thrust_rel_volume": 2.1,
                    "rwb_extension_above_band_pct": 4.0,
                },
                actionability="near_actionable",
            )
        ],
        provider_used="yfinance",
    )

    assert early.focus_score <= 78.0
    assert rwb.focus_score <= 78.0
    assert any(f.code == "focus_watch_only:explosive_low_sample" for f in early.flags)
    assert any(f.code == "focus_watch_only:explosive_low_sample" for f in rwb.flags)


def test_stage2_confirmed_breakout_gets_freshness_bonus_and_unconfirmed_is_capped():
    scorer = CandidateScorer(ScoringConfig())
    setup = SetupResult(setup_name="minervini", triggered=True, score=76.0, actionability="near_actionable")

    fresh_confirmed = scorer.score(
        "FRESH",
        _base_features(
            weinstein_stage=2,
            weinstein_substage="2A_fresh_breakout",
            weinstein_volume_confirms=True,
            weinstein_ext_pct=18.0,
            rs_rating=70.0,
        ),
        [setup],
        provider_used="yfinance",
    )
    unconfirmed = scorer.score(
        "UNCONF",
        _base_features(
            weinstein_stage=2,
            weinstein_substage="2A_fresh_breakout",
            weinstein_volume_confirms=False,
            weinstein_ext_pct=18.0,
            rs_rating=70.0,
        ),
        [setup],
        provider_used="yfinance",
    )

    assert fresh_confirmed.focus_score > unconfirmed.focus_score
    assert any(r.text == "focus_stage2_confirmed_breakout_fresh_bonus" for r in fresh_confirmed.reasons)
    assert unconfirmed.focus_score <= 70.0
    assert any(f.code == "stage2_breakout_unconfirmed_volume" for f in unconfirmed.flags)


def test_stage2_confirmed_breakout_extended_gets_smaller_bonus():
    scorer = CandidateScorer(ScoringConfig())
    setup = SetupResult(setup_name="minervini", triggered=True, score=76.0, actionability="near_actionable")

    fresh = scorer.score(
        "FRESH",
        _base_features(
            weinstein_stage=2,
            weinstein_substage="2A_fresh_breakout",
            weinstein_volume_confirms=True,
            weinstein_ext_pct=18.0,
        ),
        [setup],
        provider_used="yfinance",
    )
    extended = scorer.score(
        "EXT",
        _base_features(
            weinstein_stage=2,
            weinstein_substage="2A_fresh_breakout",
            weinstein_volume_confirms=True,
            weinstein_ext_pct=42.0,
        ),
        [setup],
        provider_used="yfinance",
    )

    assert fresh.focus_score > extended.focus_score
    assert any(f.code == "stage2_confirmed_but_extended" for f in extended.flags)


def test_secular_recovery_context_generates_stage_alert_suggestions():
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score(
        "RNG",
        _base_features(
            weinstein_stage=1,
            weinstein_substage="1C_pre_breakout",
            weinstein_stage_origin="from_decline",
            weinstein_stage_quality_score=72.0,
            weinstein_ext_pct=34.0,
            weinstein_resistance_zone_high=42.0,
            weinstein_support_zone_low=28.0,
            long_term_context="secular_recovery",
            secular_recovery_score=86.0,
            near_secular_resistance=True,
            long_term_drawdown_pct=80.0,
        ),
        [
            SetupResult(
                setup_name="weinstein",
                triggered=True,
                score=55.0,
                actionability="watch",
                trigger_level=42.0,
                invalidation_level=28.0,
            )
        ],
        provider_used="yfinance",
    )

    assert cand.long_term_context == "secular_recovery"
    assert cand.secular_recovery_score == 86.0
    assert "stage2_breakout_above_42.00" in cand.alert_suggestions
    assert "range_low_touch_28.00" in cand.alert_suggestions
    assert "secular_recovery_stage2_confirmation" in cand.alert_suggestions
    assert "secular_recovery_rvol_thrust" in cand.alert_suggestions
    assert any(r.text == "focus_secular_recovery_watch_bonus" for r in cand.reasons)


def test_stage4_short_context_caps_long_focus_without_short_bonus():
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score(
        "SHORT",
        _base_features(
            weinstein_stage=4,
            weinstein_substage="4A_fresh_breakdown",
            weinstein_stage_trade_bias="short",
            weinstein_short_quality_score=78.0,
            rs_rating=96.0,
        ),
        [
            SetupResult(
                setup_name="ema_stack_launch",
                triggered=True,
                score=92.0,
                raw_features={
                    "ema_stack_launch_score": 94.0,
                    "ema_stack_phase": "stack_thrust",
                    "weekly_30w_slope_pct": 0.9,
                },
                actionability="actionable_now",
            )
        ],
        provider_used="yfinance",
    )

    assert cand.focus_score <= 58.0
    assert any(f.code == "stage4_short_context_not_standalone" for f in cand.flags)
