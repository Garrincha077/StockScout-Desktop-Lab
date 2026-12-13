from __future__ import annotations

import pandas as pd
import pytest

from scripts.run_ma_cluster_rvol_thrust_event_backtest import (
    _decision,
    _dedupe_and_cooldown,
    _metric_block,
    _moving_month_block_ci,
    _simulate,
    _split,
    _thrust_rows,
    _weekly_frame,
)


def _daily_frame(*, prior_close: float = 100.0, signal_open: float = 100.0) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=230)
    frame = pd.DataFrame(
        {
            "open": 100.0,
            "high": 100.5,
            "low": 99.5,
            "close": 100.0,
            "volume": 1_000_000.0,
        },
        index=idx,
    )
    frame.loc[idx[-2], "close"] = prior_close
    frame.loc[idx[-1], ["open", "high", "low", "close", "volume"]] = [
        signal_open,
        102.0,
        99.0,
        101.5,
        2_500_000.0,
    ]
    return frame


def _spec() -> dict:
    return {
        "train_end": "2022-06-30",
        "oos_start": "2023-01-01",
        "horizons": {"3m": 63, "6m": 126},
        "bootstrap_reps": 10,
        "bootstrap_seed": 17,
        "acceptance": {
            "min_complete_pairs_each_horizon": 2,
            "min_distinct_dates": 2,
            "min_distinct_issuers": 2,
            "min_control_match_coverage": 0.8,
            "min_paired_path_coverage": 0.9,
            "max_single_date_share": 0.5,
            "max_single_issuer_share": 0.5,
        },
    }


def test_daily_signal_uses_pre_thrust_bundle_and_original_stop() -> None:
    rows = _thrust_rows(_daily_frame(), "daily")

    assert len(rows) == 1
    assert rows[0]["tier"] == 1
    assert rows[0]["mas_crossed"] == 5
    assert rows[0]["bundle_top"] == pytest.approx(100.0)
    assert rows[0]["research_stop"] == pytest.approx(99.0)


def test_cross_has_no_undeclared_prior_close_tolerance() -> None:
    rows = _thrust_rows(_daily_frame(prior_close=100.5), "daily")

    assert rows == []


def test_weekly_frame_anchors_to_last_actual_session_not_friday_label() -> None:
    idx = pd.DatetimeIndex(["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09"])
    daily = pd.DataFrame(
        {"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.0, "volume": 100.0},
        index=idx,
    )

    weekly = _weekly_frame(daily)

    assert weekly.index[-1] == pd.Timestamp("2025-01-10")
    assert weekly.iloc[-1]["actual_date"] == pd.Timestamp("2025-01-09")


def test_next_open_intraday_stop_uses_unchanged_level() -> None:
    idx = pd.DatetimeIndex(["2025-01-02", "2025-01-03"])
    daily = pd.DataFrame(
        {
            "open": [99.0, 100.0],
            "high": [100.0, 102.0],
            "low": [98.0, 97.0],
            "close": [99.0, 101.0],
            "volume": [100.0, 100.0],
        },
        index=idx,
    )

    outcome = _simulate(daily, "2025-01-02", 98.0, {"test": 1}, 0.0)

    assert outcome is not None
    assert outcome["entry_date"] == "2025-01-03"
    assert outcome["stop"] == 98.0
    assert outcome["horizons"]["test"]["exit_reason"] == "intraday_stop"
    assert outcome["horizons"]["test"]["r"] == pytest.approx(-1.0)


def test_gap_through_stop_realizes_gap_loss() -> None:
    idx = pd.DatetimeIndex(["2025-01-02", "2025-01-03", "2025-01-06"])
    daily = pd.DataFrame(
        {
            "open": [99.0, 100.0, 95.0],
            "high": [100.0, 102.0, 96.0],
            "low": [98.0, 99.0, 94.0],
            "close": [99.0, 101.0, 95.0],
            "volume": [100.0, 100.0, 100.0],
        },
        index=idx,
    )

    outcome = _simulate(daily, "2025-01-02", 98.0, {"test": 2}, 0.0)

    assert outcome is not None
    row = outcome["horizons"]["test"]
    assert row["exit_reason"] == "gap_stop"
    assert row["r"] == pytest.approx(-2.5)


def test_round_trip_slippage_is_charged() -> None:
    idx = pd.DatetimeIndex(["2025-01-02", "2025-01-03"])
    daily = pd.DataFrame(
        {
            "open": [99.0, 100.0],
            "high": [100.0, 111.0],
            "low": [98.0, 99.0],
            "close": [99.0, 110.0],
            "volume": [100.0, 100.0],
        },
        index=idx,
    )

    outcome = _simulate(daily, "2025-01-02", 90.0, {"test": 1}, 10.0)

    assert outcome is not None
    assert outcome["entry_fill"] == pytest.approx(100.1)
    assert outcome["horizons"]["test"]["net_return"] < 0.10


def test_issuer_dedupe_and_cooldown_suppress_share_class_repeats() -> None:
    spy_index = pd.bdate_range("2025-01-02", periods=100)
    events = [
        {"ticker": "GOOG", "issuer": "ALPHABET", "signal_date": "2025-01-03", "tier": 2, "timeframe": "daily"},
        {"ticker": "GOOGL", "issuer": "ALPHABET", "signal_date": "2025-01-03", "tier": 1, "timeframe": "weekly"},
        {"ticker": "GOOG", "issuer": "ALPHABET", "signal_date": "2025-02-03", "tier": 1, "timeframe": "daily"},
    ]

    kept, stats = _dedupe_and_cooldown(events, spy_index, 63)

    assert [row["ticker"] for row in kept] == ["GOOGL"]
    assert stats["issuer_date_duplicates_removed"] == 1
    assert stats["cooldown_events_suppressed"] == 1


def test_temporal_split_purges_middle_interval() -> None:
    spec = _spec()

    assert _split({"signal_date": "2022-06-30"}, spec) == "is"
    assert _split({"signal_date": "2022-07-01"}, spec) is None
    assert _split({"signal_date": "2023-01-01"}, spec) == "oos"


def test_paired_metric_drops_pair_when_control_path_is_missing() -> None:
    pair = {
        "pair_id": "p1",
        "event": {
            "signal_date": "2024-01-02",
            "issuer": "AAA",
            "ticker": "AAA",
            "tier": 1,
            "timeframe": "daily",
            "long_base": False,
            "crash_base": False,
            "clear_supply": True,
            "trade_ready_risk": True,
        },
        "control": {"ticker": "BBB"},
        "base": {
            "pick": {"horizons": {"3m": {"r": 1.0}}},
            "control": {"horizons": {"3m": None}},
        },
    }

    result = _metric_block([pair], "3m", "base", _spec())

    assert result["n"] == 0
    assert result["mean_paired_excess_r"] is None


def test_decision_uses_horizon_complete_rows_for_concentration() -> None:
    good = {
        "mean_pick_r": 1.0,
        "mean_paired_excess_r": 0.5,
        "conservative_ci_low": 0.1,
    }
    metrics = {
        "3m": {
            **good,
            "n": 2,
            "rows": [
                {"date": "2024-01-02", "issuer": "A"},
                {"date": "2024-02-02", "issuer": "B"},
            ],
        },
        "6m": {
            **good,
            "n": 2,
            "rows": [
                {"date": "2024-01-02", "issuer": "A"},
                {"date": "2024-01-02", "issuer": "B"},
            ],
        },
    }
    pairs = [{"event": {}}, {"event": {}}]

    decision = _decision(pairs, metrics, 1.0, 2, _spec())

    assert decision["distinct_dates"] == 1
    assert decision["max_single_date_share"] == 1.0
    assert decision["checks"]["date_concentration"] is False


def test_time_uncertainty_uses_contiguous_six_month_blocks() -> None:
    rows = [
        {"month": str(month), "paired_excess_r": float(pos)}
        for pos, month in enumerate(pd.period_range("2023-01", "2024-12", freq="M"), start=1)
    ]

    ci = _moving_month_block_ci(rows, reps=100, seed=17, block_months=6)

    assert ci["low"] is not None
    assert ci["high"] is not None
    assert ci["low"] < ci["high"]
