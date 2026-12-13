from __future__ import annotations

from stock_scout.ranker.base import BaseRanker, RankerCallResult, rank_with_fallback
from stock_scout.ranker.cache import RankerCache
from stock_scout.ranker.io_schema import RankedCandidate, RankerInput


def _input(as_of: str = "2026-05-29") -> RankerInput:
    return RankerInput(
        as_of_date=as_of,
        primary_provider="yfinance",
        universe_size=100,
        candidates_count=0,
        candidates=[],
    )


def _ranked(ticker: str = "AAA") -> list[RankedCandidate]:
    return [
        RankedCandidate(
            ticker=ticker,
            setup_type="Minervini",
            score=88.0,
            ideal_entry_style="breakout",
            confidence_level="high",
            short_comment="ok",
        )
    ]


class _CountingRanker(BaseRanker):
    name = "fake"

    def __init__(self):
        self.calls = 0

    def rank(self, ranker_input: RankerInput) -> RankerCallResult:
        self.calls += 1
        return RankerCallResult(
            ranked=_ranked(),
            raw_response="{}",
            parsed_ok=True,
            cost_usd_estimate=0.01,
            model_used="fake/model",
        )


def test_cache_roundtrip(tmp_path):
    cache = RankerCache(tmp_path, enabled=True)
    key = cache.key("fake/model", _input())
    assert cache.get(key) is None
    cache.put(key, _ranked("MSFT"), {"label": "fake/model", "model_used": "fake/model"})
    hit = cache.get(key)
    assert hit is not None
    ranked, meta = hit
    assert ranked[0].ticker == "MSFT" and meta["label"] == "fake/model"


def test_disabled_cache_is_noop(tmp_path):
    cache = RankerCache(tmp_path, enabled=False)
    key = cache.key("fake/model", _input())
    cache.put(key, _ranked(), {})
    assert cache.get(key) is None


def test_rank_with_fallback_uses_cache(tmp_path):
    cache = RankerCache(tmp_path, enabled=True)
    ranker = _CountingRanker()
    chain = [("fake/model", ranker)]

    # First call hits the provider and stores the result.
    r1, label1 = rank_with_fallback(chain, _input(), cache=cache)
    assert r1 is not None and r1.parsed_ok and ranker.calls == 1

    # Second identical call is served from cache — provider not called again.
    r2, label2 = rank_with_fallback(chain, _input(), cache=cache)
    assert ranker.calls == 1  # unchanged
    assert r2 is not None and r2.ranked[0].ticker == r1.ranked[0].ticker
    assert r2.cost_usd_estimate == 0.0  # cached → no new spend

    # A different input (new date) misses the cache and calls the provider.
    rank_with_fallback(chain, _input("2026-05-30"), cache=cache)
    assert ranker.calls == 2
