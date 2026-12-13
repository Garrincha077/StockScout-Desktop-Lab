"""`stage_quality_score` measures fit, not desirability, and nothing may rank on it.

Measured 2026-08-01 on `deep_2026`, rank correlation between the field and the
same-date excess **within** a substage, on levels carrying >=100 records in both
blocks:

    1C_pre_breakout          -0.60 IS   -0.66 OOS   (14 levels, 14,169 records)
    2B_healthy_advance       -0.50      -0.18
    3B_confirmed_distribution -0.41     -0.27
    1B_mature_base           -0.36      -0.41       (36 levels, 20,898 records)
    4B_decline               -0.40      -0.40
    2D_advance_consolidation -0.14      +0.49       (flips)
    2C_extended_advance      +0.64      +0.14

Five of seven negative in both blocks. The reading that makes all of it
coherent: the field says how strongly a name exemplifies the stage it was put
in, and exemplifying a bad base more clearly is still a bad base. The classifier
already agrees - `stage_classifier.py:793` divides it by 100 and calls the
result `confidence`.

The scorer's `+4` bonus for stage 1 with `quality >= 65` is the one place this
had teeth, and it is gone. Rules in `docs/prereg/2026-08-01-stage-quality.md`,
run by `scripts/stage_quality_gate.py`: the gate fired on 68% of stage 1 in
sample and 71% held out, all of it 1B and 1C, and the names it picked scored
**-0.83 in sample and -0.68 held out** against the ones it passed over. Every
threshold from 50 to 80 is negative in both blocks and it worsens as the
threshold rises, so it was never a mis-set number.
"""
from __future__ import annotations

import pytest

from stock_scout.config.schema import ScoringConfig
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.base import SetupResult


def _score(*, quality: float | None, substage: str = "1B_mature_base",
           actionability: str = "watch"):
    features = {
        "as_of": "2026-07-31",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "distance_to_52w_high_pct": -20.0,
        "rs_score_3m": 5.0,
        "avg_dollar_volume_50d": 30_000_000,
        "weinstein_stage": 1,
        "weinstein_substage": substage,
        "weinstein_stage_quality_score": quality,
        "accumulation_phase": "tightening",
    }
    setups = [
        SetupResult(setup_name="accumulation_base", triggered=True, score=70.0,
                    actionability=actionability)
    ]
    return CandidateScorer(ScoringConfig()).score(
        "AAA", features, setups, provider_used="yfinance"
    )


def _reasons(candidate) -> list[str]:
    return [r.text for r in candidate.reasons]


@pytest.mark.parametrize("quality", [64.0, 65.0, 80.0, 100.0])
def test_a_high_stage_fit_no_longer_buys_focus_points(quality):
    assert "focus_high_quality_stage1_base_bonus" not in _reasons(_score(quality=quality))


def test_the_gate_leaves_no_trace_at_all():
    # It fired on 343 of 2,097 rows on 2026-07-31 and put 19 of them inside the
    # focus top 50 - ranks 5, 9, 12, 13, 14, 15, 16, 18, 19, 20 among them.
    # A reintroduction under any name should fail here.
    assert not [r for r in _reasons(_score(quality=100.0)) if "high_quality" in r]


def test_crossing_the_old_threshold_changes_nothing():
    below = _score(quality=64.0)
    above = _score(quality=100.0)
    assert above.focus_score == pytest.approx(below.focus_score)


def test_the_field_still_reaches_the_candidate():
    # Removing the bonus is not removing the measurement. The number stays
    # visible - it just stops being an ordering.
    assert _score(quality=77.5).weinstein_stage_quality_score == pytest.approx(77.5)


def test_the_stage_1_recovery_context_bonus_is_untouched():
    # A separate rule on the next branch, resting on the substage rather than on
    # the fit score, and outside what was measured here.
    assert "focus_stage1_recovery_context_bonus" in _reasons(_score(quality=50.0))
