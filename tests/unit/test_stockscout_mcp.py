from __future__ import annotations

import json
from pathlib import Path

import pytest

from stock_scout.mcp.data import StockScoutData, StockScoutDataError


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _review_record(
    ticker: str,
    *,
    actionability: str,
    phase: str,
    rank: float,
    rvol: float | None = None,
    close_location: float | None = None,
    setup: str = "ma_cluster_volume_breakout",
) -> dict:
    return {
        "proposal_id": f"2026-08-03-{ticker}-{setup}",
        "ticker": ticker,
        "as_of": "2026-08-03",
        "setup": setup,
        "phase": phase,
        "setup_triggered": True,
        "actionability": actionability,
        "actionability_reason": phase,
        "source": "candidate",
        "scan_price": 100.0,
        "trigger": 101.0,
        "invalidation": 94.0,
        "distance_to_trigger_pct": -0.99,
        "stop_distance_pct": 6.93,
        "setup_score": rank,
        "candidate_score": rank - 2,
        "focus_score": rank - 1,
        "review_rank": rank,
        "rs_rating": 88.0 if ticker == "AAPL" else 72.0,
        "rs_score_3m": 80.0,
        "rs_score_6m": 75.0,
        "sector": "Technology",
        "industry": "Software",
        "width_pct": 4.2,
        "mas_crossed": 5,
        "breakout_rvol": rvol,
        "close_location": close_location,
        "breakout_age_bars": 0,
        "distance_from_structure_pct": 1.0,
        "held_above_structure": True,
        "weekly_30w_slope_pct": 1.2,
        "sma200_slope_pct": 0.8,
        "next_earnings_date": "2026-09-15",
        "m_and_a_confidence": "none",
        "data_status": "OK",
        "warnings": [],
        "failed_conditions": [],
    }


def _write_review_run(reports: Path) -> Path:
    run_dir = reports / "2026-08-03"
    raw_candidates = [
        {
            "ticker": "AAPL",
            "as_of": "2026-08-03",
            "price": 100.0,
            "primary_setup": "ma_cluster_volume_breakout",
            "actionability": "actionable_now",
            "ret_1d_pct": 5.0,
            "rvol_today": 2.6,
            "trade_plan": {"status": "entry_ready", "entry_risk_pct": 8.5},
            "setups": {"rwb": {"raw_features": {"weekly_stack_width_pct": 3.2}}},
        },
        {
            "ticker": "MSFT",
            "as_of": "2026-08-03",
            "price": 50.0,
            "primary_setup": "ma_cluster_volume_breakout",
            "actionability": "near_actionable",
            "ret_1d_pct": 0.4,
            "rvol_today": 0.8,
        },
        {
            "ticker": "BEAR",
            "as_of": "2026-08-03",
            "price": 20.0,
            "primary_setup": "none",
            "actionability": "watch",
            "ret_1d_pct": -7.5,
            "rvol_today": 3.0,
        },
    ]
    records = [
        _review_record(
            "AAPL",
            actionability="actionable_now",
            phase="one_day_thrust",
            rank=94.0,
            rvol=2.4,
            close_location=0.91,
        ),
        _review_record(
            "MSFT",
            actionability="near_actionable",
            phase="pre_breakout",
            rank=82.0,
        ),
        _review_record(
            "LATE",
            actionability="actionable_now",
            phase="extended",
            rank=99.0,
            rvol=3.0,
            close_location=0.9,
        ),
    ]
    _write_json(run_dir / "candidates.json", raw_candidates)
    _write_json(
        run_dir / "ma_cluster_preferred_v1.json",
        {
            "version": 1,
            "profiles": {
                "AAPL": {
                    "version": 1,
                    "timeframe": "daily",
                    "points": 5,
                    "score": 83.3,
                    "coverage": 6,
                    "components": {},
                    "metrics": {"pattern_risk_pct": 7.2},
                    "archetype": "tight_efficient",
                    "archetype_confidence": 75.0,
                    "archetype_scores": {"tight_efficient": 75.0},
                    "warnings": [],
                    "search_text": "preferred breakout research fit tight efficient",
                    "source": "ma_cluster_preferred_research_v1",
                }
            },
        },
    )
    _write_json(
        run_dir / "excluded.json",
        [{"ticker": "RISK", "price": 9.0, "exclusion_reason": "liquidity", "risk_level": "high"}],
    )
    _write_json(
        run_dir / "run_metadata.json",
        {
            "run_id": "2026-08-03",
            "base_date": "2026-08-03",
            "created_at": "2026-08-04T18:00:00+00:00",
            "scan_date": "2026-08-04",
            "market_data_date": "2026-08-03",
            "market_regime": "Under Pressure",
            "candidate_count": 3,
            "valid_count": 3,
            "coverage_pct": 100.0,
            "fresh_pct": 100.0,
            "stale_count": 0,
            "partial": False,
            "partial_reason": None,
            "ai_ranking": "completed",
            "release_eligible": True,
            "review_schema_version": 1,
            "data_status": "OK",
        },
    )
    _write_json(
        run_dir / "review_candidates.json",
        {
            "schema_version": 1,
            "run": {"run_id": "2026-08-03"},
            "count": len(records),
            "candidates": records,
        },
    )
    _write_json(
        run_dir / "setup_candidates" / "ma_cluster_volume_breakout.json",
        {
            "schema_version": 1,
            "setup": "ma_cluster_volume_breakout",
            "count": len(records),
            "buckets": {
                "actionable_now": [records[0], records[2]],
                "near_actionable": [records[1]],
                "forming": [],
                "watch": [],
                "extended_too_late": [],
                "excluded": [],
            },
        },
    )
    return run_dir


def _write_fallback_run(reports: Path) -> Path:
    run_dir = reports / "2026-08-02"
    candidate = {
        "ticker": "FALL",
        "as_of": "2026-08-02",
        "price": 42.0,
        "score": 80.0,
        "focus_score": 79.0,
        "rs_rating": 77.0,
        "primary_setup": "ema_stack_launch",
        "actionability": "watch",
        "actionability_reason": "forming",
        "data_status": "OK",
        "m_and_a_confidence": "none",
        "setups": {
            "ema_stack_launch": {
                "setup_name": "ema_stack_launch",
                "triggered": True,
                "score": 85.0,
                "trigger_level": 43.0,
                "invalidation_level": 39.0,
                "sub_state": "forming",
                "warning_flags": [],
                "failed_conditions": [],
                "raw_features": {"weekly_30w_slope_pct": 1.0},
            }
        },
    }
    _write_json(run_dir / "candidates.json", [candidate])
    _write_json(run_dir / "excluded.json", [])
    _write_json(
        run_dir / "run_metadata.json",
        {
            "created_at": "2026-08-03T18:00:00+00:00",
            "scan_date": "2026-08-03",
            "market_data_date": "2026-08-02",
            "market_regime": "Confirmed Uptrend",
            "candidate_count": 1,
            "valid_count": 1,
            "coverage_pct": 100.0,
            "partial": False,
            "release_eligible": True,
            "data_status": "OK",
        },
    )
    return run_dir


@pytest.fixture
def data(tmp_path: Path) -> StockScoutData:
    reports = tmp_path / "reports"
    _write_fallback_run(reports)
    _write_review_run(reports)
    return StockScoutData(reports)


def test_scan_status_uses_latest_run_and_exposes_limitations(data: StockScoutData) -> None:
    status = data.get_scan_status()

    assert status["run_id"] == "2026-08-03"
    assert status["scan_date"] == "2026-08-04"
    assert status["market_data_date"] == "2026-08-03"
    assert status["market_regime"] == "Under Pressure"
    assert status["review_source"] == "review_candidates.json"
    assert status["price_type"] == "scan"
    assert status["limitations"] == []


def test_list_actionable_removes_extended_names(data: StockScoutData) -> None:
    result = data.list_actionable(limit=3, min_rs=70, max_stop_pct=8)

    assert result["count"] == 1
    assert result["candidates"][0]["ticker"] == "AAPL"
    assert result["candidates"][0]["phase"] == "one_day_thrust"
    assert result["run"]["price_type"] == "scan"


def test_list_watch_returns_near_actionable_candidate(data: StockScoutData) -> None:
    result = data.list_watch(limit=10)

    assert [row["ticker"] for row in result["candidates"]] == ["MSFT"]


def test_list_by_setup_prefers_setup_artifact_and_filters(data: StockScoutData) -> None:
    result = data.list_by_setup(
        "ma_cluster_volume_breakout",
        actionability="actionable_now",
        min_rvol=2.0,
        limit=10,
    )

    assert {row["ticker"] for row in result["candidates"]} == {"AAPL", "LATE"}
    assert result["query"]["setup"] == "ma_cluster_volume_breakout"


def test_explain_candidate_accepts_proposal_id_and_ticker(data: StockScoutData) -> None:
    by_id = data.explain_candidate(
        "2026-08-03-AAPL-ma_cluster_volume_breakout"
    )
    by_ticker = data.explain_candidate("AAPL", setup="ma_cluster_volume_breakout")

    assert by_id["candidate"]["ticker"] == "AAPL"
    assert by_ticker["candidate"]["proposal_id"] == by_id["candidate"]["proposal_id"]
    assert by_id["price_type"] == "scan"


def test_volume_events_include_bullish_and_bearish(data: StockScoutData) -> None:
    result = data.list_volume_events(direction="both", min_rvol=2.0, limit=20)

    directions = {(row["ticker"], row["direction"]) for row in result["events"]}
    assert ("AAPL", "bullish") in directions
    assert ("BEAR", "bearish") in directions


def test_old_run_builds_review_records_on_demand(data: StockScoutData) -> None:
    status = data.get_scan_status("2026-08-02")
    watch = data.list_watch("2026-08-02")

    assert status["review_source"] == "generated_from_candidates"
    assert watch["candidates"][0]["ticker"] == "FALL"


def test_invalid_setup_name_cannot_escape_setup_directory(data: StockScoutData) -> None:
    with pytest.raises(StockScoutDataError, match="Invalid setup name"):
        data.list_by_setup("../run_metadata")


def test_full_scan_search_fetch_and_canonical_ids(data: StockScoutData) -> None:
    search = data.search("AAPL RWB")
    document = search["results"][0]

    assert document["id"] == "scan:2026-08-03:candidate:AAPL"
    assert document["url"].endswith("/scans/2026-08-03/candidates/AAPL")
    fetched = data.fetch(document["id"])
    record = json.loads(fetched["text"])
    assert record["setups"]["rwb"]["raw_features"]["weekly_stack_width_pct"] == 3.2
    assert fetched["metadata"]["price_type"] == "scan"


def test_screen_scan_supports_nested_numeric_filters_and_excluded_rows(data: StockScoutData) -> None:
    result = data.screen_scan(
        filters=[
            {"field": "trade_plan.status", "op": "eq", "value": "entry_ready"},
            {"field": "trade_plan.entry_risk_pct", "op": "lte", "value": 10},
            {"field": "setups.rwb.raw_features.weekly_stack_width_pct", "op": "lt", "value": 4},
        ],
        sorts=[{"field": "trade_plan.entry_risk_pct", "direction": "asc"}],
        limit=100,
    )

    assert result["matched_count"] == 1
    assert result["candidates"][0]["values"]["ticker"] == "AAPL"
    excluded = data.screen_scan(filters=[{"field": "_scan_source", "op": "eq", "value": "excluded"}])
    assert excluded["candidates"][0]["values"]["ticker"] == "RISK"


def test_field_catalog_and_screen_reject_arbitrary_paths(data: StockScoutData) -> None:
    catalog = data.describe_scan_fields("weekly_stack")
    assert catalog["fields"][0]["field"] == "setups.rwb.raw_features.weekly_stack_width_pct"
    preferred = data.describe_scan_fields("research fit")
    assert any(item["field"] == "ma_cluster_research.points" for item in preferred["fields"])
    selected = data.screen_scan(
        filters=[{"field": "ma_cluster_research.points", "op": "gte", "value": 4}],
        sorts=[{"field": "ma_cluster_research.score", "direction": "desc"}],
    )
    assert selected["matched_count"] == 1
    assert selected["candidates"][0]["values"]["ticker"] == "AAPL"

    with pytest.raises(StockScoutDataError, match="Unknown or non-scalar"):
        data.screen_scan(filters=[{"field": "setups.rwb.__proto__", "op": "eq", "value": "x"}])
    with pytest.raises(StockScoutDataError, match="Unknown or non-scalar"):
        data.screen_scan(filters=[{"field": "ticker;drop table", "op": "eq", "value": "AAPL"}])


def test_mcp_company_knowledge_contract_is_read_only() -> None:
    from stock_scout.mcp.server import mcp

    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    for name in ("search", "fetch", "describe_scan_fields", "screen_scan"):
        assert tools[name].annotations.readOnlyHint is True
    assert set(tools["search"].parameters["required"]) == {"query"}
    assert set(tools["fetch"].parameters["required"]) == {"id"}
    assert "sort" in tools["screen_scan"].parameters["properties"]
    assert "sorts" not in tools["screen_scan"].parameters["properties"]
