from datetime import datetime, timezone

import pytest

from scripts.run_mobile_nightly import completed_session, release_gate


@pytest.mark.parametrize("stamp,expected", [
    ("2026-10-08T18:00:00", "2026-10-07"),
    ("2026-10-08T20:44:59", "2026-10-07"),
    ("2026-10-08T20:45:00", "2026-10-08"),
    ("2026-10-09T01:15:00", "2026-10-08"),
    ("2026-10-11T12:00:00", "2026-10-09"),
    ("2026-04-03T23:00:00", "2026-04-02"),
])
def test_only_completed_market_sessions(stamp, expected):
    assert completed_session(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)).isoformat() == expected


def test_partial_limited_and_wrong_session_never_release():
    good = {"as_of_date": "2026-10-07", "data_status": "OK", "partial": False,
            "release_eligible": True, "coverage_pct": 100, "candidate_count": 2000}
    assert release_gate(good, "2026-10-07", 0)
    assert not release_gate(good, "2026-10-07", 20)
    assert not release_gate(good, "2026-10-08", 0)
    for changes in ({"partial": True}, {"coverage_pct": 98}, {"candidate_count": 0}, {"release_eligible": False}):
        assert not release_gate({**good, **changes}, "2026-10-07", 0)
