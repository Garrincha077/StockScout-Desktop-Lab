from __future__ import annotations

from api.main import StageRow, _row_from_candidate


def test_stage_row_preserves_stage_analysis_fields():
    row = StageRow(
        ticker="AAA",
        stage=2,
        substage="2A_fresh_breakout",
        stage_quality_score=91.0,
        stage_trade_bias="long",
        stage_range_state="breaking_out",
        support_zone_low=90.0,
        resistance_zone_high=105.0,
        range_age_weeks=40,
        range_260w_pos=0.82,
        range_520w_pos=0.44,
        long_term_context="secular_recovery",
        secular_recovery_score=76.0,
        near_secular_resistance=True,
        long_term_drawdown_pct=72.0,
        breakout_volume_ratio=2.4,
        short_quality_score=0.0,
        structure_notes=["breaking_out:40w_range", "2A_fresh_breakout"],
    )

    payload = row.model_dump()

    assert payload["stage_quality_score"] == 91.0
    assert payload["stage_trade_bias"] == "long"
    assert payload["stage_range_state"] == "breaking_out"
    assert payload["support_zone_low"] == 90.0
    assert payload["resistance_zone_high"] == 105.0
    assert payload["range_age_weeks"] == 40
    assert payload["range_260w_pos"] == 0.82
    assert payload["long_term_context"] == "secular_recovery"
    assert payload["secular_recovery_score"] == 76.0
    assert payload["near_secular_resistance"] is True
    assert payload["long_term_drawdown_pct"] == 72.0
    assert payload["breakout_volume_ratio"] == 2.4
    assert payload["structure_notes"] == ["breaking_out:40w_range", "2A_fresh_breakout"]


def test_candidate_row_preserves_secular_recovery_fields():
    row = _row_from_candidate(
        {
            "ticker": "RNG",
            "score": 61.0,
            "weinstein_stage": 1,
            "weinstein_substage": "1C_pre_breakout",
            "weinstein_stage_origin": "from_decline",
            "weinstein_ext_pct": 31.5,
            "weinstein_resistance_zone_high": 42.0,
            "weinstein_support_zone_low": 28.0,
            "long_term_context": "secular_recovery",
            "secular_recovery_score": 82.0,
            "near_secular_resistance": True,
            "long_term_drawdown_pct": 88.0,
            "volume_ratio_50d": 1.7,
            "alert_suggestions": ["secular_recovery_rvol_thrust"],
        }
    )

    assert row.weinstein_stage == 1
    assert row.weinstein_substage == "1C_pre_breakout"
    assert row.long_term_context == "secular_recovery"
    assert row.secular_recovery_score == 82.0
    assert row.weinstein_resistance_zone_high == 42.0
    assert row.volume_ratio_50d == 1.7
    assert row.alert_suggestions == ["secular_recovery_rvol_thrust"]
