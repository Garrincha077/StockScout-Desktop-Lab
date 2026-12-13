"""The risk verdict has to survive the trip through the API.

`response_model=list[CandidateRow]` filters every response down to the fields
declared on that model, and it does so silently. The scorer began writing
`risk_level` on 2026-07-29 and the frontend filter shipped on 2026-07-30, but
the model in between never declared either field - so the control read "no risk
data" on the run of 2026-07-31, which had 40 flagged names in it, and the three
highest-scoring flagged names sat at the top of the screen unmarked.

Nothing raised. Both halves were correct on their own; only the seam was wrong,
and only looking at the running app found it. Hence a test on the seam.
"""
from __future__ import annotations

from api.main import _row_from_candidate


def test_a_flagged_candidate_arrives_flagged():
    payload = _row_from_candidate(
        {
            "ticker": "NUVL",
            "score": 80.5,
            "risk_level": "elevated",
            "risk_reasons": [
                {"code": "m_and_a_medium_confidence", "label": "possible M&A"}
            ],
        }
    ).model_dump()

    assert payload["risk_level"] == "elevated"
    assert payload["risk_reasons"] == [
        {"code": "m_and_a_medium_confidence", "label": "possible M&A"}
    ]


def test_an_excluded_candidate_keeps_its_level():
    payload = _row_from_candidate(
        {"ticker": "ACA", "score": 82.9, "risk_level": "excluded"}
    ).model_dump()

    assert payload["risk_level"] == "excluded"


def test_a_clean_candidate_says_none_rather_than_nothing():
    payload = _row_from_candidate(
        {"ticker": "ATAI", "score": 81.6, "risk_level": "none", "risk_reasons": []}
    ).model_dump()

    assert payload["risk_level"] == "none"
    assert payload["risk_reasons"] == []


def test_a_run_from_before_the_field_existed_reports_absence_not_safety():
    # Runs promoted before 2026-07-29 carry no verdict at all. That has to reach
    # the UI as None, because the control uses exactly this to decide between
    # "this run carries no risk data" and "nothing here is risky" - and the
    # second would be a claim nobody made.
    payload = _row_from_candidate({"ticker": "OLD", "score": 50.0}).model_dump()

    assert payload["risk_level"] is None
    assert payload["risk_reasons"] is None
