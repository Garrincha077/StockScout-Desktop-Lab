"""Append-only record of nightly runs, and the consecutive-success streak.

"Seven consecutive unattended nights" is an acceptance criterion nobody could
check: the run left a report behind when it succeeded and nothing at all when
it failed early, so a week later there was no way to tell a clean streak from
four good nights and three silent failures.

A JSON-lines file rather than a table in the market store, deliberately: the
most interesting night to record is the one where the store could not be
opened.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

LOG_NAME = "nightly_runs.jsonl"


@dataclass
class NightlyRecord:
    as_of: str                 # trading date the run was for
    started_at: str
    finished_at: str
    status: str                # "ok" | "failed"
    duration_seconds: float
    failing_step: str | None = None
    verify_ok: bool | None = None
    promoted_run_id: str | None = None
    manual_intervention: bool = False
    rehearsal: bool = False    # dry run or -Limit smoke: not the night itself
    note: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


def log_path(project_root: Path) -> Path:
    return Path(project_root) / "logs" / LOG_NAME


def record_night(project_root: Path, record: NightlyRecord) -> Path:
    path = log_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(record.to_json() + "\n")
    return path


def read_nights(project_root: Path) -> list[dict[str, Any]]:
    path = log_path(project_root)
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                # A torn line from a killed process must not hide the rest.
                continue
    out.sort(key=lambda r: (str(r.get("as_of") or ""), str(r.get("started_at") or "")))
    return out


def _clean(nights: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """One record per as_of date, last write wins — a re-run replaces the night.

    Rehearsals are dropped first, not merely ignored later. A dry run sends
    nothing and a `-Limit` run skips promotion, so neither did the night's work;
    letting one land as the record for its session was actively harmful in both
    directions. It marked the session covered, so `should_run` cancelled the
    real run that evening, and — because last write wins — a hand-launched
    rehearsal overwrote a genuine unattended night and reset the streak. Both
    happened: see the two records for 2026-07-25 in `logs/nightly_runs.jsonl`,
    the second of which exists only to undo the first.

    They stay in the file, because a rehearsal that crashed is still worth
    reading. They just never decide anything.

    Weekend `as_of` dates go the same way, for a blunter reason: this ledger is
    keyed by *trading session*, and Saturday is not one. Such a record can only
    come from a bug — `today_as_of()` used `date.today()` before it used
    `last_trading_day()` — and one did: a Saturday record for 2026-07-25 sat
    after the real Friday night and, being the most recent "session", capped
    the streak at zero on its own. That is malformed data, in the same category
    as the torn line `read_nights` already skips. Holidays cannot be caught
    this cheaply and are left alone; weekends are mechanical and certain.
    """
    by_date: dict[str, dict[str, Any]] = {}
    for n in nights:
        if n.get("rehearsal"):
            continue
        key = str(n.get("as_of") or "")
        if not key:
            continue
        try:
            if date.fromisoformat(key).weekday() >= 5:
                continue
        except ValueError:
            continue
        by_date[key] = n
    return [by_date[k] for k in sorted(by_date)]


def current_streak(nights: Iterable[dict[str, Any]]) -> int:
    """Consecutive clean, unattended nights ending at the most recent one.

    A night counts only if it succeeded, `verify` was green, and nobody had to
    touch it — the criterion is about the automation running itself, so a night
    that needed a hand breaks the streak even though it produced a report.
    """
    streak = 0
    for night in reversed(_clean(nights)):
        if (
            str(night.get("status")) == "ok"
            and night.get("verify_ok") is not False
            and not night.get("manual_intervention")
        ):
            streak += 1
        else:
            break
    return streak


def streak_summary(project_root: Path, required: int = 7) -> dict[str, Any]:
    nights = _clean(read_nights(project_root))
    streak = current_streak(nights)
    last = nights[-1] if nights else None
    return {
        "nights_recorded": len(nights),
        "current_streak": streak,
        "required": int(required),
        "met": streak >= int(required),
        "last_night": last,
        "recent": nights[-int(required) :],
    }


def today_as_of(value: str | None = None) -> str:
    """The session a run covered, not the calendar day it ran on.

    These differ exactly when it matters. A machine that boots on Wednesday
    after being off since Friday processes Friday's session; recording it as
    Wednesday would claim a session that was never covered and hide the gap.
    """
    if value:
        return str(value)
    from stock_scout.utils.dates import last_trading_day

    return last_trading_day().isoformat()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _report_exists_for(reports_dir: Path | None, session: date) -> str | None:
    """The run id of a healthy promoted report for `session`, if there is one.

    Reuses `list_report_runs`, which already defines what makes a report real -
    a parseable, non-empty `candidates.json`, readable metadata, and not
    `data_status: FAILED`. Duplicating any part of that here would let the two
    definitions drift, and this one only ever gets consulted when something has
    already gone wrong.
    """
    if reports_dir is None:
        return None
    try:
        from stock_scout.reporting.runs import list_report_runs

        wanted = session.isoformat()
        for row in list_report_runs(Path(reports_dir)):
            if str(row.get("base_date")) == wanted:
                return str(row.get("run_id") or wanted)
    except Exception:
        # A guard that raises is worse than a guard that abstains: the caller
        # treats "no answer" as "run the night", which is the safe direction.
        return None
    return None


def should_run(
    project_root: Path,
    target: date | None = None,
    reports_dir: Path | None = None,
) -> dict[str, Any]:
    """Has the work for `target`'s session already been done cleanly?

    A startup trigger fires every time the machine boots, and the machine may
    boot several times a day or not for a week. Without this the task would
    either re-run the whole scan on every boot or skip days it never covered.
    The ledger already knows which sessions were completed, so the decision is
    a lookup rather than a heuristic about clocks.

    The ledger is the primary source and stays that way. But it can have holes -
    on 2026-07-30 a broken store made `record-night` itself fail, so a session
    that was later covered by a perfectly good report had no entry. The ledger
    alone then said "run", and a full 35-minute scan was spent re-deriving a
    report that already existed. So when the ledger says "run", `reports/` gets
    a second look, and a disagreement is reported as a disagreement rather than
    silently resolved - the wording is the only signal that the ledger has a
    hole that wants fixing.
    """
    from stock_scout.utils.dates import last_trading_day

    session = target or last_trading_day()
    done = {
        str(n.get("as_of")): n
        for n in _clean(read_nights(project_root))
        if str(n.get("status")) == "ok"
    }
    already = done.get(session.isoformat())
    if already is not None:
        return {
            "session": session.isoformat(),
            "should_run": False,
            "reason": f"already completed at {already.get('finished_at')}",
            "last_completed": max(done) if done else None,
        }
    orphan = _report_exists_for(reports_dir, session)
    if orphan is not None:
        return {
            "session": session.isoformat(),
            "should_run": False,
            "reason": f"report {orphan!r} exists but the ledger has no entry for this session",
            "last_completed": max(done) if done else None,
            "ledger_gap": True,
        }
    return {
        "session": session.isoformat(),
        "should_run": True,
        "reason": "session not yet completed",
        "last_completed": max(done) if done else None,
    }
