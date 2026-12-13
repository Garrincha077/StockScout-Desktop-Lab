from __future__ import annotations

from stock_scout.reporting.nightly_log import (
    NightlyRecord,
    current_streak,
    read_nights,
    record_night,
    streak_summary,
)


def _night(as_of: str, status: str = "ok", **kw) -> NightlyRecord:
    return NightlyRecord(
        as_of=as_of,
        started_at=f"{as_of}T22:00:00+00:00",
        finished_at=f"{as_of}T22:15:00+00:00",
        status=status,
        duration_seconds=903.2,
        verify_ok=kw.pop("verify_ok", True),
        **kw,
    )


def test_streak_counts_back_from_the_most_recent_night(tmp_path):
    for d in ("2026-07-20", "2026-07-21", "2026-07-22"):
        record_night(tmp_path, _night(d))
    assert current_streak(read_nights(tmp_path)) == 3


def test_a_failed_night_breaks_the_streak(tmp_path):
    record_night(tmp_path, _night("2026-07-20"))
    record_night(tmp_path, _night("2026-07-21", status="failed", failing_step="verify"))
    record_night(tmp_path, _night("2026-07-22"))
    assert current_streak(read_nights(tmp_path)) == 1


def test_a_night_that_needed_a_hand_breaks_the_streak(tmp_path):
    """The criterion is 'unattended'. A night that produced a report because
    someone intervened is not evidence the automation runs itself."""
    record_night(tmp_path, _night("2026-07-20"))
    record_night(tmp_path, _night("2026-07-21", manual_intervention=True))
    assert current_streak(read_nights(tmp_path)) == 0


def test_a_red_verify_breaks_the_streak_even_when_the_run_exits_clean(tmp_path):
    record_night(tmp_path, _night("2026-07-20"))
    record_night(tmp_path, _night("2026-07-21", verify_ok=False))
    assert current_streak(read_nights(tmp_path)) == 0


def test_rerunning_a_night_replaces_it_rather_than_double_counting(tmp_path):
    record_night(tmp_path, _night("2026-07-21", status="failed", failing_step="scan"))
    record_night(tmp_path, _night("2026-07-21"))
    nights = read_nights(tmp_path)
    assert len(nights) == 2, "both attempts stay on disk"
    assert current_streak(nights) == 1, "but the date counts once, last write wins"


def test_a_torn_line_does_not_hide_the_rest(tmp_path):
    """A killed process can leave half a line behind; the log still has to read."""
    record_night(tmp_path, _night("2026-07-20"))
    path = tmp_path / "logs" / "nightly_runs.jsonl"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"as_of": "2026-07-2\n')
    record_night(tmp_path, _night("2026-07-21"))
    assert current_streak(read_nights(tmp_path)) == 2


def test_summary_reports_whether_the_goal_is_met(tmp_path):
    # Weekdays, deliberately spanning a weekend: seven consecutive *sessions*
    # take nine calendar days. The original fixture used 07-18 and 07-19, a
    # Saturday and a Sunday, so it was counting days the market was shut.
    for d in ("2026-07-16", "2026-07-17", "2026-07-20"):
        record_night(tmp_path, _night(d))
    s = streak_summary(tmp_path, required=7)
    assert s["current_streak"] == 3
    assert s["met"] is False
    assert s["nights_recorded"] == 3
    assert s["last_night"]["as_of"] == "2026-07-20"

    for d in ("2026-07-21", "2026-07-22", "2026-07-23", "2026-07-24"):
        record_night(tmp_path, _night(d))
    assert streak_summary(tmp_path, required=7)["met"] is True


def test_no_log_yet_is_zero_not_a_crash(tmp_path):
    s = streak_summary(tmp_path, required=7)
    assert s["current_streak"] == 0 and s["met"] is False


def test_should_run_is_false_once_the_session_is_done(tmp_path):
    """The start-up trigger fires on every boot; without this the whole scan
    would re-run each time the machine came up."""
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    assert should_run(tmp_path, date(2026, 7, 24))["should_run"] is True
    record_night(tmp_path, _night("2026-07-24"))
    d = should_run(tmp_path, date(2026, 7, 24))
    assert d["should_run"] is False and "already completed" in d["reason"]


def test_should_run_is_true_for_a_session_that_was_never_covered(tmp_path):
    """Machine off Monday to Wednesday: Wednesday's boot must still do
    Tuesday's session rather than assume the gap was handled."""
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    record_night(tmp_path, _night("2026-07-20"))
    d = should_run(tmp_path, date(2026, 7, 22))
    assert d["should_run"] is True
    assert d["last_completed"] == "2026-07-20"


def test_a_failed_session_is_not_treated_as_covered(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    record_night(tmp_path, _night("2026-07-24", status="failed", failing_step="scan"))
    assert should_run(tmp_path, date(2026, 7, 24))["should_run"] is True


def test_a_rehearsal_does_not_cancel_the_evening_run(tmp_path):
    """A dry run sends nothing and a -Limit run skips promotion, so neither
    covered the session. Counting one as covered meant a smoke test at 18:00
    cancelled the real 22:30 run - the automation disabling itself."""
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    record_night(tmp_path, _night("2026-07-24", rehearsal=True))
    d = should_run(tmp_path, date(2026, 7, 24))
    assert d["should_run"] is True
    assert d["last_completed"] is None


def test_a_rehearsal_does_not_overwrite_a_real_night(tmp_path):
    """Records are last-write-wins per session. A rehearsal launched by hand is
    attended, so letting it replace a genuine unattended night would reset the
    streak to zero - which is how 2026-07-25 needed a correcting record."""
    record_night(tmp_path, _night("2026-07-24"))
    record_night(
        tmp_path,
        _night("2026-07-24", rehearsal=True, manual_intervention=True, note="smoke"),
    )
    assert current_streak(read_nights(tmp_path)) == 1


def test_a_rehearsal_is_still_written_down(tmp_path):
    """Excluded from decisions, not from the file: a rehearsal that crashed is
    exactly the kind of thing worth reading a week later."""
    record_night(tmp_path, _night("2026-07-24", rehearsal=True, status="failed"))
    rows = read_nights(tmp_path)
    assert len(rows) == 1 and rows[0]["rehearsal"] is True


def test_a_weekend_record_is_not_a_session(tmp_path):
    """The ledger is keyed by trading session and Saturday is not one. A record
    for 2026-07-25 - written when today_as_of() still used date.today() - sat
    after the real Friday night and, as the newest 'session', held the streak
    at zero by itself."""
    record_night(tmp_path, _night("2026-07-24"))
    record_night(tmp_path, _night("2026-07-25", manual_intervention=True))  # Saturday
    assert current_streak(read_nights(tmp_path)) == 1
    assert streak_summary(tmp_path, required=7)["last_night"]["as_of"] == "2026-07-24"


def test_a_garbled_as_of_does_not_take_down_the_ledger(tmp_path):
    record_night(tmp_path, _night("2026-07-24"))
    record_night(tmp_path, _night("not-a-date"))
    assert current_streak(read_nights(tmp_path)) == 1


def test_a_weekend_session_is_never_treated_as_covered(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    record_night(tmp_path, _night("2026-07-25"))  # Saturday
    assert should_run(tmp_path, date(2026, 7, 25))["should_run"] is True


def test_a_rehearsal_alone_is_not_a_streak(tmp_path):
    record_night(tmp_path, _night("2026-07-22", rehearsal=True))
    record_night(tmp_path, _night("2026-07-23", rehearsal=True))
    assert current_streak(read_nights(tmp_path)) == 0
    assert streak_summary(tmp_path, required=7)["nights_recorded"] == 0


# --- the ledger and reports/ can disagree ------------------------------------
#
# On 2026-07-30 they did: a broken store made `record-night` fail, so a session
# that a good report covered had no ledger entry. The ledger alone said "run",
# and a full 35-minute scan was spent re-deriving a report that already existed.


def _report(reports_dir, run_id: str, *, rows=1, data_status: str | None = None):
    import json

    run = reports_dir / run_id
    run.mkdir(parents=True, exist_ok=True)
    (run / "candidates.json").write_text(
        json.dumps([{"ticker": f"T{i}"} for i in range(rows)]), encoding="utf-8"
    )
    if data_status is not None:
        (run / "run_metadata.json").write_text(
            json.dumps({"data_status": data_status}), encoding="utf-8"
        )
    return run


def test_a_report_without_a_ledger_entry_cancels_the_rerun(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    reports = tmp_path / "reports"
    _report(reports, "2026-07-30")

    decision = should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)

    assert decision["should_run"] is False
    assert decision["ledger_gap"] is True
    assert "ledger has no entry" in decision["reason"]


def test_a_versioned_rerun_counts_as_the_session_s_report(tmp_path):
    # The report that actually covered 2026-07-30 was promoted as
    # "2026-07-30 (1)", because the first attempt had already claimed the name.
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    reports = tmp_path / "reports"
    _report(reports, "2026-07-30 (1)")

    decision = should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)

    assert decision["should_run"] is False
    assert "2026-07-30 (1)" in decision["reason"]


def test_a_report_for_another_session_does_not_cancel_this_one(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    reports = tmp_path / "reports"
    _report(reports, "2026-07-29")

    assert should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)["should_run"] is True


def test_an_empty_or_failed_report_is_not_evidence_the_night_ran(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    reports = tmp_path / "reports"
    _report(reports, "2026-07-30", rows=0)
    assert should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)["should_run"] is True

    _report(reports, "2026-07-30", rows=5, data_status="FAILED")
    assert should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)["should_run"] is True


def test_the_ledger_still_decides_when_it_has_an_answer(tmp_path):
    # reports/ is the second look, not a replacement. A ledger entry marked
    # `failed` means the night did not finish, and no leftover report may
    # override that - the report could be yesterday's promotion left in place.
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    reports = tmp_path / "reports"
    record_night(tmp_path, _night("2026-07-30"))
    _report(reports, "2026-07-30")

    decision = should_run(tmp_path, date(2026, 7, 30), reports_dir=reports)
    assert decision["should_run"] is False
    assert "already completed" in decision["reason"]
    assert "ledger_gap" not in decision


def test_no_reports_dir_leaves_the_old_behaviour_untouched(tmp_path):
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    assert should_run(tmp_path, date(2026, 7, 30))["should_run"] is True


def test_an_unreadable_reports_dir_falls_back_to_running(tmp_path):
    # A guard that raises is worse than one that abstains: "no answer" has to
    # mean "run the night", which is the safe direction.
    from datetime import date

    from stock_scout.reporting.nightly_log import should_run

    decision = should_run(tmp_path, date(2026, 7, 30), reports_dir=tmp_path / "nope")
    assert decision["should_run"] is True
