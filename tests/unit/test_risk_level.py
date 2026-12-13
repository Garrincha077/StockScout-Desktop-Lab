"""One definition of "risky", and one flag per cause.

Two defects motivate this module and each has a test here.

**`Flag.severity` cannot carry the meaning.** It looks like the natural filter,
but 1,245 of a real run's flags are `warning` and almost all are ordinary
commentary - `glb:extended_*` 291, `stage4_short_context_not_standalone` 333.
`severity` defaults to `"warning"` in the model, so it marks "not silent", not
"risky", and filtering the screen on it would hide half the screen.

**Seven detectors were restating one verdict.** Every setup reads the same
`detect_m_and_a_from_price` result, and each used to add its own
`<setup>:m_and_a_medium` flag - 528 duplicates in one run, so a single cause
looked like seven.
"""
from __future__ import annotations

from stock_scout.config.schema import ScoringConfig
from stock_scout.scoring.models import Flag
from stock_scout.scoring.risk import (
    ELEVATED,
    EXCLUDED,
    NONE,
    assess,
    is_hidden_by_default,
)
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.base import SetupResult


def _codes(reasons):
    return [r["code"] for r in reasons]


def test_a_clean_candidate_is_not_risky():
    assert assess([]) == (NONE, [])
    assert not is_hidden_by_default(NONE)


def test_ordinary_warnings_are_commentary_and_not_risk():
    """The reason this is not `Flag.severity`.

    Every code here ships with severity `warning` on real runs, and every one is
    a note about the setup rather than a hazard.
    """
    noisy = [
        Flag(code="glb:extended_from_pivot"),
        Flag(code="stage4_short_context_not_standalone"),
        Flag(code="focus_downweight:broad_guppy"),
        Flag(code="data_fallback_used"),
    ]
    level, reasons = assess(noisy)
    assert level == NONE
    assert reasons == []


def test_a_pinned_price_is_elevated_and_a_confirmed_deal_is_excluded():
    level, reasons = assess([Flag(code="m_and_a_medium_confidence")])
    assert level == ELEVATED
    assert is_hidden_by_default(level)
    assert _codes(reasons) == ["m_and_a_medium_confidence"]

    level, reasons = assess([Flag(code="m_and_a_high_confidence")])
    assert level == EXCLUDED
    assert is_hidden_by_default(level)

    # Reasons survive exclusion on purpose: the point of keeping excluded rows
    # reachable is being able to see why, not to trust that it deserved it.
    assert _codes(reasons) == ["m_and_a_high_confidence"]


def test_excluded_outranks_elevated_whichever_order_they_arrive_in():
    both = [Flag(code="m_and_a_medium_confidence"), Flag(code="m_and_a_high_confidence")]
    assert assess(both)[0] == EXCLUDED
    assert assess(list(reversed(both)))[0] == EXCLUDED


def test_a_measured_value_after_the_colon_still_matches():
    """`high_adr` arrives as `high_adr:12.4%`, so it needs the prefix rule."""
    level, reasons = assess([Flag(code="high_adr:12.4%")])
    assert level == ELEVATED
    assert _codes(reasons) == ["high_adr:12.4%"]

    # And the prefix must not be a substring free-for-all.
    assert assess([Flag(code="high_adr_context_only")])[0] == NONE


def test_one_cause_gives_one_reason():
    repeated = [Flag(code="m_and_a_medium_confidence")] * 7
    level, reasons = assess(repeated)
    assert level == ELEVATED
    assert len(reasons) == 1


def _scorer_features():
    return {
        "as_of": "2026-07-28",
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
    }


def _noisy_setups():
    return [
        SetupResult(setup_name=name, triggered=True, score=70.0,
                    warning_flags=["m_and_a_medium"])
        for name in ("glb", "minervini", "accumulation_base",
                     "ema_stack_launch", "tight_breakout")
    ]


def test_per_setup_m_and_a_warnings_do_not_become_flags():
    """The 528-duplicate defect, pinned end to end.

    Six detectors each ran their own price check and restated the answer as a
    top-level flag, so one cause looked like six - 16.5% of every flag in the
    run of 2026-07-28.
    """
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score("AAA", _scorer_features(), _noisy_setups(),
                        provider_used="yfinance")

    assert not [f.code for f in cand.flags if f.code.endswith(":m_and_a_medium")]
    # The per-setup detail is not lost, only moved to where it belongs.
    assert cand.setups["glb"].warning_flags == ["m_and_a_medium"]


def test_a_detector_warning_never_overrides_the_central_verdict():
    """The detectors' M&A read is deliberately not allowed to escalate.

    They call `detect_m_and_a_from_price` without `spy_returns`, and the pin
    drops its correlation condition when the benchmark is missing - so their
    answer is computed with strictly less information than the orchestrator's.
    On 2026-07-28 that gap was 40 candidates: AEE, AVA, CNP, DUK, BCAT, CLM,
    CRF, DSL, ECAT, CIM, DX and friends, all cleared centrally on correlation
    and all flagged by the detectors. Escalating would hide every one.
    """
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score("DUK", _scorer_features(), _noisy_setups(),
                        provider_used="yfinance", m_and_a_confidence="none")

    assert cand.m_and_a_confidence == "none"
    assert "m_and_a_medium_confidence" not in [f.code for f in cand.flags]
    assert cand.risk_level == NONE


def test_the_central_verdict_is_what_reaches_the_candidate():
    scorer = CandidateScorer(ScoringConfig())
    cand = scorer.score("ACA", _scorer_features(), _noisy_setups(),
                        provider_used="yfinance", m_and_a_confidence="medium")

    codes = [f.code for f in cand.flags]
    assert codes.count("m_and_a_medium_confidence") == 1
    assert cand.risk_level == ELEVATED
    assert _codes(cand.risk_reasons) == ["m_and_a_medium_confidence"]
