from __future__ import annotations

from stock_scout.ranker.ab_compare import compare_results
from stock_scout.ranker.base import RankerCallResult
from stock_scout.ranker.io_schema import RankedCandidate


def _ranked(ticker: str, rank: int, verdict: str = "actionable", score: float = 80.0) -> RankedCandidate:
    return RankedCandidate(
        ticker=ticker,
        setup_type="Minervini",
        overall_rank=rank,
        score=score,
        ideal_entry_style="breakout",
        confidence_level="medium",
        short_comment="x",
        verdict=verdict,  # type: ignore[arg-type]
    )


def _call(model: str, ranked: list[RankedCandidate], cost: float = 0.05) -> RankerCallResult:
    return RankerCallResult(
        ranked=ranked,
        raw_response="{}",
        parsed_ok=True,
        cost_usd_estimate=cost,
        model_used=model,
    )


def test_compare_identical_yields_full_overlap():
    a = _call("model-a", [_ranked("AAPL", 1), _ranked("MSFT", 2), _ranked("NVDA", 3)])
    b = _call("model-b", [_ranked("AAPL", 1), _ranked("MSFT", 2), _ranked("NVDA", 3)])
    rep = compare_results(a, b)
    assert rep.top10_overlap_pct == 100.0
    assert rep.verdict_disagreements == 0


def test_compare_no_overlap():
    a = _call("model-a", [_ranked("AAPL", 1), _ranked("MSFT", 2)])
    b = _call("model-b", [_ranked("NVDA", 1), _ranked("AMD", 2)])
    rep = compare_results(a, b)
    assert rep.top10_overlap_pct == 0.0


def test_reject_override_a_to_b():
    a = _call("model-a", [_ranked("XYZ", 1, verdict="actionable")])
    b = _call("model-b", [_ranked("XYZ", 99, verdict="reject_false_positive")])
    rep = compare_results(a, b)
    assert "XYZ" in rep.reject_overrides_a_to_b


def test_reject_override_b_to_a():
    a = _call("model-a", [_ranked("XYZ", 99, verdict="reject_extended")])
    b = _call("model-b", [_ranked("XYZ", 1, verdict="actionable")])
    rep = compare_results(a, b)
    assert "XYZ" in rep.reject_overrides_b_to_a


def test_verdict_disagreement_counted():
    a = _call("model-a", [_ranked("AAPL", 1, verdict="actionable"), _ranked("MSFT", 2, verdict="actionable")])
    b = _call("model-b", [_ranked("AAPL", 1, verdict="watch"), _ranked("MSFT", 2, verdict="actionable")])
    rep = compare_results(a, b)
    assert rep.verdict_disagreements == 1


def test_markdown_contains_summary():
    a = _call("haiku", [_ranked("AAPL", 1)], cost=0.05)
    b = _call("sonnet", [_ranked("AAPL", 1)], cost=0.20)
    rep = compare_results(a, b)
    md = rep.to_markdown()
    assert "Ranker A/B comparison" in md
    assert "haiku" in md
    assert "sonnet" in md
    assert "Cost delta" in md
