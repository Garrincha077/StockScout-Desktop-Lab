"""Market and sector breadth derived exclusively from one finished stock scan."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache

from stock_scout.mobile_policy import MIN_COVERAGE_PCT

STAGES = (1, 2, 3, 4)
HISTORY_FILE = "data/common/stage-breadth-history.json"
METHOD_SUFFIXES = ("", "-ma1040", "-blend")
HISTORY_LIMIT = 252


def history_file(suffix: str) -> str:
    return f"data/common/stage-breadth{suffix}-history.json"


def full_session(stats: dict, session: str) -> bool:
    return (
        stats.get("partial") is False and stats.get("release_eligible") is True
        and stats.get("data_status") == "OK"
        and all(stats.get(key) == session for key in ("scan_date", "market_data_date", "base_date"))
        and (stats.get("coverage_pct") or 0) >= MIN_COVERAGE_PCT
    )


@lru_cache(maxsize=512)
def calendar_context(session: str) -> tuple[str, bool]:
    import pandas_market_calendars as mcal

    day = date.fromisoformat(session)
    friday = day + timedelta(days=4 - day.weekday())
    sessions = mcal.get_calendar("NYSE").valid_days(day - timedelta(days=14), friday)
    days = [stamp.date() for stamp in sessions]
    index = days.index(day)
    return days[index - 1].isoformat(), day == days[-1]


def sector_health(s2: float, members: int, market_s2: float, classified: int) -> str | None:
    if not members or not classified:
        return None
    # Compare unrounded percentage-point differences using cross products (whole or half votes are exact).
    numerator = 100 * (s2 * classified - market_s2 * members)
    denominator = members * classified
    for threshold, label in ((20, "Strong"), (3, "Healthy"), (-10, "Neutral")):
        if numerator >= threshold * denominator:
            return label
    return "Weak"


def breadth_snapshot(rows: list[dict], stats: dict, session: str, run_id: str, *, blend: bool = False) -> dict:
    counts = dict.fromkeys(STAGES, 0)
    sectors = defaultdict(lambda: dict.fromkeys(STAGES, 0))
    seen = set()
    for row in rows:
        ticker, stage = row["ticker"], row["stage"]
        if not ticker or ticker in seen or type(stage) is not int or stage not in STAGES:
            raise ValueError(f"Invalid or duplicate classified stock: {ticker!r}")
        seen.add(ticker)
        sector = (row.get("sector") or "").strip() or None
        if blend:
            other = row["stockScoutStage"]
            if type(other) is not int or other not in STAGES:
                raise ValueError(f"Invalid paired stage: {ticker!r}")
            for vote in (stage, other):
                counts[vote] += 0.5
                sectors[sector][vote] += 0.5
        else:
            counts[stage] += 1
            sectors[sector][stage] += 1
    reported = stats.get("stage_counts")
    if reported is not None and any(reported.get(f"stage_{s}", 0) != counts[s] for s in STAGES):
        raise ValueError("Classified stock rows disagree with scan stage counts")

    total = len(seen)
    breakdown = []
    for sector, tally in sectors.items():
        members = int(sum(tally.values()))
        health = sector_health(tally[2], members, counts[2], total) if sector else None
        breakdown.append({"sector": sector, "counts": tally, "total": members, "health": health})
    breakdown.sort(key=lambda s: (s["sector"] is None, -s["counts"][2] / s["total"], s["sector"] or ""))
    prev, complete = calendar_context(session)
    return {
        "market": {"date": session, "runId": run_id, "counts": counts, "total": total,
                   "previousSession": prev, "weekComplete": complete},
        "sectors": breakdown,
        "coverage": {"universe": stats.get("universe_pre_negcache"), "scanned": stats.get("universe_size"),
                     "illiquidExcluded": stats.get("negative_cache_excluded"),
                     "insufficientHistory": stats.get("tickers_insufficient_weekly_history")},
    }


def merge_points(history: list[dict], current: dict) -> list[dict]:
    by_date = {point["date"]: point for point in history
               if point["date"] < current["date"] and point.get("replicaVersion") == current.get("replicaVersion")}
    by_date[current["date"]] = current
    return [by_date[day] for day in sorted(by_date)[-HISTORY_LIMIT:]]
