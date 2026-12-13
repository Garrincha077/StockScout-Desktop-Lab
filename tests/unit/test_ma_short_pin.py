"""A daily range that collapses against its own past is a deal; a quiet stock is not.

`_has_price_pin` needs sixty still bars, so it cannot see a deal until the
announcement has scrolled out of its own window. ACA - an agreed $8.5bn all-cash
takeover - was sitting in the screen at 82.9, third by score, because its sixty
bars still contained the pre-announcement price: in-band 20.0%, ADR-60 2.23. Its
last *twenty* bars had already collapsed to 0.43% from 3.03%.

So `_has_short_pin` reads a shorter window and compares it to the stock's own
earlier range. Both of its conditions are load-bearing, and each test below pins
one of them:

    the ratio alone   fires on 0.91% of all liquid ticker-dates, and 5.60% of
                      them in 2020, where it reads a volatility crush. Its
                      forward dispersion is 23.41 against the universe's 24.0.
    the floor alone   is what utilities defeat - SO 1.79%, O 1.58%, ED 1.87%
                      all sit under a 2.0% bar while their ratios are 1.11,
                      1.03 and 1.01, i.e. no collapse at all.
    together          19 firings at sd 6.34 in sample (universe 22.9), and 32 at
                      sd 8.15 held out (universe 25.8).

Numbers from docs/MEASUREMENTS.md, "The ADR collapse, held out - 2026-07-29".
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.data.corporate_actions import (
    MADetectorConfig,
    _has_short_pin,
    detect_m_and_a_from_price,
)


def _series(day_range_pct: np.ndarray, level: float = 50.0,
            volume: float = 1e6) -> pd.DataFrame:
    """A frame whose per-bar range is dictated, since that is all this rule reads."""
    n = len(day_range_pct)
    idx = pd.date_range("2025-01-01", periods=n, freq="B")
    closes = np.full(n, level)
    half = day_range_pct / 200.0
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes * (1.0 + half),
            "low": closes * (1.0 - half),
            "close": closes,
            "volume": np.full(n, volume),
        },
        index=idx,
    )


def _collapsed(prior_pct: float = 3.0, recent_pct: float = 0.4,
               n: int = 200, **kw) -> pd.DataFrame:
    """ACA-shaped: a normal range for months, then the deal lands and it stops."""
    rng = np.full(n, prior_pct)
    rng[-20:] = recent_pct
    return _series(rng, **kw)


def test_a_collapsed_range_is_a_deal_and_reaches_high_on_price_alone():
    ok, detail = _has_short_pin(_collapsed(), MADetectorConfig())
    assert ok
    assert detail["short_pin_ratio"] < 0.25
    assert detail["short_pin_adr_pct"] < 1.0

    # And it must carry all the way through, because the whole point is that
    # this is the one price test allowed past `medium` without a headline.
    finding = detect_m_and_a_from_price(_collapsed(), ticker="ACA")
    assert finding.confidence == "high"
    assert "short_pin" in finding.price_signals


def test_a_utility_is_quiet_but_never_collapses():
    """The case an absolute ADR threshold gets wrong.

    SO, O and ED all trade under 2% daily range permanently, which is why 27 of
    36 names an absolute test flagged were utilities. Their range against their
    own past is unchanged, so the ratio clears them.
    """
    for adr in (1.79, 1.58, 1.87):
        frame = _series(np.full(200, adr))
        ok, detail = _has_short_pin(frame, MADetectorConfig())
        assert not ok, f"a steady {adr}% range is not a collapse"
        assert 0.9 < detail["short_pin_ratio"] < 1.1


def test_the_floor_and_the_ratio_are_both_required():
    cfg = MADetectorConfig()

    # Collapsed by ratio, but still moving 1.5% a day: a volatility crush, not a
    # deal. This is the 2020 population the 0.50-ratio-alone rule swept in.
    assert not _has_short_pin(_collapsed(prior_pct=9.0, recent_pct=1.5), cfg)[0]

    # Under the floor, but no collapse - it was always this quiet.
    assert not _has_short_pin(_series(np.full(200, 0.5)), cfg)[0]


def test_a_halted_or_empty_tail_is_not_evidence():
    """INHD reported a 20-bar range of 0.00 against 17.18 prior.

    That is the cleanest ratio the arithmetic can produce and it means the stock
    stopped trading, or the bars are wrong. Either way it is not a locked deal,
    and it must not reach `high`.
    """
    cfg = MADetectorConfig()
    assert not _has_short_pin(_collapsed(prior_pct=17.18, recent_pct=0.0), cfg)[0]

    zero_volume = _collapsed()
    zero_volume.iloc[-3, zero_volume.columns.get_loc("volume")] = 0
    assert not _has_short_pin(zero_volume, cfg)[0]


def test_too_little_history_is_declined_rather_than_guessed():
    """The prior window needs 150 bars; a shorter series has no baseline at all."""
    short = _collapsed(n=120)
    ok, detail = _has_short_pin(short, MADetectorConfig())
    assert not ok
    assert detail == {}


def test_the_thresholds_come_from_config():
    """Ratio 0.20 so it clears that condition outright, and the floor decides."""
    frame = _collapsed(prior_pct=6.0, recent_pct=1.2)
    assert _has_short_pin(frame, MADetectorConfig())[1]["short_pin_ratio"] == 0.2
    assert not _has_short_pin(frame, MADetectorConfig())[0]
    loose = MADetectorConfig(short_pin_max_daily_range_pct=2.0)
    assert _has_short_pin(frame, loose)[0]
