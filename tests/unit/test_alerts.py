from __future__ import annotations

from datetime import date

import pandas as pd

from stock_scout.cli import _alert_bar_provider_names, _fetch_alert_bars
from stock_scout.pipeline.alerts import (
    already_sent,
    entry_ready_transitions,
    evaluate_drawing_alert,
    evaluate_price_alert,
    evaluate_screen,
    evaluate_trendline,
    evaluate_watchlist,
    mark_sent,
    match_row,
    project_line_price,
    render_entry_ready_alert,
    should_fire_state,
)


def _grp(logic, conditions, groups=None):
    return {"id": "g", "logic": logic, "conditions": conditions, "groups": groups or []}


def test_match_row_numeric_and_enum():
    row = {"rs_rating": 92, "primary_setup": "minervini", "price": 50.0}
    f = _grp("ALL", [
        {"id": "1", "field": "rs_rating", "op": "gte", "value": 90},
        {"id": "2", "field": "primary_setup", "op": "in", "values": ["minervini", "glb"]},
    ])
    assert match_row(row, f) is True
    f2 = _grp("ALL", [{"id": "1", "field": "rs_rating", "op": "gte", "value": 95}])
    assert match_row(row, f2) is False


def test_match_row_missing_fails_positive_ops():
    row = {"rs_rating": None}
    f = _grp("ALL", [{"id": "1", "field": "rs_rating", "op": "gte", "value": 50}])
    assert match_row(row, f) is False
    f_unset = _grp("ALL", [{"id": "1", "field": "rs_rating", "op": "is_unset"}])
    assert match_row(row, f_unset) is True


def test_match_row_any_and_nested_and_between():
    row = {"rs_rating": 80, "pocket_pivot": True, "price": 30}
    nested = _grp("ALL", [
        {"id": "1", "field": "rs_rating", "op": "between", "min": 70, "max": 90},
        {"id": "2", "field": "pocket_pivot", "op": "is_true"},
    ])
    root = _grp("ANY", [{"id": "x", "field": "price", "op": "gt", "value": 1000}], [nested])
    assert match_row(row, root) is True


def test_empty_group_matches_all():
    assert match_row({"a": 1}, _grp("ALL", [])) is True


def test_evaluate_screen_caps_and_uppercases():
    cands = [{"ticker": f"t{i}", "rs_rating": 95} for i in range(40)]
    alert = {"filter": _grp("ALL", [{"id": "1", "field": "rs_rating", "op": "gte", "value": 90}])}
    hits = evaluate_screen(cands, alert, cap=10)
    assert len(hits) == 10 and hits[0] == "T0"


def test_saved_screen_can_filter_flat_trade_readiness_without_mutating_a_legacy_row():
    candidate = {
        "ticker": "READY",
        "price": 100.5,
        "atr20": 2.0,
        "primary_setup": "glb",
        "setups": {"glb": {"trigger_level": 100.0, "invalidation_level": 92.0}},
    }
    alert = {
        "filter": _grp("ALL", [
            {"id": "status", "field": "trade_status", "op": "in", "values": ["entry_ready"]},
            {"id": "risk", "field": "entry_risk_pct", "op": "lte", "value": 10},
        ])
    }

    assert evaluate_screen([candidate], alert) == ["READY"]
    assert "trade_status" not in candidate
    assert "trade_plan" not in candidate


def test_entry_ready_transition_uses_trade_plan_and_rearms_after_a_not_ready_report():
    previous = [{
        "ticker": "AAA",
        "price": 99.0,
        "atr20": 2.0,
        "primary_setup": "glb",
        "setups": {"glb": {"trigger_level": 100.0, "invalidation_level": 92.0}},
    }]
    current = [{
        **previous[0],
        "price": 100.5,
    }]

    transitions = entry_ready_transitions(current, previous)

    assert len(transitions) == 1
    assert transitions[0]["ticker"] == "AAA"
    assert transitions[0]["previous_trade_status"] == "trigger_pending"
    assert transitions[0]["tactical_stop_level"] == 92.0
    assert "structural invalidation 92.00" in render_entry_ready_alert(transitions)
    assert entry_ready_transitions(current, current) == []


def test_project_line_price_linear():
    pts = [{"time": "2026-05-01", "price": 100.0}, {"time": "2026-05-11", "price": 110.0}]
    # +1/day → day 20 (2026-05-21) ≈ 120
    assert round(project_line_price(pts, "2026-05-21"), 1) == 120.0


def test_evaluate_trendline_modes():
    pts = [{"time": "2026-05-01", "price": 100.0}, {"time": "2026-05-11", "price": 100.0}]  # flat at 100
    bars_break_up = [{"time": "2026-05-20", "open": 99, "high": 105, "low": 98, "close": 104}]
    fire = evaluate_trendline({"ticker": "AAA", "mode": "break_up", "points": pts}, bars_break_up)
    assert fire and fire["mode"] == "break_up" and fire["line_price"] == 100.0

    bars_touch = [{"time": "2026-05-20", "open": 101, "high": 103, "low": 99, "close": 102}]
    assert evaluate_trendline({"ticker": "AAA", "mode": "touch", "points": pts}, bars_touch) is not None

    bars_no = [{"time": "2026-05-20", "open": 105, "high": 108, "low": 103, "close": 106}]
    assert evaluate_trendline({"ticker": "AAA", "mode": "break_down", "points": pts}, bars_no) is None


def test_evaluate_price_alert_crossing_modes():
    bars = [
        {"time": "2026-05-19", "high": 99, "low": 95, "close": 98},
        {"time": "2026-05-20", "high": 105, "low": 97, "close": 104},
    ]
    fire = evaluate_price_alert({"ticker": "AAA", "price": 100, "operator": "crossing_up"}, bars)
    assert fire and fire["operator"] == "crossing_up" and fire["level"] == 100
    assert evaluate_price_alert({"ticker": "AAA", "price": 100, "operator": "crossing_down"}, bars) is None


def test_evaluate_drawing_alert_line_and_rectangle():
    bars = [
        {"time": "2026-05-19", "high": 98, "low": 95, "close": 96},
        {"time": "2026-05-20", "high": 104, "low": 97, "close": 103},
    ]
    drawings = [
        {
            "id": "d1",
            "ticker": "AAA",
            "type": "trendline",
            "points": [{"time": "2026-05-01", "price": 100}, {"time": "2026-05-11", "price": 100}],
        },
        {
            "id": "box",
            "ticker": "AAA",
            "type": "rectangle",
            "points": [{"time": "2026-05-01", "price": 90}, {"time": "2026-05-30", "price": 110}],
        },
    ]
    fire = evaluate_drawing_alert({"ticker": "AAA", "drawing_id": "d1", "operator": "crossing_up"}, bars, drawings)
    assert fire and fire["drawing_id"] == "d1"
    inside = evaluate_drawing_alert({"ticker": "AAA", "drawing_id": "box", "operator": "inside"}, bars, drawings)
    assert inside and inside["drawing_type"] == "rectangle"


def test_evaluate_drawing_alert_fib_levels():
    bars = [
        {"time": "2026-05-19", "high": 137, "low": 130, "close": 132},
        {"time": "2026-05-20", "high": 151, "low": 131, "close": 150},
    ]
    drawings = [
        {
            "id": "fib",
            "ticker": "AAA",
            "type": "fib",
            "points": [{"time": "2026-05-01", "price": 100}, {"time": "2026-05-11", "price": 200}],
            "fibLevels": [0.5],
        }
    ]
    fire = evaluate_drawing_alert({"ticker": "AAA", "drawing_id": "fib", "operator": "crossing_up"}, bars, drawings)
    assert fire and fire["level_name"] == "fib 0.5" and fire["line_price"] == 150


def test_evaluate_watchlist_filters_candidates():
    cands = [{"ticker": "AAA", "rs_rating": 95}, {"ticker": "BBB", "rs_rating": 50}]
    store = {"lists": [{"id": "wl", "items": [{"ticker": "AAA"}, {"ticker": "BBB"}]}]}
    alert = {"watchlist_id": "wl", "filter": _grp("ALL", [{"id": "1", "field": "rs_rating", "op": "gte", "value": 90}])}
    assert evaluate_watchlist(cands, alert, store) == ["AAA"]


def test_state_rearms_after_false():
    state = {}
    assert should_fire_state(state, "price:1:AAA", True) is True
    assert should_fire_state(state, "price:1:AAA", True) is False
    assert should_fire_state(state, "price:1:AAA", False) is False
    assert should_fire_state(state, "price:1:AAA", True) is True


def test_ledger_dedupe():
    led = {}
    led = mark_sent(led, "2026-05-29", ["screen:1:AAA"])
    assert already_sent(led, "2026-05-29", "screen:1:AAA") is True
    assert already_sent(led, "2026-05-29", "screen:1:BBB") is False


def test_alert_provider_names_follow_config_order_and_dedupe():
    class Providers:
        primary_data_provider = "yfinance"
        fallback_provider = "alpaca"
        tertiary_fallback_provider = "tiingo"

    class Settings:
        providers = Providers()

    assert _alert_bar_provider_names(Settings()) == ["yfinance", "alpaca", "tiingo"]

    Providers.fallback_provider = "yfinance"
    assert _alert_bar_provider_names(Settings()) == ["yfinance", "tiingo"]


class _FakeProvider:
    def __init__(self, name: str, df: pd.DataFrame | None = None, *, fail: bool = False):
        self.name = name
        self.df = df
        self.fail = fail
        self.calls = 0

    def get_daily_ohlcv(self, ticker: str, start: date, end: date) -> pd.DataFrame:
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider down")
        return self.df if self.df is not None else pd.DataFrame()


def test_fetch_alert_bars_falls_back_to_tiingo_like_provider():
    idx = pd.to_datetime(["2026-05-28", "2026-05-29"])
    tiingo_df = pd.DataFrame(
        [{"open": 10, "high": 12, "low": 9, "close": 11}, {"open": 11, "high": 13, "low": 10, "close": 12}],
        index=idx,
    )
    primary = _FakeProvider("yfinance")
    fallback = _FakeProvider("alpaca", fail=True)
    tertiary = _FakeProvider("tiingo", tiingo_df)

    bars = _fetch_alert_bars(
        "AAA",
        start=date(2026, 5, 1),
        end=date(2026, 5, 29),
        providers=[primary, fallback, tertiary],
        lookback_days=20,
    )

    assert primary.calls == 1
    assert fallback.calls == 1
    assert tertiary.calls == 1
    assert bars[-1]["time"] == "2026-05-29"
    assert bars[-1]["close"] == 12
