"""A stage 3 top begins when the 30-week MA flattens. A climbing one is not a top.

Weinstein pp. 36-37: the top starts once the MA "loses its upward slope and
starts to flatten out", and price then tiptoes below and above it. So a clearly
rising MA is never stage 3 - it is a late stage 2 continuation.

`_detect_main_stage` returned stage 3 the moment price sat `inside_range` with
`stage_origin == "from_advance"`, testing the MA slope **not at all**. Measured
on the 2016+ monthly cache (196,859 classifications), that branch held 39,718
records and **28.6 % of them had an MA climbing faster than twice the band that
defines "flat"**:

    slope %/5wk    IS 3m / 6m      OOS 3m / 6m
    <=1.0 (flat)   +0.08 / +0.01   -1.36 / -3.75    <- the real top
    1.0-2.0        +0.01 / -0.19   +0.28 / -0.67
    2.0-3.0        -0.04 / -0.08   +1.13 / +1.55
    3.0-5.0        -0.24 / +0.23   +1.17 / +1.96
    >5.0           -0.92 / +0.11   +4.26 / +5.88

The in-sample block does not support the change - it is flat across every band.
The book does, the user's own stated rule does, and the held-out block does. The
guardrail that decides it is the first row: pulling the climbers out leaves
stage 3 a **cleaner avoid signal**, which is what stage 3 is for.

The cut sits at twice `flat_slope_threshold_pct` rather than at any value read
off that table. That multiple is the boundary already named for a rolling-over
MA, so the "range-first" intent survives: a *slightly* rising MA inside a box is
still allowed to be a top, and only a clearly climbing one is not.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stock_scout.config.schema import StageAnalysisConfig
from stock_scout.pipeline.stage_classifier import classify_stage


def _wk(vals, start: str = "2021-01-08") -> pd.Series:
    idx = pd.date_range(start, periods=len(vals), freq="W-FRI")
    return pd.Series(np.asarray(vals, dtype=float), index=idx)


# The Trade Desk, weekly closes 2016-09-23 .. 2018-11-30, split-adjusted, from
# the store. Synthetic series could not reach this corner: a hand-drawn sine box
# either flattens the MA or is never detected as a range at all, because a real
# advance leaves the pullback lows that become the box. Classified as of
# 2018-11-30 the old code said `3A_early_distribution` on a +12.7 %/5wk MA, and
# the name then returned +28.2 % over the next quarter against its own universe.
TTD_WEEKLY = [
    2.77, 2.92, 2.63, 2.64, 2.75, 2.56, 2.39, 2.54, 2.91, 2.91, 2.62, 2.75, 2.92, 3.02,
    2.77, 2.77, 2.94, 2.93, 3.08, 2.89, 2.90, 3.24, 3.73, 4.46, 4.58, 3.95, 3.60, 3.72,
    3.70, 3.68, 3.60, 3.74, 4.01, 5.19, 5.01, 5.22, 5.70, 5.14, 4.99, 5.42, 5.01, 4.99,
    5.10, 5.23, 5.34, 5.34, 5.44, 4.95, 5.10, 5.37, 5.62, 5.99, 5.98, 6.15, 6.43, 6.65,
    6.36, 6.40, 6.46, 5.10, 5.00, 5.12, 4.80, 4.53, 4.92, 4.62, 4.57, 4.84, 4.91, 4.74,
    5.12, 4.68, 4.28, 4.84, 5.99, 5.69, 5.89, 5.79, 5.33, 4.96, 4.77, 5.23, 5.41, 5.17,
    4.94, 7.56, 8.56, 8.26, 8.66, 8.86, 9.01, 9.21, 9.38, 9.40, 9.41, 9.73, 8.95, 8.69,
    12.79, 12.56, 13.84, 14.19, 14.20, 14.61, 14.19, 15.09, 13.34, 12.31, 12.13, 11.03,
    12.80, 12.26, 12.52, 11.94, 14.24,
]


def test_a_clearly_rising_ma_is_never_a_top():
    """The whole point, on the name that showed it."""
    r = classify_stage(_wk(TTD_WEEKLY, start="2016-09-23"), None, None)
    assert r is not None
    # The setup this is about: a detected box, entered from an advance, on an MA
    # still climbing far faster than "flat".
    assert r["stage_range_state"] == "inside_range"
    assert r["stage_origin"] == "from_advance"
    assert r["ma_direction"] == "rising"
    assert float(r["slope_pct"]) > 2.0 * StageAnalysisConfig().flat_slope_threshold_pct
    # ...and therefore not a top.
    assert r["stage"] == 2


def test_a_flat_ma_after_an_advance_is_still_a_top():
    """The half that must not move: this is what stage 3 is actually for.

    Same shape as `test_rising_30w_inside_established_range_is_stage_3_not_stage_2`
    in the older suite, whose name says "rising" while the MA it builds is flat
    at +0.135 %/5wk. It was passing for the right reason under the wrong label.
    """
    up = np.linspace(50, 100, 40)
    top_range = 100 + np.sin(np.linspace(0, 8 * np.pi, 60)) * 8
    r = classify_stage(_wk(np.concatenate([up, top_range])), None, None)
    assert r is not None
    assert r["ma_direction"] == "flat"
    assert r["stage"] == 3


def test_a_slightly_rising_ma_inside_a_box_may_still_be_a_top():
    """Range-first survives: only a *clearly* climbing MA is disqualified.

    Measured at +0.28 / -0.67 out-of-sample, i.e. neither a top nor an advance,
    so there is no case for moving it and the book leaves it where it is.
    """
    up = np.linspace(50, 200, 80)
    box = 200 + np.sin(np.linspace(0, 6 * np.pi, 24)) * 7
    r = classify_stage(_wk(np.concatenate([up, box])), None, None)
    assert r is not None
    cfg = StageAnalysisConfig()
    slope = float(r["slope_pct"])
    assert cfg.flat_slope_threshold_pct < slope <= 2.0 * cfg.flat_slope_threshold_pct
    assert r["stage_range_state"] == "inside_range"
    assert r["stage"] == 3


def test_the_cut_follows_the_configured_flat_band():
    """No second magic number: widen what counts as flat and the cut moves with it.

    Without this the 2.0 would drift out of step with `flat_slope_threshold_pct`
    the first time anyone tuned the latter, and the rule would quietly stop
    meaning "twice the flat band".
    """
    series = _wk(TTD_WEEKLY, start="2016-09-23")
    # TTD's MA climbs at ~12.7 %/5wk. Call anything under 7 % "flat" and twice
    # that band is 14 %, so the same chart is once again inside the box's reach.
    wide = StageAnalysisConfig(flat_slope_threshold_pct=7.0)
    r = classify_stage(series, None, None, cfg=wide)
    assert r is not None
    assert r["stage"] == 3
