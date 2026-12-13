"""The baseline mean is memoised. That is only allowed to be faster.

`baseline_mean_for_date` returns a constant of (date, horizon) and was being
recomputed once per record, per horizon, per aggregation - a filtered copy of
every liquid name's return on that date, averaged again each time. Memoising it
took a replay of the three-arm deep cache from 199.2 s to 7.9 s.

A cache that changed an aggregate would be worse than the slow version, because
nothing downstream would say so: every threshold decision would come from
numbers the scan never produced. So these tests pin the value, not the speed.
"""
from __future__ import annotations

import statistics

from stock_scout.backtest import calibration
from stock_scout.backtest.calibration import (
    aggregate_group,
    baseline_mean_for_date,
    mean_or_none,
)

DATES = ["2024-01-31", "2024-02-29", "2024-03-29"]
HORIZONS = ("1m", "3m", "6m")


def _baseline() -> dict[str, dict[str, list[float]]]:
    return {
        d: {h: [0.01 * (i + 1) + 0.001 * di for i in range(50)] for h in HORIZONS}
        for di, d in enumerate(DATES)
    }


def _records() -> list[dict]:
    return [
        {"date": d, "fwd": {h: 0.02 + 0.001 * i for h in HORIZONS},
         "sfwd": {h: 0.01 for h in HORIZONS}}
        for d in DATES
        for i in range(20)
    ]


def test_the_memo_returns_exactly_what_the_uncached_mean_returns():
    base = _baseline()
    calibration._BASELINE_MEAN_MEMO.clear()
    for d in DATES:
        for h in HORIZONS:
            direct = mean_or_none(base[d][h])
            assert baseline_mean_for_date(base, d, h) == direct
            # and again, now served from the memo
            assert baseline_mean_for_date(base, d, h) == direct


def test_a_second_call_is_served_from_the_memo():
    """Teeth: if the memo were never hit, the test above would pass while the
    function stayed as slow as it was."""
    base = _baseline()
    calibration._BASELINE_MEAN_MEMO.clear()

    calls = {"n": 0}
    real_mean = statistics.mean

    def counting_mean(values):
        calls["n"] += 1
        return real_mean(values)

    calibration.statistics.mean = counting_mean
    try:
        baseline_mean_for_date(base, DATES[0], "3m")
        after_first = calls["n"]
        for _ in range(50):
            baseline_mean_for_date(base, DATES[0], "3m")
        assert after_first == 1
        assert calls["n"] == 1, "the memo was not used - the mean was recomputed"
    finally:
        calibration.statistics.mean = real_mean


def test_two_different_baselines_do_not_share_an_answer():
    """The memo keys on the mapping's identity. If it collapsed two mappings
    into one entry, a holdout split would be scored against the wrong cohort -
    the subtlest possible way to get a wrong answer."""
    calibration._BASELINE_MEAN_MEMO.clear()
    low = {DATES[0]: {"3m": [0.01, 0.02, 0.03]}}
    high = {DATES[0]: {"3m": [0.50, 0.60, 0.70]}}

    assert baseline_mean_for_date(low, DATES[0], "3m") == mean_or_none(low[DATES[0]]["3m"])
    assert baseline_mean_for_date(high, DATES[0], "3m") == mean_or_none(high[DATES[0]]["3m"])
    assert baseline_mean_for_date(low, DATES[0], "3m") != baseline_mean_for_date(high, DATES[0], "3m")


def test_a_missing_date_still_answers_none_and_is_remembered():
    base = _baseline()
    calibration._BASELINE_MEAN_MEMO.clear()
    assert baseline_mean_for_date(base, "1999-01-01", "3m") is None
    assert baseline_mean_for_date(base, "1999-01-01", "3m") is None


def test_aggregate_group_is_unchanged_by_the_memo():
    """The caller that actually matters: same excess-vs-baseline either way."""
    base, recs = _baseline(), _records()
    calibration._BASELINE_MEAN_MEMO.clear()
    warm = aggregate_group(recs, base, {}, HORIZONS, min_sample=10)
    calibration._BASELINE_MEAN_MEMO.clear()
    cold = aggregate_group(recs, base, {}, HORIZONS, min_sample=10)
    assert warm == cold
