from __future__ import annotations

from stock_scout.pipeline.group_rs import compute_group_rs
from stock_scout.reporting.group_history import (
    append_group_history,
    build_history_series,
    compute_group_deltas,
    load_group_history,
)


def _leaderboard(tech_rs: list[float], energy_rs: list[float]) -> dict:
    rows = [{"ticker": f"T{i}", "rs_rating": v, "sector": "Tech"} for i, v in enumerate(tech_rs)]
    rows += [{"ticker": f"E{i}", "rs_rating": v, "sector": "Energy"} for i, v in enumerate(energy_rs)]
    return {"sectors": compute_group_rs(rows, "sector", min_members=2), "industries": []}


def test_compute_group_rs_has_stdev():
    groups = compute_group_rs(
        [{"ticker": "A", "rs_rating": 90, "sector": "Tech"},
         {"ticker": "B", "rs_rating": 70, "sector": "Tech"},
         {"ticker": "C", "rs_rating": 80, "sector": "Tech"}],
        "sector",
        min_members=2,
    )
    assert groups and "stdev_rs" in groups[0]
    assert groups[0]["stdev_rs"] > 0


def test_append_is_idempotent_per_date(tmp_path):
    p = tmp_path / "group_history.parquet"
    lb = _leaderboard([90, 80, 85], [40, 30, 35])
    assert append_group_history(p, "2026-05-28", lb) == 2
    # Re-running the same date overwrites, does not duplicate.
    assert append_group_history(p, "2026-05-28", lb) == 2
    df = load_group_history(p, level="sector")
    assert len(df[df["date"] == "2026-05-28"]) == 2


def test_history_series_and_deltas(tmp_path):
    p = tmp_path / "group_history.parquet"
    # Day 1: Tech leads. Day 2: Energy surges past Tech (money rotation).
    append_group_history(p, "2026-05-28", _leaderboard([90, 88, 92], [40, 35, 38]))
    append_group_history(p, "2026-05-29", _leaderboard([70, 68, 72], [88, 90, 86]))
    hist = load_group_history(p)

    series = build_history_series(hist, "sector", range_key="scan")
    assert series["dates"] == ["2026-05-28", "2026-05-29"]
    groups = {s["group"] for s in series["series"]}
    assert {"Tech", "Energy"} <= groups
    # Latest scan ranks Energy first.
    assert series["series"][0]["group"] == "Energy"

    deltas = compute_group_deltas(hist, "sector", "2026-05-29")
    # Energy moved up in rank (positive delta_rank) and median rose.
    assert deltas["Energy"]["delta_rank"] is not None and deltas["Energy"]["delta_rank"] > 0
    assert deltas["Energy"]["delta_median"] > 0
    assert deltas["Tech"]["delta_median"] < 0
    assert len(deltas["Energy"]["spark"]) == 2


def test_load_missing_returns_empty(tmp_path):
    df = load_group_history(tmp_path / "nope.parquet")
    assert df.empty
