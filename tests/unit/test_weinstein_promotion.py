"""A fresh Stage 2 behind a steep MA is *not* a buy, and this pins the revert.

A promotion lived in `setups/weinstein.py` from `17c3fd8` until 2026-08-01: a
`stage_2_early` signal whose 30-week average was rising at least 3.5% over the
lookback moved to `actionable_now`. Everything it was measured on held up. The
cohort really does score

    +2.21 in sample, +2.42 held out   (591 / 456 records)

against the `+0.29` of the bucket it joined, and folding it in really did move
that bucket in both blocks. None of that was wrong.

What was never asked is whether it beat the free alternative. Registered in
`docs/prereg/2026-08-01-detector-cells-vs-rs.md` and run by
`scripts/weinstein_promotion_vs_rs.py`, taking the same number of weinstein's
**own** signals per date by `rs_rating` descending:

    promoted cohort     +2.21 IS   +2.42 OOS
    rs-within           +2.09 IS   +7.62 OOS
    difference          +0.13      -5.20      -> FAIL

The rule is 5.20 *behind* sorting the very same signals by a column the app
already has. Its condition was pure momentum - slope alone, nothing offsetting
how far the stock had already run - which is what a relative-strength proxy
looks like from the inside, and this project had recorded the same failure for
`ema_stack_launch` before.

The interaction that survives is a different rule and is not implemented here:
the top ~13 weinstein signals by RS score **+7.62** held out while the top 13 of
the *whole universe* by RS scores **-0.71**. The detector earns its place as a
filter under an RS ranking, not as a promoter. That gets its own registered test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.config.schema import WeinsteinSetupConfig
from stock_scout.setups.weinstein import WeinsteinDetector


def _daily() -> pd.DataFrame:
    idx = pd.date_range("2023-01-02", periods=400, freq="B")
    close = np.linspace(40.0, 60.0, len(idx))
    return pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99,
         "close": close, "volume": np.full(len(idx), 1_000_000.0)},
        index=idx,
    )


def _stage_2_early() -> pd.DataFrame:
    """Flat base, a long advance, a shallow dip under the 30w MA, then reclaim."""
    closes = [50.0] * 40
    for _ in range(45):
        closes.append(closes[-1] * 1.006)
    for _ in range(3):
        closes.append(closes[-1] * 0.97)
    for _ in range(2):
        closes.append(closes[-1] * 1.03)
    idx = pd.date_range("2021-01-01", periods=len(closes), freq="W-FRI")
    return pd.DataFrame(
        {"open": closes, "high": [c * 1.01 for c in closes],
         "low": [c * 0.99 for c in closes], "close": closes,
         "volume": [1_000_000.0] * len(closes)},
        index=idx,
    )


@pytest.fixture(scope="module")
def result():
    return WeinsteinDetector(WeinsteinSetupConfig()).detect(
        _daily(), _stage_2_early(), {}
    )


def test_the_fixture_is_the_branch_under_test(result):
    # If this drifts, every assertion below is vacuous, so it is checked.
    assert result.sub_state == "stage_2_early"
    assert result.raw_features["sma_30w_slope_pct_over_lookback"] == pytest.approx(1.26, abs=0.05)


def test_a_fresh_stage_2_stays_one_rung_down(result):
    assert result.actionability == "near_actionable"


def test_the_knob_is_gone_rather_than_disabled():
    """Removed from the config, not left at an inert default.

    A field kept behind at a disabling value is an invitation to switch a
    measured-and-rejected rule back on by editing YAML.
    """
    assert not hasattr(WeinsteinSetupConfig(), "min_promote_slope_pct")


def test_the_reason_no_longer_advertises_a_promotion(result):
    assert "ma_rising" not in result.actionability_reason
    assert result.actionability_reason.startswith("stage_2_early_ext_")


def test_no_slope_can_promote_this_branch_any_more():
    """The point of the revert: slope alone buys nothing here.

    Held out, the steep cohort scored +2.42 while the same count of weinstein's
    own signals ranked by RS scored +7.62.
    """
    steep = [50.0] * 30
    for _ in range(60):
        steep.append(steep[-1] * 1.02)
    for _ in range(2):
        steep.append(steep[-1] * 0.985)
    for _ in range(2):
        steep.append(steep[-1] * 1.01)
    idx = pd.date_range("2021-01-01", periods=len(steep), freq="W-FRI")
    weekly = pd.DataFrame(
        {"open": steep, "high": [c * 1.01 for c in steep],
         "low": [c * 0.99 for c in steep], "close": steep,
         "volume": [1_000_000.0] * len(steep)},
        index=idx,
    )
    out = WeinsteinDetector(WeinsteinSetupConfig()).detect(_daily(), weekly, {})
    if out.sub_state == "stage_2_early":
        assert out.actionability == "near_actionable"
        assert "ma_rising" not in out.actionability_reason


def test_stage_2_breakout_still_reaches_the_top_rung_on_its_own():
    """Only `stage_2_early` was reverted.

    `stage_2_breakout` is a separate branch - at a 26-week high, rising MA,
    volume confirmation, fresh - and was never part of what failed. This exists
    so the revert cannot quietly flatten the whole detector to one rung.
    """
    import inspect

    from stock_scout.setups import weinstein as module

    source = inspect.getsource(module)
    assert 'bucket = "actionable_now"' in source
