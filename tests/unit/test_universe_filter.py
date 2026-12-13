from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from stock_scout.data.universe_filter import _is_decayed, apply_negative_cache


def _row(ticker: str, age_days: float) -> dict:
    ts = datetime.now(timezone.utc) - timedelta(days=age_days)
    return {
        "ticker": ticker,
        "last_seen_avg_vol_50d": 1000.0,
        "last_seen_avg_dvol_50d": 1000.0,
        "last_seen_price": 1.0,
        "last_seen_bars": 300,
        "last_seen_end_date": "2026-05-18",
        "reason": "price<5.0",
        "evaluated_at": ts.isoformat(),
    }


def test_is_decayed_older_than_ttl_returns_true():
    ts = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    assert _is_decayed(ts, recheck_after_days=7) is True


def test_is_decayed_younger_than_ttl_returns_false():
    ts = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    assert _is_decayed(ts, recheck_after_days=7) is False


def test_is_decayed_malformed_timestamp_returns_true():
    assert _is_decayed("not-a-timestamp", recheck_after_days=7) is True


def test_apply_negative_cache_excludes_fresh_entries():
    neg = pd.DataFrame([_row("ABCD", age_days=2)])
    res = apply_negative_cache(["ABCD", "AAPL"], neg, recheck_after_days=7)
    assert res.keep == ["AAPL"]
    assert res.summary["excluded"] == 1
    assert res.summary["decayed"] == 0


def test_apply_negative_cache_rechecks_decayed_entries():
    neg = pd.DataFrame([_row("ABCD", age_days=10)])
    res = apply_negative_cache(["ABCD", "AAPL"], neg, recheck_after_days=7)
    assert sorted(res.keep) == ["AAPL", "ABCD"]
    assert res.summary["excluded"] == 0
    assert res.summary["decayed"] == 1


def test_apply_negative_cache_force_include_overrides_fresh_exclusion():
    neg = pd.DataFrame([_row("ABCD", age_days=1)])
    res = apply_negative_cache(["ABCD", "AAPL"], neg, force_include={"ABCD"}, recheck_after_days=7)
    assert sorted(res.keep) == ["AAPL", "ABCD"]
    assert res.summary["excluded"] == 0


def test_apply_negative_cache_empty_cache_keeps_everything():
    res = apply_negative_cache(["AAPL", "MSFT"], pd.DataFrame(), recheck_after_days=7)
    assert sorted(res.keep) == ["AAPL", "MSFT"]
    assert res.summary["excluded"] == 0
    assert res.summary["decayed"] == 0


@pytest.mark.parametrize(
    "ttl_days,age_days,expect_excluded",
    [
        (7, 3, True),    # fresh under 7d window → still excluded
        (7, 10, False),  # stale under 7d window → decayed, rechecked
        (30, 10, True),  # same age under 30d window → still excluded
        (30, 45, False), # stale under 30d window → decayed
    ],
)
def test_ttl_parametrized_changes_decay_decision(ttl_days, age_days, expect_excluded):
    neg = pd.DataFrame([_row("ABCD", age_days=age_days)])
    res = apply_negative_cache(["ABCD"], neg, recheck_after_days=ttl_days)
    if expect_excluded:
        assert res.keep == []
        assert res.summary["excluded"] == 1
    else:
        assert res.keep == ["ABCD"]
        assert res.summary["decayed"] == 1


def test_case_insensitive_ticker_matching():
    neg = pd.DataFrame([_row("abcd", age_days=1)])
    res = apply_negative_cache(["ABCD"], neg, recheck_after_days=7)
    assert res.keep == []
    assert res.summary["excluded"] == 1
