"""A stock parked against a deal price is not a tight base, and must not score like one.

When a buyout is agreed, the price stops moving and every tightness measure the
screener owns reads its best possible value. The candidate then rides that to
the top of the ranking while being dead money until the deal closes.

The detector that was supposed to catch this had never fired: 0 of 2,124
candidates on a real screen reached the confidence level that excludes. Each
test here pins one of the reasons why, and each threshold below was read off
measured names rather than chosen:

    pinned   CPRX 0.99% daily range / 88% in band / 0.03 corr with SPY
             TBPH 1.69%             / 85%         / -0.15
    moving   CRNX 3.75%             / 28%         / -0.08   (+118% in 60 days)
    control  6.9% to 12.6%          / 0% to 15%   /  0.12 to 0.57

CRNX is the reason all three conditions must hold together: it is uncorrelated
with the market because it is a biotech that doubled, not because it stopped
trading.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.data.corporate_actions import (
    MADetectorConfig,
    MAFinding,
    _adapt_news_item,
    _company_phrases,
    _has_price_pin,
    combine_signals,
    detect_m_and_a_from_news,
    detect_m_and_a_from_price,
    detect_target_keywords,
    fetch_news_items,
)


def _frame(closes: np.ndarray, day_range_pct: float, volume: float = 1e6) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=len(closes), freq="B")
    half = day_range_pct / 200.0
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes * (1.0 + half),
            "low": closes * (1.0 - half),
            "close": closes,
            "volume": np.full(len(closes), volume),
        },
        index=idx,
    )


def _pinned(n: int = 120, level: float = 50.0) -> pd.DataFrame:
    """Price nailed to a level, wobbling a few cents - a deal-locked chart."""
    rng = np.random.default_rng(7)
    return _frame(level + rng.normal(0, 0.05, n), day_range_pct=0.9)


def _mover(n: int = 120) -> pd.DataFrame:
    """CRNX-shaped: doubling, wide daily ranges, still uncorrelated with SPY."""
    return _frame(np.linspace(20.0, 44.0, n), day_range_pct=3.8)


def _flat_spy(index: pd.DatetimeIndex) -> pd.Series:
    rng = np.random.default_rng(11)
    return pd.Series(rng.normal(0, 0.01, len(index)), index=index)


CFG = MADetectorConfig()


def test_a_parked_price_is_a_pin():
    df = _pinned()
    hit, detail = _has_price_pin(df, CFG, _flat_spy(df.index))
    assert hit
    assert detail["pin_in_band_pct"] >= 80.0
    assert detail["pin_daily_range_pct"] < 2.0


def test_a_stock_that_doubled_is_not_a_pin_however_uncorrelated():
    """The condition that stops correlation convicting a runaway biotech."""
    df = _mover()
    hit, detail = _has_price_pin(df, CFG, _flat_spy(df.index))
    assert not hit
    assert detail["pin_in_band_pct"] < 80.0


def test_a_narrow_band_alone_is_not_enough_when_the_stock_still_tracks_the_market():
    df = _pinned()
    # Same chart, but its wobble now follows SPY exactly - a quiet stock, not a
    # locked one.
    returns = df["close"].pct_change().fillna(0.0)
    hit, _ = _has_price_pin(df, CFG, returns)
    assert not hit


def test_a_missing_benchmark_drops_the_condition_rather_than_the_verdict():
    """An absent reading is not evidence, here as everywhere else in the project."""
    df = _pinned()
    assert _has_price_pin(df, CFG, None)[0]
    assert _has_price_pin(df, CFG, pd.Series(dtype=float))[0]


def test_price_alone_never_reaches_the_level_that_excludes():
    """The ceiling that keeps a utility in the screen.

    Price cannot separate "being acquired" from "dormant", so on its own it may
    warn and never delete.
    """
    df = _pinned()
    finding = detect_m_and_a_from_price(df, ticker="TEST", spy_returns=_flat_spy(df.index))
    assert "price_pin" in finding.price_signals
    assert finding.confidence == "medium"


def test_a_serial_acquirer_is_not_a_target():
    """Half the keyword hits on a real screen were the company doing the buying."""
    items = [{"title": "DigitalBridge Group Inc (DBRG) to Acquire ArcLight"}]
    assert detect_target_keywords(items, "DigitalBridge Group, Inc.", "DBRG") == []

    items = [{"title": "Global Net Lease Buys Modiv In $535 Million All-Stock Deal"}]
    assert detect_target_keywords(items, "Global Net Lease, Inc.", "GNL") == []


def test_the_company_being_bought_is_a_target():
    items = [{"title": "Zymeworks to Acquire Theravance Biopharma in $929 Million Deal"}]
    assert detect_target_keywords(items, "Theravance Biopharma, Inc.", "TBPH")


def test_acquisition_is_its_own_keyword():
    """`acquir` does not match `acquisition` - the word is spelled acquis-.

    A $55bn take-private survived the filter on that alone.
    """
    items = [{"title": "Investors win approval for their $55 billion acquisition of Electronic Arts"}]
    assert detect_target_keywords(items, "Electronic Arts Inc. - Common Stock", "EA")


def test_a_round_up_that_merely_lists_the_company_is_not_news_about_it():
    """Keyword and company have to be near each other, not just in one article."""
    filler = "market commentary " * 30
    items = [{"title": "Sector wrap", "summary": f"Penumbra rose today. {filler} merger volumes hit a record."}]
    assert detect_target_keywords(items, "Penumbra, Inc.", "PEN") == []


def test_a_short_ticker_does_not_match_ordinary_prose():
    """TWO, ON, ALL and friends appear in English constantly.

    Matching the bare symbol let any headline in the feed convict the stock, so
    a one-word company match has to be a name rather than a word.
    """
    assert _company_phrases("Two Harbors Investment Corp") == ["two harbors"]
    assert "two" not in _company_phrases("Two Harbors Investment Corp")
    assert _company_phrases("Arcosa, Inc. Common Stock") == ["arcosa"]


def test_the_nested_provider_shape_is_read():
    """yfinance nests under `content`; reading the flat key found nothing."""
    nested = {"content": {"title": "X agrees to acquire Y", "description": "deal",
                          "displayTime": "2026-07-01T00:00:00Z"}}
    assert _adapt_news_item(nested)["title"] == "X agrees to acquire Y"
    assert detect_m_and_a_from_news([_adapt_news_item(nested)])


def test_a_news_outage_leaves_the_price_verdict_standing():
    """No network in the test environment: the call must return empty, not raise."""
    assert fetch_news_items("DEFINITELY-NOT-A-TICKER-XYZQ") == []
    pinned = MAFinding(ticker="X", confidence="medium", price_signals=["price_pin"])
    assert combine_signals(pinned, []).confidence == "medium"
