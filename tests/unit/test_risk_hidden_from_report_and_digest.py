"""The report and the digest leave flagged names out, and say that they did.

On 2026-07-28 three of the top four by score were agreed takeovers, so both the
markdown report and the Telegram message opened with dead money. The verdict
existed; nothing downstream read it.

Two things are being pinned down here, and the second matters as much as the
first. Flagged names come out of the rankings - and they are *named* on the way
out. A filter that silently shrinks a list is indistinguishable from a screener
that found less, which is how a hidden name becomes a missed one.

`candidates.json` is untouched by any of this. It is written by
`reporting/json_writer.py` and keeps every row with its verdict, so a decision
made tonight can be checked tomorrow.
"""
from __future__ import annotations

import pytest

from stock_scout.notifications.telegram import render_daily_digest
from stock_scout.reporting.markdown import render_markdown_report
from stock_scout.scoring.models import Candidate


def _cand(ticker: str, score: float, risk: str = "none", **kw) -> Candidate:
    return Candidate(
        ticker=ticker,
        as_of=kw.pop("as_of", "2026-07-31"),
        score=score,
        price=100.0,
        actionability=kw.pop("actionability", "actionable_now"),
        primary_setup="minervini",
        risk_level=risk,
        risk_reasons=(
            [{"code": "m_and_a_medium_confidence", "label": "possible M&A"}]
            if risk != "none"
            else []
        ),
        **kw,
    )


@pytest.fixture()
def mixed() -> list[Candidate]:
    # Deliberately the 2026-07-28 shape: the flagged names outscore the clean
    # ones, so anything that ranks by score alone puts them on top.
    return [
        _cand("DEAL1", 90.0, risk="elevated"),
        _cand("DEAL2", 85.0, risk="elevated"),
        _cand("GOOD1", 60.0),
        _cand("GOOD2", 55.0),
    ]


def test_the_report_ranks_only_the_clean_names(mixed):
    md = render_markdown_report(mixed, [], {}, "2026-07-31")
    headline = md.split("## Held back")[0]

    assert "GOOD1" in headline
    assert "DEAL1" not in headline
    assert "DEAL2" not in headline


def test_the_report_names_what_it_held_back(mixed):
    md = render_markdown_report(mixed, [], {}, "2026-07-31")

    assert "## Held back (2)" in md
    held = md.split("## Held back")[1]
    assert "DEAL1" in held and "DEAL2" in held
    assert "possible M&A" in held


def test_the_report_is_unchanged_when_nothing_is_flagged(mixed):
    clean = [c for c in mixed if c.risk_level == "none"]
    md = render_markdown_report(clean, [], {}, "2026-07-31")

    assert "Held back" not in md
    assert "GOOD1" in md


def test_a_run_from_before_the_field_existed_is_not_filtered():
    # risk_level defaults to "none" on the model, so an old run reads as clean
    # rather than as flagged. Hiding everything would be the worse failure.
    old = [_cand("OLD1", 70.0), _cand("OLD2", 65.0)]
    md = render_markdown_report(old, [], {}, "2026-01-02")

    assert "Held back" not in md
    assert "OLD1" in md


def test_the_digest_drops_flagged_names_from_its_picks(mixed):
    digest = render_daily_digest(as_of="2026-07-31", candidates=mixed)
    picks = digest.split("Held back")[0]

    assert "GOOD1" in picks
    assert "DEAL1" not in picks


def test_the_digest_says_how_many_it_held_back_and_which(mixed):
    digest = render_daily_digest(as_of="2026-07-31", candidates=mixed)

    assert "Held back" in digest
    tail = digest.split("Held back")[1]
    assert "2" in tail
    assert "DEAL1" in tail and "DEAL2" in tail


def test_the_digest_carries_no_held_back_line_when_there_is_nothing_to_say():
    clean = [_cand("GOOD1", 60.0), _cand("GOOD2", 55.0)]
    digest = render_daily_digest(as_of="2026-07-31", candidates=clean)

    assert "Held back" not in digest


def test_the_bucket_headings_count_what_is_shown(mixed):
    # The report's own headings have to agree with its own tables. The screen
    # deliberately does the opposite - its bucket counts describe the run and
    # stay whole - because there the user can flip the filter and watch the
    # list change. A file cannot be flipped.
    md = render_markdown_report(mixed, [], {}, "2026-07-31")

    assert "## Actionable now (2)" in md
