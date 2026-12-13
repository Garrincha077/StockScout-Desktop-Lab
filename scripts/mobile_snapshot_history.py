"""Keep bounded, public scan observations without duplicating chart archives."""
from __future__ import annotations

import argparse
import gzip
import json
from datetime import date, timedelta
from pathlib import Path

from stock_scout.stage_breadth import METHOD_SUFFIXES, history_file, merge_points

FIELDS = ("ticker", "actionability", "trade_status", "primary_setup", "price", "score", "focus_score",
          "rs_rating", "mansfield_rs", "long_base_score", "long_base_phase", "accumulation_phase",
          "crash_base_phase", "weinstein_stage", "weinstein_substage", "secular_recovery_score",
          "distance_to_trigger_pct", "rs_turning_up")


def read(root: Path, name: str, default=None):
    plain = root / name
    zipped = plain.with_name(plain.name + ".gz")
    if zipped.exists():
        return json.loads(gzip.decompress(zipped.read_bytes()))
    if plain.exists():
        return json.loads(plain.read_text(encoding="utf-8"))
    return default


def write(root: Path, name: str, value) -> None:
    destination = root / (name + ".gz")
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))
    temporary.replace(destination)


def session_from_snapshot(root: Path):
    manifest = read(root, "manifest.json", {})
    if manifest.get("sourceReleaseEligible") is not True or manifest.get("sourcePartial") is not False:
        return None
    run_id = str(manifest.get("latestRun") or "")
    rows = read(root, f"data/runs/{run_id}/candidates.json", [])
    if not rows:
        return None
    return {"date": str(manifest["marketDataDate"]), "run_id": run_id,
            "rows": [{key: row.get(key) for key in FIELDS} for row in rows]}


def merge_history(current: Path, previous: Path | None = None, max_sessions: int = 60) -> dict:
    if not 2 <= max_sessions <= 252:
        raise ValueError("History retention must be between 2 and 252 sessions")
    current_session = session_from_snapshot(current)
    if current_session is None:
        raise ValueError("Only a complete release-eligible snapshot can enter history")
    history = read(previous, "data/common/scan-history.json", {}) if previous else {}
    # Never let a public history payload smuggle personal state into the next bundle.
    by_date = {}
    for session in history.get("sessions", []):
        if session.get("date", "") > current_session["date"]:
            continue
        by_date[session["date"]] = {"date": session["date"], "run_id": session["run_id"],
            "rows": [{key: row.get(key) for key in FIELDS} for row in session.get("rows", [])]}
    prior_session = session_from_snapshot(previous) if previous else None
    if prior_session and prior_session["date"] <= current_session["date"]:
        by_date[prior_session["date"]] = prior_session
    by_date[current_session["date"]] = current_session  # same-day reruns replace, never add a false daily baseline
    sessions = [by_date[day] for day in sorted(by_date)][-max_sessions:]
    for suffix in METHOD_SUFFIXES:
        breadth = read(current, f"data/runs/{current_session['run_id']}/stage-breadth{suffix}.json")
        if breadth is not None:
            filename = history_file(suffix)
            prior_points = read(previous, filename, []) if previous else []
            write(current, filename, merge_points(prior_points, breadth["market"]))
    from scripts.mobile_weekly_stages import update_weekly_stages
    update_weekly_stages(current, previous, current_session["date"], current_session["run_id"])
    old_tracking = history.get("tracking", {})
    tracking = {}
    for index, session in enumerate(sessions):
        day = session["date"]
        previous_day = sessions[index - 1]["date"] if index else None
        for row in session["rows"]:
            ticker = row["ticker"]
            phase = str(row.get("long_base_phase") or row.get("accumulation_phase") or row.get("primary_setup") or "unknown")
            status = str(row.get("trade_status") or row.get("actionability") or "unknown")
            prior = tracking.get(ticker)
            continuous = prior is not None and prior["last_seen"] == previous_day
            old = old_tracking.get(ticker, {})
            tracking[ticker] = {"first_seen": min(prior["first_seen"] if prior else day, old.get("first_seen", day)), "last_seen": day,
                "phase_started": prior["phase_started"] if continuous and prior["phase"] == phase else day,
                "status_started": prior["status_started"] if continuous and prior["status"] == status else day,
                "consecutive_sessions": prior["consecutive_sessions"] + 1 if continuous else 1,
                "phase": phase, "status": status}
            # Carry a continuous phase across the beginning of the retained window.
            if index == 0 and old.get("last_seen", "") >= day:
                for field, key in (("phase_started", "phase"), ("status_started", "status")):
                    if old.get(key) == tracking[ticker][key] and old.get(field, "9999") < day:
                        tracking[ticker][field] = old[field]
    # Small tombstones retain first-seen dates when a name disappears from the screen.
    # Bound them separately from the daily observations (one year / 10,000 names).
    floor = (date.fromisoformat(current_session["date"]) - timedelta(days=366)).isoformat()
    for ticker, old in old_tracking.items():
        if ticker not in tracking and floor <= old.get("last_seen", "") <= current_session["date"]:
            tracking[ticker] = {key: old[key] for key in ("first_seen", "last_seen", "phase_started", "status_started", "consecutive_sessions", "phase", "status") if key in old}
    # Preserve counts across retention rollover, without counting same-day reruns twice.
    for ticker, item in tracking.items():
        old = old_tracking.get(ticker, {})
        if item["last_seen"] == current_session["date"] and prior_session:
            if old.get("last_seen") == current_session["date"]:
                item["consecutive_sessions"] = max(item["consecutive_sessions"], old.get("consecutive_sessions", 1))
            elif old.get("last_seen") == prior_session["date"] and prior_session["date"] < current_session["date"]:
                item["consecutive_sessions"] = max(item["consecutive_sessions"], old.get("consecutive_sessions", 0) + 1)
    tracking = dict(sorted(tracking.items(), key=lambda pair: pair[1]["last_seen"], reverse=True)[:10000])
    result = {"schema_version": 1, "retention_sessions": max_sessions, "sessions": sessions, "tracking": tracking}
    write(current, "data/common/scan-history.json", result)
    manifest = read(current, "manifest.json")
    previous_dates = [session for session in sessions if session["date"] < current_session["date"]]
    manifest["historySessions"] = len(sessions)
    manifest["comparisonRun"] = previous_dates[-1]["run_id"] if previous_dates else None
    manifest["totalDataBytes"] = sum(path.stat().st_size for path in (current / "data").rglob("*") if path.is_file())
    (current / "manifest.json").write_text(json.dumps(manifest, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--sessions", type=int, default=60)
    args = parser.parse_args()
    history = merge_history(args.current, args.previous, args.sessions)
    print(json.dumps({"retained_sessions": len(history["sessions"]), "tracked_tickers": len(history["tracking"])}))


if __name__ == "__main__":
    main()
