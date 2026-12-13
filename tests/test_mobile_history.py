import json
from pathlib import Path

from scripts.mobile_snapshot_history import merge_history, read


def snapshot(root: Path, day: str, rows: list, partial=False):
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({"marketDataDate": day, "latestRun": day,
        "sourceReleaseEligible": not partial, "sourcePartial": partial}))
    target = root / "data" / "runs" / day
    target.mkdir(parents=True)
    (target / "candidates.json").write_text(json.dumps(rows))


def test_first_complete_session_has_no_false_previous_session_and_strips_private_fields(tmp_path):
    current, previous = tmp_path / "new", tmp_path / "bootstrap"
    snapshot(previous, "2026-08-31", [{"ticker": "OLD"}], partial=True)
    snapshot(current, "2026-10-08", [{"ticker": "ABC", "watchlists": ["private"], "actionability": "watch"}])
    history = merge_history(current, previous)
    assert len(history["sessions"]) == 1
    assert "watchlists" not in history["sessions"][0]["rows"][0]
    assert read(current, "manifest.json")["comparisonRun"] is None


def test_distinct_day_comparison_reruns_and_tracking(tmp_path):
    prior, current, rerun = tmp_path / "first", tmp_path / "second", tmp_path / "rerun"
    snapshot(prior, "2026-10-07", [{"ticker": "ABC", "actionability": "watch", "long_base_phase": "forming"}])
    merge_history(prior)
    snapshot(current, "2026-10-08", [{"ticker": "ABC", "actionability": "actionable_now", "long_base_phase": "forming"}])
    history = merge_history(current, prior)
    assert read(current, "manifest.json")["comparisonRun"] == "2026-10-07"
    assert history["tracking"]["ABC"]["first_seen"] == "2026-10-07"
    assert history["tracking"]["ABC"]["phase_started"] == "2026-10-07"
    assert history["tracking"]["ABC"]["status_started"] == "2026-10-08"
    assert history["tracking"]["ABC"]["consecutive_sessions"] == 2
    snapshot(rerun, "2026-10-08", [{"ticker": "ABC", "actionability": "watch"}])
    assert len(merge_history(rerun, current)["sessions"]) == 2
