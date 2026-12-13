"""Fail fast when the finished mobile candidate report lacks session-dated chart bars.

This uses the read-only market store that is copied at export. Successful
provider requests alone do NOT establish completed-session data freshness.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import duckdb
import pandas as pd

from stock_scout.mobile_policy import MIN_CANDIDATE_FRESH_PCT, MIN_CANDIDATE_FRESH_RATIO


def record_freshness(report_dir: Path, status: dict) -> None:
    proof = {"schemaVersion": "stockscout-candidate-freshness/v1", **status,
             "candidateSha256": hashlib.sha256((report_dir / "candidates.json").read_bytes()).hexdigest(),
             "eligible": status["fresh"] / status["candidates"] >= MIN_CANDIDATE_FRESH_RATIO}
    target = report_dir / "mobile_candidate_freshness.json"
    if target.is_symlink():
        raise ValueError("invalid_freshness_marker")
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(proof, indent=2), encoding="utf-8")
    temporary.replace(target)


def verified_freshness(report_dir: Path, session: str, candidate_count: int) -> bool:
    """Bind a cached ranking to its successful audit, not later store updates."""
    marker = report_dir / "mobile_candidate_freshness.json"
    candidates = report_dir / "candidates.json"
    if marker.is_symlink() or candidates.is_symlink() or not marker.is_file() or not candidates.is_file():
        return False
    proof = json.loads(marker.read_text(encoding="utf-8"))
    fresh = proof.get("fresh")
    return bool(proof.get("schemaVersion") == "stockscout-candidate-freshness/v1"
                and proof.get("eligible") is True and proof.get("session") == session
                and proof.get("candidates") == candidate_count
                and isinstance(fresh, int) and not isinstance(fresh, bool)
                and candidate_count > 0 and 0 <= fresh <= candidate_count and fresh / candidate_count >= MIN_CANDIDATE_FRESH_RATIO
                and proof.get("candidateSha256") == hashlib.sha256(candidates.read_bytes()).hexdigest())


def candidate_freshness(report_dir: Path, market_db: Path, session: str) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", session):
        raise ValueError("invalid_session")
    date = pd.Timestamp(session).date()
    if date.isoformat() != session:
        raise ValueError("invalid_session")
    if not report_dir.is_dir() or report_dir.is_symlink():
        raise ValueError("invalid_report_dir")
    candidates = json.loads((report_dir / "candidates.json").read_text(encoding="utf-8"))
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("empty_candidates")
    tickers = [row.get("ticker") for row in candidates if isinstance(row, dict)]
    if (len(tickers) != len(candidates) or len(tickers) != len(set(tickers))
            or any(not isinstance(t, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", t) for t in tickers)):
        raise ValueError("invalid_candidate_tickers")
    with duckdb.connect(str(market_db), read_only=True) as db:
        db.register("mobile_candidates_for_freshness", pd.DataFrame({"ticker": tickers}))
        rows = db.execute("""
            SELECT t.ticker, max(p.date) AS last_date
            FROM mobile_candidates_for_freshness t
            LEFT JOIN ohlcv_daily p ON p.ticker = t.ticker AND p.date <= CAST(? AS DATE)
            GROUP BY t.ticker
        """, [session]).fetchall()
    old = sorted(t for t, last in rows if last is None or last < date)
    fresh_count = len(tickers) - len(old)
    return {"session": session, "candidates": len(tickers), "fresh": fresh_count,
            "staleOrMissing": len(old), "freshPct": round(100 * fresh_count / len(tickers), 2),
            "staleExamples": old[:20], "minimumFreshPct": MIN_CANDIDATE_FRESH_PCT}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--market-db", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--status-file", type=Path, help="Record the actual failed release gate in Actions diagnostics")
    args = parser.parse_args()
    try:
        status = candidate_freshness(args.report_dir, args.market_db, args.session)
        record_freshness(args.report_dir, status)
    except Exception as error:
        if args.status_file:
            try:
                state = json.loads(args.status_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            state.update(status="failed", releaseEligible=False, reason="candidate_freshness_unavailable",
                         errorType=type(error).__name__)
            args.status_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
        print(json.dumps({"status": "blocked", "reason": "candidate_freshness_unavailable",
                          "errorType": type(error).__name__}), flush=True)
        return 1
    print(json.dumps(status, separators=(",", ":")), flush=True)
    blocked = status["fresh"] / status["candidates"] < MIN_CANDIDATE_FRESH_RATIO
    if args.status_file:
        state = json.loads(args.status_file.read_text(encoding="utf-8"))
        state["candidateFreshness"] = status
        if blocked:
            state.update(status="failed", releaseEligible=False, reason="candidate_session_freshness_below_95")
        args.status_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    if blocked:
        print("BLOCKED: candidate market-store freshness below 95%; must fetch fresh session bars and rerank", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
