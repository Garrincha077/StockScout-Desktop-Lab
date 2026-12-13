from __future__ import annotations

import json

from stock_scout.config.schema import AIRankerConfig
from stock_scout.ranker.base import candidates_to_ranker_input, extract_json, parse_response
from stock_scout.scoring.models import Candidate, SetupSummary


def test_extract_json_no_fence():
    text = '{"ranked": []}'
    assert extract_json(text) == '{"ranked": []}'


def test_extract_json_with_fence():
    text = '```json\n{"ranked": [{"ticker":"X","setup_type":"GLB","overall_rank":1,"score":80,"ideal_entry_style":"breakout","confidence_level":"high","short_comment":"ok"}]}\n```'
    out = extract_json(text)
    data = json.loads(out)
    assert data["ranked"][0]["ticker"] == "X"


def test_parse_response_valid():
    raw = json.dumps(
        {
            "ranked": [
                {
                    "ticker": "AAA",
                    "setup_type": "Minervini",
                    "overall_rank": 1,
                    "score": 85.0,
                    "bullish_factors": ["trend"],
                    "warning_factors": [],
                    "ideal_entry_style": "anticipation",
                    "confidence_level": "high",
                    "short_comment": "Looks good",
                }
            ]
        }
    )
    ranked, err = parse_response(raw)
    assert err is None
    assert ranked is not None
    assert ranked[0].ticker == "AAA"
    assert ranked[0].overall_rank == 1


def test_parse_response_new_advisor_fields_and_avoid_verdict():
    raw = json.dumps(
        {
            "ranked": [
                {
                    "ticker": "AAA",
                    "setup_type": "Mixed",
                    "overall_rank": None,
                    "score": 44.0,
                    "verdict": "avoid",
                    "bullish_factors": [],
                    "warning_factors": ["no clear pivot"],
                    "ideal_entry_style": "avoid_for_now",
                    "confidence_level": "medium",
                    "short_comment": "Research only; no clean entry.",
                    "institutional_read": None,
                    "confirmation_signal": "Needs a close above pivot on volume.",
                    "thesis_breaker": "Breaks base support.",
                    "false_positive_check": {
                        "m_and_a_clues": False,
                        "stale_data_clues": False,
                        "low_liquidity_tightness": False,
                        "no_clear_pivot": True,
                        "notes": "pivot ambiguous",
                    },
                    "pivot_clarity": "ambiguous",
                    "risk_reward": {"stop_level": None, "first_target": None, "ratio": None},
                }
            ]
        }
    )
    ranked, err = parse_response(raw)
    assert err is None
    assert ranked is not None
    assert ranked[0].verdict == "avoid"
    assert ranked[0].confirmation_signal == "Needs a close above pivot on volume."


def test_parse_response_normalizes_free_model_labels_and_null_checks():
    raw = json.dumps(
        {
            "ranked": [
                {
                    "ticker": "AAA",
                    "setup_type": "Accumulation Base",
                    "overall_rank": None,
                    "score": 50.0,
                    "verdict": "watch",
                    "bullish_factors": ["support volume"],
                    "warning_factors": [],
                    "ideal_entry_style": "anticipation",
                    "confidence_level": "low",
                    "short_comment": "Needs more proof.",
                    "false_positive_check": {
                        "m_and_a_clues": None,
                        "stale_data_clues": None,
                        "low_liquidity_tightness": None,
                        "no_clear_pivot": "ambiguous",
                        "notes": None,
                    },
                    "pivot_clarity": "ambiguous",
                    "risk_reward": {"stop_level": None, "first_target": None, "ratio": None},
                },
                {
                    "ticker": "BBB",
                    "setup_type": "RWB Squeeze Thrust",
                    "overall_rank": 1,
                    "score": 75.0,
                    "verdict": "actionable",
                    "bullish_factors": ["weekly demand"],
                    "warning_factors": [],
                    "ideal_entry_style": "breakout",
                    "confidence_level": "medium",
                    "short_comment": "Fresh RWB thrust.",
                    "false_positive_check": {},
                    "pivot_clarity": "clear",
                    "risk_reward": {"stop_level": None, "first_target": None, "ratio": None},
                },
                {
                    "ticker": "CCC",
                    "setup_type": "EMA Stack Launch",
                    "overall_rank": 2,
                    "score": 72.0,
                    "verdict": "watch",
                    "bullish_factors": ["recent coil"],
                    "warning_factors": [],
                    "ideal_entry_style": "anticipation",
                    "confidence_level": "medium",
                    "short_comment": "Fresh EMA stack ignition.",
                    "false_positive_check": {},
                    "pivot_clarity": "clear",
                    "risk_reward": {"stop_level": None, "first_target": None, "ratio": None},
                },
            ]
        }
    )
    ranked, err = parse_response(raw)
    assert err is None
    assert ranked is not None
    assert ranked[0].setup_type == "Accumulation"
    assert ranked[0].false_positive_check.m_and_a_clues is False
    assert ranked[0].false_positive_check.notes == ""
    assert ranked[1].setup_type == "RWBSqueeze"
    assert ranked[2].setup_type == "EMAStackLaunch"


def test_compact_ranker_input_caps_candidates_and_removes_raw_dump():
    cfg = AIRankerConfig(max_candidates=1, compact_input=True, include_raw_features=False)
    candidate = Candidate(
        ticker="AAA",
        as_of="2026-05-22",
        score=88.0,
        focus_score=91.0,
        actionability="near_actionable",
        rs_rating=93.0,
        accumulation_score=72.0,
        accumulation_phase="tightening",
        institutional_footprint_score=78.0,
        support_volume_events=4,
        dryup_after_accumulation=True,
        long_base_score=76.0,
        long_base_phase="compression",
        demand_spike_count=3,
        low_volume_pullback_count=4,
        demand_supply_ratio=1.8,
        dryup_near_pivot=True,
        weekly_base_length_bars=44,
        monthly_base_length_bars=0,
        support_hold_after_demand=True,
        guppy_compression_state="compression_short_rising",
        rs_turning_up=True,
        rwb_squeeze_score=82.0,
        rwb_squeeze_phase="thrusting",
        weekly_rwb_state="compression",
        weekly_rwb_band_width_pct=5.4,
        weekly_short_group_width_pct=2.1,
        weekly_long_group_width_pct=3.8,
        weekly_rwb_spread_pct=1.4,
        weekly_30w_slope_pct=0.3,
        price_above_rwb_band=True,
        rwb_thrust_rel_volume=1.9,
        rwb_thrust_close_location=0.73,
        prior_rwb_thrust_attempts=2,
        weekly_trendline_breakout=False,
        rwb_extension_above_band_pct=7.5,
        launch_30w_slope_pct=0.9,
        launch_30w_slope_state="upward",
        ema_stack_launch_score=84.0,
        ema_stack_phase="stack_thrust",
        recent_coil_date="2026-04-17",
        recent_coil_bars_ago=3,
        recent_coil_score=78.0,
        long_ema_compression_score=82.0,
        short_ema_compression_score=90.0,
        ema_stack_relationship_score=76.0,
        ema_stack_thrust_score=88.0,
        prior_pressure_score=67.0,
        weekly_stack_width_pct=6.2,
        weekly_short_ema_width_pct=1.8,
        weekly_long_ema_width_pct=5.4,
        current_thrust_rel_volume=2.1,
        current_thrust_close_location=0.78,
        price_above_stack_top=True,
        prior_stack_thrust_attempts=2,
        extension_above_stack_pct=12.0,
        setups={
            "guppy": SetupSummary(
                setup_name="guppy",
                triggered=True,
                sub_state="rwb_cross_fresh",
                score=86.0,
                reasons=["guppy_rwb_cross_3_bars_ago"],
                raw_features={
                    "guppy_state": "rwb",
                    "bars_since_guppy_rwb_cross": 3,
                    "huge_unused_vector": list(range(50)),
                },
            ),
            "long_base_launch": SetupSummary(
                setup_name="long_base_launch",
                triggered=True,
                sub_state="compression",
                score=76.0,
                reasons=["demand_spikes=3"],
                raw_features={
                    "long_base_score": 76.0,
                    "long_base_phase": "compression",
                    "demand_spike_count": 3,
                    "low_volume_pullback_count": 4,
                    "demand_supply_ratio": 1.8,
                    "unused_series": list(range(20)),
                },
            ),
            "rwb_squeeze_thrust": SetupSummary(
                setup_name="rwb_squeeze_thrust",
                triggered=True,
                sub_state="thrusting",
                score=82.0,
                reasons=["phase=thrusting"],
                raw_features={
                    "rwb_squeeze_score": 82.0,
                    "rwb_squeeze_phase": "thrusting",
                    "weekly_rwb_band_width_pct": 5.4,
                    "weekly_30w_slope_pct": 0.3,
                    "rwb_thrust_rel_volume": 1.9,
                    "prior_rwb_thrust_attempts": 2,
                    "large_unused_array": list(range(20)),
                },
            ),
            "ema_stack_launch": SetupSummary(
                setup_name="ema_stack_launch",
                triggered=True,
                sub_state="stack_thrust",
                score=84.0,
                reasons=["phase=stack_thrust"],
                raw_features={
                    "ema_stack_launch_score": 84.0,
                    "ema_stack_phase": "stack_thrust",
                    "recent_coil_bars_ago": 3,
                    "weekly_stack_width_pct": 6.2,
                    "weekly_30w_slope_pct": 0.9,
                    "current_thrust_rel_volume": 2.1,
                    "large_unused_array": list(range(20)),
                },
            ),
        },
    )
    extra = Candidate(ticker="BBB", as_of="2026-05-22", score=10.0)
    payload = candidates_to_ranker_input(
        [candidate, extra],
        cfg,
        as_of="2026-05-22",
        primary_provider="yfinance",
        secondary_provider=None,
        universe_size=2,
    )

    assert payload.candidates_count == 1
    row = payload.candidates[0]
    assert row.ticker == "AAA"
    assert row.focus_score == 91.0
    assert row.accumulation_phase == "tightening"
    assert row.long_base_phase == "compression"
    assert row.demand_spike_count == 3
    assert row.rwb_squeeze_phase == "thrusting"
    assert row.rwb_thrust_rel_volume == 1.9
    assert row.ema_stack_phase == "stack_thrust"
    assert row.current_thrust_rel_volume == 2.1
    assert row.launch_30w_slope_pct == 0.9
    assert row.launch_30w_slope_state == "upward"
    guppy = row.setups["guppy"]
    assert "features" in guppy
    assert guppy["features"]["bars_since_guppy_rwb_cross"] == 3
    assert "raw_features" not in guppy
    assert "huge_unused_vector" not in guppy["features"]
    long_base = row.setups["long_base_launch"]
    assert long_base["features"]["demand_spike_count"] == 3
    assert "unused_series" not in long_base["features"]
    rwb = row.setups["rwb_squeeze_thrust"]
    assert rwb["features"]["weekly_rwb_band_width_pct"] == 5.4
    assert rwb["features"]["weekly_30w_slope_pct"] == 0.3
    assert "large_unused_array" not in rwb["features"]
    ema_stack = row.setups["ema_stack_launch"]
    assert ema_stack["features"]["weekly_stack_width_pct"] == 6.2
    assert ema_stack["features"]["weekly_30w_slope_pct"] == 0.9
    assert "large_unused_array" not in ema_stack["features"]


def test_parse_response_invalid_json():
    ranked, err = parse_response("not json")
    assert ranked is None
    assert err is not None


def test_parse_response_tolerates_free_model_json_variants():
    raw = """
    [
      {
        "ticker": "AAA",
        "setup_type": "ema stack launch",
        "overall_rank": 1,
        "score": 82,
        "verdict": "actionable now",
        "bullish_factors": ["tight stack"],
        "warning_factors": [],
        "ideal_entry_style": "buy breakout",
        "confidence_level": "strong",
        "short_comment": "Clean thrust.",
        "false_positive_check": {},
        "pivot_clarity": "clear",
        "risk_reward": {"stop_level": null, "first_target": null, "ratio": null},
      }
    ]
    """

    ranked, err = parse_response(raw)

    assert err is None
    assert ranked is not None
    assert ranked[0].setup_type == "EMAStackLaunch"
    assert ranked[0].verdict == "actionable"
    assert ranked[0].ideal_entry_style == "breakout"
    assert ranked[0].confidence_level == "high"
