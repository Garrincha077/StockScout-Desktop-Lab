"""Compare published S2 membership on the same stocks against the previous NYSE week."""
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

BASELINES = "data/common/stage-week-baselines.json"
CHANGES = "stage-week-changes.json"
METHODS = ("stockscout", "ma1040", "blend")


@lru_cache(maxsize=64)
def week_dates(session: str) -> tuple[str, bool, str]:
    day = date.fromisoformat(session)
    monday = day - timedelta(days=day.weekday())
    dates = [d.date() for d in mcal.get_calendar("NYSE").valid_days(monday - timedelta(days=7), day + timedelta(days=14))]
    previous = max(d for d in dates if d < monday)
    next_session = next(d for d in dates if d > day)
    # The 20:15 New York workflow has a 300-minute execution window.
    due = datetime.combine(next_session, time(20, 15), ZoneInfo("America/New_York")) + timedelta(hours=5)
    return previous.isoformat(), next_session.isocalendar()[:2] != day.isocalendar()[:2], due.astimezone(timezone.utc).isoformat()


def compare_s2(current: dict, previous: dict, method: str) -> dict:
    market = dict(entered=0, exited=0, compared=0)
    sectors = {}
    for ticker, (sector, original, replica) in current["members"].items():
        prior = previous["members"].get(ticker)
        if prior is None or method != "stockscout" and (replica is None or prior[2] is None):
            continue
        pairs = [(prior[1], original), (prior[2], replica)]
        votes = pairs if method == "blend" else [pairs[0 if method == "stockscout" else 1]]
        entered = sum(before != 2 and after == 2 for before, after in votes) / len(votes)
        exited = sum(before == 2 and after != 2 for before, after in votes) / len(votes)
        destinations = [market]
        if sector and sector == prior[0]:
            destinations.append(sectors.setdefault(sector, dict(entered=0, exited=0, compared=0)))
        for tally in destinations:
            tally["entered"] += entered
            tally["exited"] += exited
            tally["compared"] += 1
    return {"market": market, "sectors": sectors}


def update_weekly_stages(root: Path, previous_root: Path | None, session: str, run: str) -> None:
    from scripts.mobile_snapshot_history import read, write
    from stock_scout.stage_breadth import full_session

    folder = root / "data/runs" / run
    if not full_session(read(folder, "stats.json", {}), session):
        return
    rows = read(folder, "stages.json")
    if rows is None:
        return
    comparison = {r["ticker"]: r["stage"] for r in read(folder, "stage-comparison.json", [])}
    version = read(folder, "stage-breadth-ma1040.json", {}).get("market", {}).get("replicaVersion")
    current = {"date": session, "version": version, "members": {
        r["ticker"]: [(r.get("sector") or "").strip(), r["stage"], comparison.get(r["ticker"])] for r in rows}}
    prev_date, finished, _ = week_dates(session)
    archived = read(previous_root, BASELINES, {}) if previous_root else {}
    prior = archived.get(prev_date)
    changes = {}
    if prior:
        for method in METHODS:
            if method == "stockscout" or version is not None and version == prior["version"]:
                changes[method] = compare_s2(current, prior, method)
    write(folder, CHANGES, {"date": session, "previous": prev_date, "methods": changes})
    retained = {prev_date: prior} if prior else {}
    if finished:
        retained[session] = current
    write(root, BASELINES, retained)
