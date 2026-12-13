from __future__ import annotations

import json

from fastapi.testclient import TestClient

from api import main
from stock_scout.reporting.review import (
    build_review_records,
    explain_review_record,
    filter_review_records,
    write_review_artifacts,
)


def _candidate(
    ticker: str = "PRAA",
    *,
    actionability: str = "near_actionable",
    rs: float = 81.5,
    width: float = 6.08,
    rvol: float | None = None,
    phase: str = "pre_breakout",
    setup_score: float = 90.7,
) -> dict:
    raw = {
        "ma_cluster_phase": phase,
        "ma_cluster_width_pct": width,
        "ma_cluster_top": 17.56,
        "ma_cluster_bottom": 16.49,
        "distance_to_cluster_top_pct": -0.34,
        "weekly_30w_slope_pct": 0.32,
        "daily_sma200_slope_pct": 0.42,
    }
    if rvol is not None:
        raw.update(
            {
                "breakout_rel_volume_20d": rvol,
                "breakout_close_location": 0.84,
                "breakout_age_bars": 1,
                "mas_crossed": 5,
                "held_above_cluster": True,
            }
        )
    return {
        "ticker": ticker,
        "as_of": "2026-08-04",
        "price": 17.50,
        "score": 78.0,
        "focus_score": 88.0,
        "rs_rating": rs,
        "rs_score_3m": 30.0,
        "rs_score_6m": 45.0,
        "sector": "Healthcare",
        "industry": "Biotechnology",
        "data_status": "OK",
        "actionability": actionability,
        "actionability_reason": "ma_cluster_watch",
        "primary_setup": "ma_cluster_volume_breakout",
        "trigger_level": 17.56,
        "invalidation_level": 16.15,
        "flags": [],
        "setups": {
            "ma_cluster_volume_breakout": {
                "setup_name": "ma_cluster_volume_breakout",
                "triggered": True,
                "sub_state": phase,
                "score": setup_score,
                "trigger_level": 17.56,
                "invalidation_level": 16.15,
                "reasons": ["waiting_for_volume_thrust"],
                "failed_conditions": [],
                "warning_flags": [],
                "raw_features": raw,
            }
        },
    }


def test_build_review_records_flattens_setup_audit_fields() -> None:
    records = build_review_records([_candidate()])

    assert len(records) == 1
    row = records[0]
    assert row["proposal_id"] == "2026-08-04-PRAA-ma_cluster_volume_breakout"
    assert row["setup"] == "ma_cluster_volume_breakout"
    assert row["scan_price"] == 17.5
    assert row["trigger"] == 17.56
    assert row["stop_distance_pct"] == 8.03
    assert row["width_pct"] == 6.08
    assert row["weekly_30w_slope_pct"] == 0.32
    assert row["review_rank"] > 0


def test_filter_review_records_applies_stockscout_style_constraints() -> None:
    good = _candidate("GOOD", rvol=2.1, phase="one_day_thrust", actionability="actionable_now")
    weak_rs = _candidate("WEAK", rvol=2.4, phase="one_day_thrust", actionability="actionable_now", rs=42)
    wide = _candidate("WIDE", rvol=2.5, phase="one_day_thrust", actionability="actionable_now", width=11.0)
    records = build_review_records([good, weak_rs, wide])

    selected = filter_review_records(
        records,
        setup="ma_cluster_volume_breakout",
        actionability="actionable_now,near_actionable",
        min_rs=70,
        min_score=70,
        max_width=8,
        min_rvol=1.5,
        min_close_location=0.65,
        max_breakout_age=3,
        require_30w_up=True,
        max_stop_pct=8.1,
        limit=20,
    )

    assert [row["ticker"] for row in selected] == ["GOOD"]
    assert explain_review_record(records, "GOOD", "ma_cluster_volume_breakout")["ticker"] == "GOOD"


def test_write_review_artifacts_creates_setup_indexes(tmp_path) -> None:
    metadata = {
        "run_id": "2026-08-04",
        "scan_date": "2026-08-04",
        "market_data_date": "2026-08-04",
        "market_regime": "under_pressure",
        "coverage_pct": 99.0,
        "partial": False,
        "ai_ranking": "skipped",
        "release_eligible": True,
    }
    paths = write_review_artifacts(tmp_path, [_candidate()], [], metadata)

    assert paths["review_candidates"].exists()
    setup_path = tmp_path / "setup_candidates" / "ma_cluster_volume_breakout.json"
    assert setup_path.exists()
    payload = json.loads(setup_path.read_text(encoding="utf-8"))
    assert payload["setup"] == "ma_cluster_volume_breakout"
    assert payload["buckets"]["near_actionable"][0]["ticker"] == "PRAA"


def test_review_api_filters_and_explains_candidate(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    run_dir = reports / "2026-08-04"
    run_dir.mkdir(parents=True)
    candidate = _candidate(rvol=2.1, phase="one_day_thrust", actionability="actionable_now")
    (run_dir / "candidates.json").write_text(json.dumps([candidate]), encoding="utf-8")
    (run_dir / "excluded.json").write_text("[]", encoding="utf-8")
    (run_dir / "run_metadata.json").write_text(
        json.dumps(
            {
                "run_id": "2026-08-04",
                "scan_date": "2026-08-04",
                "market_regime": "under_pressure",
                "coverage_pct": 99.0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "REPORTS_DIR", reports)
    main._load_candidates.cache_clear()
    main._load_excluded.cache_clear()
    client = TestClient(main.app)

    response = client.get(
        "/api/runs/2026-08-04/review/by-setup/ma_cluster_volume_breakout",
        params={
            "actionability": "actionable_now,near_actionable",
            "min_rs": 70,
            "max_width": 8,
            "min_rvol": 1.5,
            "require_30w_up": True,
            "max_stop_pct": 8.1,
        },
    )
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["ticker"] == "PRAA"

    status = client.get("/api/runs/2026-08-04/review/status")
    assert status.status_code == 200
    assert status.json()["setup_counts"]["ma_cluster_volume_breakout"] == 1
    assert status.json()["generated_on_demand"] is True

    explain = client.get(
        "/api/runs/2026-08-04/review/explain/PRAA",
        params={"setup": "ma_cluster_volume_breakout"},
    )
    assert explain.status_code == 200
    assert explain.json()["review"]["proposal_id"] == "2026-08-04-PRAA-ma_cluster_volume_breakout"
    assert explain.json()["candidate"]["ticker"] == "PRAA"
