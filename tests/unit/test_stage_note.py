"""The bottom decile has to be visible on the surface the user actually reads.

`1B_mature_base` is the strongest negative reading in the app - **-1.03 in
sample, -2.35 held out, n=19,343** - and until now it did nothing anywhere the
user looks. The report marks it `avoid`; the screen sorts by raw `score`, which
knows nothing about the stage, and on 2026-07-31 that put `STAGE_AVOID` names at
ranks **28, 37 and 79** among 2,097 rows.

Removing them from the ordering was the obvious next move and it was measured
rather than assumed - `scripts/screen_ordering_grid.py`, under the rules in
`docs/prereg/2026-08-01-screen-ordering.md`. Excluding them helps in sample at
every K and **flips to -0.49 held out** at the K the in-sample search picked.
So the ordering is left exactly as it is and the verdict is shown instead, which
needs no fitted number.

The note is derived once, in the scorer, from `focus_blend.stage_note`. Two
copies of that tuple - one in Python, one in TypeScript - is the shape the
`risk.py` consolidation existed to remove, and the API seam below is where the
risk filter shipped inert with both ends correct.
"""
from __future__ import annotations

from api.main import _row_from_candidate
from stock_scout.config.schema import ScoringConfig
from stock_scout.scoring.focus_blend import STAGE_AVOID, STAGE_FAVOURED
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.base import SetupResult


def _score(substage: str | None):
    features = {
        "as_of": "2026-07-31",
        "close": 100.0,
        "sma50": 90.0,
        "sma150": 85.0,
        "sma200": 80.0,
        "distance_to_52w_high_pct": -5.0,
        "rs_score_3m": 10.0,
        "avg_dollar_volume_50d": 30_000_000,
        "weinstein_substage": substage,
    }
    setups = [SetupResult(setup_name="glb", triggered=True, score=70.0)]
    return CandidateScorer(ScoringConfig()).score(
        "AAA", features, setups, provider_used="yfinance"
    )


def test_a_bottom_decile_substage_arrives_marked():
    assert _score("1B_mature_base").stage_note == "avoid"


def test_every_avoided_substage_is_marked():
    for substage in STAGE_AVOID:
        assert _score(substage).stage_note == "avoid", substage


def test_every_favoured_substage_is_marked():
    for substage in STAGE_FAVOURED:
        assert _score(substage).stage_note == "favoured", substage


def test_an_ordinary_substage_carries_no_claim():
    # None, not "" - the UI distinguishes "no verdict" from a verdict, and an
    # empty string would render as a badge with nothing in it.
    assert _score("1C_pre_breakout").stage_note is None
    assert _score(None).stage_note is None


def test_the_note_survives_the_api_response_model():
    # `response_model` drops undeclared fields silently. That is exactly how the
    # risk filter reached production inert on 2026-07-30, with the scorer and
    # the frontend both correct and only the seam wrong.
    payload = _row_from_candidate(
        {"ticker": "SNDX", "score": 68.0,
         "weinstein_substage": "1B_mature_base", "stage_note": "avoid"}
    ).model_dump()

    assert payload["stage_note"] == "avoid"
    assert payload["weinstein_substage"] == "1B_mature_base"


def test_a_run_from_before_the_field_existed_carries_no_verdict():
    payload = _row_from_candidate({"ticker": "OLD", "score": 50.0}).model_dump()
    assert payload["stage_note"] is None


def test_a_run_promoted_before_the_field_existed_still_gets_the_verdict():
    """Absence is not information here, unlike `risk_level`.

    `reports/2026-07-31` has 248 STAGE_AVOID rows and no `stage_note` on any of
    them. The verdict is a pure function of a substage every one of them
    carries, so deriving it costs nothing and showing a blank would hide a fact
    the run already contains.
    """
    payload = _row_from_candidate(
        {"ticker": "SNDX", "score": 68.0, "weinstein_substage": "1B_mature_base"}
    ).model_dump()

    assert payload["stage_note"] == "avoid"


def test_an_old_run_with_an_ordinary_substage_still_claims_nothing():
    payload = _row_from_candidate(
        {"ticker": "AAA", "score": 68.0, "weinstein_substage": "1C_pre_breakout"}
    ).model_dump()

    assert payload["stage_note"] is None
