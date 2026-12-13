from __future__ import annotations

import gzip
import json
from pathlib import Path
from types import SimpleNamespace

from stock_scout.mcp.cloud_publish import (
    ACTIONABILITY_CAPS,
    SCHEMA_VERSION,
    build_cloud_payload,
    canonical_json,
    payload_hash,
    select_cloud_candidates,
    write_cloud_payload,
)


def _record(
    ticker: str,
    actionability: str,
    *,
    score: float = 80.0,
    rank: int = 1,
    rvol: float = 2.0,
) -> dict:
    return {
        "ticker": ticker,
        "setup": "ma_cluster_volume_breakout",
        "phase": "follow_through",
        "actionability": actionability,
        "actionability_reason": "structure and demand confirmed",
        "scan_price": 12.345678901234567,
        "trigger": 12.5,
        "invalidation": 11.75,
        "setup_score": score,
        "review_rank": rank,
        "rs_rating": 91.25,
        "breakout_rvol": rvol,
        "close_location": 0.82,
        "weekly_30w_slope_pct": 2.1,
        "stop_distance_pct": 6.0,
        "warnings": [],
    }


class FakeData:
    def __init__(self, records: list[dict]) -> None:
        self.context = SimpleNamespace(
            run_id="2026-08-03 (1)",
            records=records,
            metadata={
                "created_at": "2026-08-04T17:28:00+00:00",
            },
        )

    def load_run(self, run_id: str):
        assert run_id in {"latest", "2026-08-03 (1)"}
        return self.context

    def get_scan_status(self, run_id: str):
        assert run_id == "2026-08-03 (1)"
        return {
            "run_id": run_id,
            "scan_date": "2026-08-03",
            "market_data_date": "2026-08-03",
            "market_regime": "Under Pressure",
            "candidate_count": 2118,
            "valid_count": 2082,
            "coverage_pct": 99.79,
            "fresh_pct": 99.0,
            "stale_count": 23,
            "data_status": "partial",
            "partial": True,
            "partial_reason": "time_budget_exhausted",
            "ai_ranking": {"status": "completed", "provider": "mistral"},
            "ai_skip_reason": None,
            "release_eligible": False,
            "review_source": "review_candidates.json",
            "review_schema_version": "1.0",
            "review_record_count": len(self.context.records),
            "actionability_counts": {"actionable_now": 1, "watch": 1},
            "limitations": ["scan_partial", "not_release_eligible"],
        }

    def list_volume_events(self, run_id: str, **kwargs):
        assert run_id == "2026-08-03 (1)"
        assert kwargs == {"direction": "both", "min_rvol": 1.5, "limit": 200}
        return {
            "events": [
                {
                    "ticker": "WEST",
                    "direction": "bullish",
                    "source": "setup_breakout",
                    "setup": "ma_cluster_volume_breakout",
                    "relative_volume": 2.4,
                    "event_score": 3.168,
                },
                {
                    "ticker": "FAIL",
                    "direction": "bearish",
                    "source": "daily_price_volume",
                    "relative_volume": 2.1,
                    "return_1d_pct": -7.2,
                    "event_score": 15.12,
                },
            ]
        }


def test_build_cloud_payload_is_deterministic_and_scan_labeled() -> None:
    records = [
        _record("WEST", "actionable_now", score=93.5),
        _record("FRO", "watch", score=78.25, rank=2, rvol=1.0),
    ]

    payload = build_cloud_payload(FakeData(records))

    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["run"]["run_id"] == "2026-08-03 (1)"
    assert payload["run"]["market_regime"] == "Under Pressure"
    assert payload["run"]["partial"] is True
    assert payload["run"]["release_eligible"] is False
    assert payload["run"]["metadata"]["price_type"] == "scan"
    assert payload["record_count"] == 2
    assert len(payload["records"]) == 2
    assert {row["ticker"] for row in payload["records"]} == {"WEST", "FRO"}
    west = next(row for row in payload["records"] if row["ticker"] == "WEST")
    assert west["record"]["scan_price"] == "12.3456789012346"
    assert len(west["record_hash"]) == 64
    assert len(payload["records_hash"]) == 64
    compatibility = payload["compatibility"]
    assert compatibility["candidates"][0]["price_type"] == "scan"
    assert compatibility["candidates"][0]["is_volume_event"] is True
    assert {event["direction"] for event in compatibility["events"]} == {"bullish", "bearish"}

    without_hash = dict(payload)
    supplied = without_hash.pop("payload_hash")
    assert supplied == payload_hash(without_hash)
    assert supplied == payload_hash(json.loads(canonical_json(without_hash)))


def test_candidate_selection_enforces_bucket_caps_and_priority() -> None:
    records = []
    for index in range(ACTIONABILITY_CAPS["actionable_now"] + 5):
        records.append(
            _record(
                f"A{index}",
                "actionable_now",
                score=float(index),
                rank=index + 1,
            )
        )
    records.extend(
        [
            _record("NEAR", "near_actionable", score=99.0),
            _record("FORM", "forming", score=98.0),
            _record("WATCH", "watch", score=97.0),
            _record("LATE", "extended_too_late", score=100.0),
            _record("BAD/TICKER", "actionable_now", score=1000.0),
            _record("UNKNOWN", "excluded", score=1000.0),
        ]
    )

    selected = select_cloud_candidates(records)

    actionable = [row for row in selected if row["actionability"] == "actionable_now"]
    assert len(actionable) == ACTIONABILITY_CAPS["actionable_now"]
    assert selected[0]["actionability"] == "actionable_now"
    assert selected[-1]["actionability"] == "extended_too_late"
    assert "BAD/TICKER" not in {row["ticker"] for row in selected}
    assert "UNKNOWN" not in {row["ticker"] for row in selected}


def test_write_cloud_payload_round_trip(tmp_path: Path) -> None:
    payload = build_cloud_payload(FakeData([_record("WEST", "actionable_now")]))
    output = tmp_path / "cloud" / "latest.json.gz"

    write_cloud_payload(payload, output)

    with gzip.open(output, "rt", encoding="utf-8") as stream:
        loaded = json.load(stream)
    assert loaded == payload
    without_hash = dict(loaded)
    supplied = without_hash.pop("payload_hash")
    assert supplied == payload_hash(without_hash)


def test_full_scan_payload_has_no_1200_record_cap() -> None:
    records = [_record(f"T{i:04}", "watch") for i in range(2200)]

    payload = build_cloud_payload(FakeData(records))

    assert payload["record_count"] == 2200
    assert len(payload["records"]) == 2200
    assert len(payload["compatibility"]["candidates"]) <= 1200
