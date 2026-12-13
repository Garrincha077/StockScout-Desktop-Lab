from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.data.corporate_actions import (
    MADetectorConfig,
    combine_signals,
    detect_m_and_a_from_news,
    detect_m_and_a_from_price,
)


def _normal_uptrend(n: int = 120, base_price: float = 50.0) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = base_price + np.cumsum(rng.normal(0.05, 0.5, n))
    close = np.maximum(close, 1.0)
    spread = np.abs(rng.normal(0, 0.4, n)) + 0.3
    return pd.DataFrame(
        {
            "open": close + rng.normal(0, 0.2, n),
            "high": close + spread,
            "low": close - spread,
            "close": close,
            "volume": rng.integers(500_000, 2_000_000, n),
        },
        index=idx,
    )


def test_normal_stock_has_no_m_and_a_signal():
    df = _normal_uptrend()
    finding = detect_m_and_a_from_price(df, ticker="ACME")
    assert finding.confidence in ("none", "low")
    assert "gap_then_flat" not in finding.price_signals


def test_gap_then_flat_detected_as_high_confidence():
    df = _normal_uptrend()
    # Insert a +25% gap 30 bars from end, then flat-line the last 20 bars
    deal_price = float(df["close"].iloc[-30]) * 1.25
    df.iloc[-30:, df.columns.get_loc("close")] = deal_price
    # Tighten high/low so daily range is ~0.5% near deal price
    df.iloc[-30:, df.columns.get_loc("high")] = deal_price * 1.005
    df.iloc[-30:, df.columns.get_loc("low")] = deal_price * 0.995
    df.iloc[-30:, df.columns.get_loc("volume")] = 200_000  # post-deal thin volume
    # Actually create the gap on the announcement day
    df.iloc[-30, df.columns.get_loc("close")] = deal_price
    # Ensure prior bar is the pre-gap level
    pre = float(df["close"].iloc[-31])
    assert deal_price / pre > 1.20

    finding = detect_m_and_a_from_price(df, ticker="DEAL")
    assert "gap_then_flat" in finding.price_signals
    assert finding.confidence in ("medium", "high")


def test_range_collapse_alone_is_medium_or_low():
    df = _normal_uptrend(n=130)
    # Squash the last 30 bars into a tight range without any gap
    deal_price = float(df["close"].iloc[-30])
    df.iloc[-30:, df.columns.get_loc("close")] = deal_price
    df.iloc[-30:, df.columns.get_loc("high")] = deal_price * 1.003
    df.iloc[-30:, df.columns.get_loc("low")] = deal_price * 0.997
    df.iloc[-30:, df.columns.get_loc("volume")] = 200_000
    finding = detect_m_and_a_from_price(df, ticker="QUIET")
    # No gap -> not 'high'; range_collapse + flat_cap could give 'medium'
    assert finding.confidence in ("none", "low", "medium")


def test_short_history_returns_none():
    df = _normal_uptrend(n=30)
    finding = detect_m_and_a_from_price(df, ticker="SHORT", cfg=MADetectorConfig(min_bars=80))
    assert finding.confidence == "none"
    assert finding.price_signals == []


def test_news_keyword_extraction():
    items = [
        {"title": "ACME announces definitive agreement to be acquired by BigCo"},
        {"title": "Some unrelated news"},
        {"headline": "Tender offer at $50.00 per share"},
    ]
    kw = detect_m_and_a_from_news(items)
    assert "definitive agreement" in kw
    assert "tender offer" in kw
    assert "to be acquired" in kw


def test_news_empty_returns_empty():
    assert detect_m_and_a_from_news(None) == []
    assert detect_m_and_a_from_news([]) == []


def test_only_a_price_pin_plus_news_reaches_high():
    """`high` is the level that deletes a candidate, so both halves must be strong.

    A loose price signal used to be enough. `gap_then_flat` and `range_collapse`
    fire on any stock that had a 10% day and then a quiet stretch, and pairing
    one of those with a stray keyword excluded healthy names - measured on a
    real screen, roughly half the keyword hits were the company doing the
    acquiring or a market round-up that merely listed it.
    """
    from stock_scout.data.corporate_actions import MAFinding

    loose = MAFinding(ticker="X", confidence="low", price_signals=["range_collapse"])
    assert combine_signals(loose, ["definitive agreement"]).confidence == "medium"

    pinned = MAFinding(ticker="Z", confidence="medium", price_signals=["price_pin"])
    assert combine_signals(pinned, ["definitive agreement"]).confidence == "high"

    # A pin with no deal behind it stays medium: flagged and de-weighted, never
    # dropped. Utilities and mortgage REITs trade like this all year.
    assert combine_signals(pinned, []).confidence == "medium"

    news_only = MAFinding(ticker="Y", confidence="none", price_signals=[])
    assert combine_signals(news_only, ["acquir"]).confidence == "medium"
