from __future__ import annotations

import pytest

from api.main import _row_from_candidate


def test_trade_plan_survives_the_api_response_model():
    payload = _row_from_candidate(
        {
            "ticker": "READY",
            "price": 100.5,
            "atr20": 2.0,
            "primary_setup": "glb",
            "trade_plan": {
                "status": "entry_ready",
                "reason_codes": ["entry_ready"],
                "trigger_state": "fresh",
                "trigger_reference_level": 100.0,
                "entry_reference_level": 100.5,
                "structural_invalidation_level": 92.0,
                "entry_risk_pct": 8.46,
                "extension_atr": 0.25,
                "tactical_stop_level": 92.0,
                "tactical_risk_pct": 8.46,
                "source": "primary_detector",
                "version": 1,
            },
        }
    ).model_dump()

    assert payload["trade_plan"]["status"] == "entry_ready"
    assert payload["trade_plan"]["tactical_stop_level"] == pytest.approx(92.0)
    assert payload["trade_plan"]["structural_invalidation_level"] == pytest.approx(
        92.0
    )
    assert payload["trade_status"] == "entry_ready"
    assert payload["extension_atr"] == pytest.approx(0.25)
    assert payload["distance_to_trigger_pct"] == pytest.approx(0.5)
    assert payload["distance_to_trigger_atr"] == pytest.approx(0.25)


def test_api_derives_a_trade_plan_for_an_old_report_without_rewriting_it():
    old_candidate = {
        "ticker": "OLD",
        "price": 95.0,
        "atr20": 2.0,
        "primary_setup": "glb",
        "trigger_level": 97.0,
        "invalidation_level": 71.25,
        "alert_suggestions": ["price_crosses_97.00", "close_below_71.25"],
        "setups": {
            "glb": {
                "trigger_level": 100.0,
                "invalidation_level": 92.0,
            }
        },
    }

    payload = _row_from_candidate(old_candidate).model_dump()

    assert "trade_plan" not in old_candidate
    assert payload["trade_plan"]["status"] == "trigger_pending"
    assert payload["trade_plan"]["source"] == "legacy_primary_setup"
    assert payload["trade_plan"]["trigger_reference_level"] == pytest.approx(100.0)
    assert payload["trade_plan"]["structural_invalidation_level"] == pytest.approx(
        92.0
    )
    assert payload["alert_suggestions"] == [
        "price_crosses_100.00",
        "close_below_92.00",
    ]
    assert payload["trade_status"] == "trigger_pending"
    assert payload["entry_risk_pct"] == pytest.approx(8.0)
    assert payload["distance_to_trigger_pct"] == pytest.approx(-5.0)
    assert payload["distance_to_trigger_atr"] == pytest.approx(-2.5)


def test_api_marks_unrecoverable_old_levels_as_insufficient_instead_of_guessing():
    payload = _row_from_candidate(
        {
            "ticker": "UNKNOWN",
            "price": 100.0,
            "atr20": 2.0,
            "trigger_level": 101.0,
            "invalidation_level": 75.0,
            "alert_suggestions": ["close_below_75.00"],
        }
    ).model_dump()

    assert payload["trade_plan"]["status"] == "insufficient_data"
    assert payload["trade_plan"]["trigger_reference_level"] is None
    assert payload["trade_plan"]["structural_invalidation_level"] is None
    assert payload["alert_suggestions"] == []
