import pytest
from scripts.mobile_weekly_stages import compare_s2, week_dates, update_weekly_stages, BASELINES, CHANGES
from scripts.mobile_snapshot_history import read, write

from stock_scout.stage_breadth import breadth_snapshot, calendar_context, full_session, merge_points, sector_health


@pytest.mark.parametrize(("s2", "label"), [
    (33, "Healthy"), (30, "Healthy"), (27, "Healthy"), (25, "Neutral"),
    (22, "Neutral"), (21, "Neutral"), (20, "Neutral"), (18, "Neutral"),
    (15, "Neutral"), (11, "Weak"), (6, "Weak"),
])
def test_deepvue_example_sector_labels(s2, label):
    assert sector_health(s2, 100, 1270, 5633) == label


def test_exact_health_boundaries_and_empty_sets():
    for s2, expected in [(40, "Strong"), (23, "Healthy"), (10, "Neutral"), (9, "Weak")]:
        assert sector_health(s2, 100, 20, 100) == expected
    assert sector_health(0, 0, 20, 100) is None
    assert sector_health(0, 3, 0, 0) is None


def test_membership_and_sector_counts_are_exact():
    rows = [{"ticker": "A", "stage": 2, "sector": " Tech "}, {"ticker": "B", "stage": 2},
            {"ticker": "C", "stage": 1, "sector": " "}, {"ticker": "D", "stage": 4, "sector": "Tech"}]
    snap = breadth_snapshot(rows, {}, "2026-11-19", "2026-11-19 (2)")
    assert snap["market"]["total"] == 4
    assert list(snap["market"]["counts"].values()) == [1, 2, 0, 1]
    assert [s["sector"] for s in snap["sectors"]] == ["Tech", None]
    assert snap["sectors"][1]["health"] is None
    for group in snap["sectors"]:
        for stage, count in group["counts"].items():
            assert count == sum(row["stage"] == stage and ((row.get("sector") or "").strip() or None) == group["sector"] for row in rows)
    with pytest.raises(ValueError, match="duplicate"):
        breadth_snapshot(rows + rows[:1], {}, "2026-11-19", "2026-11-19")
    with pytest.raises(ValueError, match="disagree"):
        breadth_snapshot(rows, {"stage_counts": {"stage_2": 1}}, "2026-11-19", "2026-11-19")


def test_missing_sessions_remain_gaps_and_same_day_is_replaced():
    # Good Friday is closed; Thursday is the final NYSE session.
    assert calendar_context("2026-04-02") == ("2026-04-01", True)
    assert calendar_context("2026-11-19") == ("2026-11-18", False)
    older = {"date": "2026-11-06"}
    latest = {"date": "2026-11-19", "runId": "2026-11-19 (1)"}
    points = merge_points([older, {"date": "2026-11-19"}, {"date": "2026-11-20"}], latest)
    assert points == [older, latest] == merge_points(points, latest)
    revised = dict(latest, replicaVersion=2)
    assert merge_points([older, dict(older, date="2026-11-09", replicaVersion=2)], revised) == [
        {"date": "2026-11-09", "replicaVersion": 2}, revised]


def test_full_snapshot_only():
    session = "2026-11-19"
    good = dict(scan_date=session, base_date=session, market_data_date=session, partial=False,
                release_eligible=True, data_status="OK", coverage_pct=100)
    assert full_session(good, session)
    for change in [dict(partial=True), dict(release_eligible=False), dict(data_status="PARTIAL"),
                   dict(coverage_pct=94), dict(scan_date="2026-11-20")]:
        assert not full_session(good | change, session)


def test_weekly_replica_four_stages_and_common_coverage():
    from datetime import date, timedelta
    from stock_scout.weekly_stage_method import classify_weekly_10_40

    def bars(prices):
        monday = date(2024, 1, 1)
        return [{"time": (monday + timedelta(weeks=i)).isoformat(), "close": close} for i, close in enumerate(prices)]

    for prices, expected in [(list(range(1, 45)), 2), (list(range(100, 55, -1)), 4),
                             ([*range(1, 45), 38], 3), ([*range(100, 55, -1), 72], 1),
                             ([*range(100, 55, -1), 63], 4),  # rebound below both long averages
                             ([*range(100, 55, -1), 80], 2),  # fast slope turns before the slow slope
                             ([*range(1, 45), 20], 4),  # breaks both long lines before the slow MA turns
                             ([10] * 41, 1)]:
        series = bars(prices)
        assert classify_weekly_10_40(series, series[-1]["time"])["stage"] == expected
    assert classify_weekly_10_40(bars([1] * 40), bars([1] * 40)[-1]["time"]) is None
    current = bars(list(range(1, 42)))
    assert classify_weekly_10_40(current, "2020-01-01") is None
    # Two daily closes in the current week are still a single weekly observation.
    current.append({"time": (date.fromisoformat(current[-1]["time"]) + timedelta(days=1)).isoformat(), "close": 51})
    value = classify_weekly_10_40(current, current[-1]["time"])
    assert value["sma10"] == 37.5 and value["sma30"] == 26.8333 and value["sma40"] == 21.75


def test_published_deepvue_nvidia_chart_transitions():
    import csv
    from pathlib import Path
    from stock_scout.weekly_stage_method import classify_weekly_10_40

    # The reference chart and price provenance are in docs/MOBILE_STAGE_METHODS.md.
    expected = {"2022-11-04": 4, "2022-11-11": 1, "2023-01-13": 2}
    actual = {}
    bars = []
    with (Path(__file__).parent / "fixtures/nvda_weekly_closes.csv").open() as source:
        for row in csv.DictReader(source):
            session = row["session"]
            bars.append({"time": session, "close": float(row["close"])})
            if session in expected:
                actual[session] = classify_weekly_10_40(bars, session)["stage"]
    assert actual == expected


def test_weighted_method_splits_disagreements_without_creating_intermediate_stages():
    rows = [{"ticker": "A", "sector": "Tech", "stage": 4, "stockScoutStage": 1},
            {"ticker": "B", "sector": "Tech", "stage": 2, "stockScoutStage": 2},
            {"ticker": "C", "sector": None, "stage": 2, "stockScoutStage": 3}]
    result = breadth_snapshot(rows, {}, "2026-11-19", "2026-11-19", blend=True)
    assert result["market"]["total"] == 3
    assert result["market"]["counts"] == {1: .5, 2: 1.5, 3: .5, 4: .5}
    assert result["sectors"][0]["counts"] == {1: .5, 2: 1, 3: 0, 4: .5}


def test_weekly_flows_use_shared_membership_and_keep_opposing_half_votes():
    prior = {"members": {"A": ["Tech", 1, 2], "B": ["Tech", 2, None], "C": ["Energy", 4, 4]}}
    now = {"members": {"A": ["Tech", 2, 1], "B": ["Tech", 4, 2], "C": ["Tech", 2, 2], "D": ["Tech", 2, 2]}}
    assert compare_s2(now, prior, "stockscout")["market"] == dict(entered=2, exited=1, compared=3)
    flow = compare_s2(now, prior, "blend")
    assert flow["market"] == dict(entered=1.5, exited=.5, compared=2)
    assert flow["sectors"]["Tech"] == dict(entered=.5, exited=.5, compared=1)


def test_week_boundaries_follow_nyse_and_the_nightly_window():
    assert week_dates("2026-04-02") == ("2026-03-27", True, "2026-04-07T05:15:00+00:00")
    assert week_dates("2026-11-19") == ("2026-11-13", False, "2026-11-21T06:15:00+00:00")
    assert week_dates("2026-11-27")[1]  # Friday after Thanksgiving is a shortened session.


def test_week_end_replacement_revision_and_missing_friday(tmp_path):
    def snapshot(day, stage, root, previous=None, version=2):
        folder = root / "data/runs" / day
        write(folder, "stats.json", dict(partial=False, release_eligible=True, data_status="OK",
              scan_date=day, market_data_date=day, base_date=day, coverage_pct=100))
        write(folder, "stages.json", [dict(ticker="X", stage=stage, sector="Tech")])
        write(folder, "stage-comparison.json", [dict(ticker="X", stage=stage)])
        write(folder, "stage-breadth-ma1040.json", {"market": {"replicaVersion": version}})
        update_weekly_stages(root, previous, day, day)
        return read(folder, CHANGES)["methods"]

    friday, rerun = tmp_path / "friday", tmp_path / "rerun"
    assert snapshot("2026-11-13", 1, friday) == {}
    snapshot("2026-11-13", 4, rerun, friday)
    assert read(rerun, BASELINES)["2026-11-13"]["members"]["X"][1] == 4
    results = snapshot("2026-11-19", 2, tmp_path / "thursday", rerun, version=3)
    assert list(results) == ["stockscout"] and results["stockscout"]["market"]["entered"] == 1
    assert snapshot("2026-11-23", 2, tmp_path / "gap", rerun) == {}
