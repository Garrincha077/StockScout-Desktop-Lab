"""P-0.2 — median-of-providers consensus validation."""
from __future__ import annotations

from datetime import datetime, timezone

from stock_scout.config.schema import ValidationConfig
from stock_scout.data.base import Quote
from stock_scout.scoring.models import Candidate
from stock_scout.validation.cross_check import cross_check_top_n


class _FakeProvider:
    def __init__(self, name: str, price: float | None):
        self.name = name
        self._price = price

    def get_latest_quote(self, ticker: str):
        if self._price is None:
            return None
        return Quote(
            ticker=ticker, price=self._price, volume=1000,
            timestamp=datetime.now(timezone.utc), provider=self.name,
        )


def _cand(ticker: str, price: float) -> Candidate:
    return Candidate(ticker=ticker, as_of="2026-05-22", score=50.0, price=price)


def _cfg() -> ValidationConfig:
    return ValidationConfig(
        enabled=True, top_n_to_validate=10,
        close_tolerance_warning_pct=2.0, close_tolerance_error_pct=5.0,
    )


def test_consensus_clears_single_divergent_feed():
    # Primary 100, one secondary wildly off (130), one extra agrees (100.5).
    # Median of {100,130,100.5}=100.5 → primary deviates 0.5% → OK (not MISMATCH).
    c = _cand("AAA", 100.0)
    rep = cross_check_top_n(
        [c], primary=_FakeProvider("alpaca", 100.0), secondary=_FakeProvider("tiingo", 130.0),
        cfg=_cfg(), extra_providers=[_FakeProvider("twelvedata", 100.5)],
    )
    assert rep.results[0].status == "OK"
    assert c.data_status == "OK"


def test_consensus_flags_true_primary_outlier():
    # Primary 100 but BOTH others say ~108 → median 108 → primary off 7.4% → MISMATCH.
    c = _cand("BBB", 100.0)
    rep = cross_check_top_n(
        [c], primary=_FakeProvider("alpaca", 100.0), secondary=_FakeProvider("tiingo", 108.0),
        cfg=_cfg(), extra_providers=[_FakeProvider("twelvedata", 108.5)],
    )
    assert rep.results[0].status == "MISMATCH"


def test_pairwise_when_no_extras_preserved():
    # No extras → pairwise primary-vs-secondary (old behaviour). 100 vs 103 = 3% → WARNING.
    c = _cand("CCC", 100.0)
    rep = cross_check_top_n(
        [c], primary=_FakeProvider("alpaca", 100.0), secondary=_FakeProvider("tiingo", 103.0),
        cfg=_cfg(),
    )
    assert rep.results[0].status == "WARNING"


def test_insufficient_when_no_other_source():
    c = _cand("DDD", 100.0)
    rep = cross_check_top_n(
        [c], primary=_FakeProvider("alpaca", 100.0), secondary=_FakeProvider("tiingo", None),
        cfg=_cfg(), extra_providers=[_FakeProvider("twelvedata", None)],
    )
    assert rep.results[0].status == "INSUFFICIENT_DATA"
