"""Bounded owner-only financial refresh after the unchanged stock ranking."""
import argparse
import csv
import json
import os
from datetime import date
from pathlib import Path
from uuid import uuid4
from datetime import UTC, datetime

from stock_scout.pipeline.mobile_fmp import write_json
from stock_scout.pipeline.mobile_fundamentals import enrich, SCHEMA


def swing_priority(data: dict) -> list[str]:
    """Union of the seven default screens, including freshness, scope and benchmark gates."""
    selected = []
    benchmark = data.get("benchmarks", {}).get("SPY", {})
    session = data.get("sessionDate")
    down_day = benchmark.get("asOf") == session and benchmark.get("return1dPct") is not None and benchmark["return1dPct"] <= -1
    for row in data.get("rows", []):
        if row.get("quality", {}).get("status") != "fresh" or row.get("asOf") != session or row.get("securityType") not in ("common", "adr"):
            continue
        if (row.get("close") or 0) < 5 or (row.get("avgDollarVolume20") or 0) < 5e6:
            continue
        up = (row.get("return1dPct") or 0) > 0
        beta = (row.get("beta252SPY") or 0) > 1
        if (up and (row.get("rvol20") or 0) >= 2 or
                row.get("securityType") == "common" and (row.get("ytdReturnPct") or 0) > 100 or
                (row.get("gapPct") or 0) > 3 or row.get("new52WeekHigh") is True and beta or
                down_day and up and beta):
            selected.append(row["ticker"])
    return list(dict.fromkeys(selected))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--report-dir", type=Path, required=True)
    p.add_argument("--session", type=date.fromisoformat, required=True)
    p.add_argument("--limit", type=int, default=600)
    p.add_argument("--time-budget", type=int, default=1200)
    p.add_argument("--no-refresh", action="store_true", help="Export cached references without provider requests")
    p.add_argument("--cache", type=Path, default=Path("data/mobile-fundamentals.json"))
    p.add_argument("--ledger", type=Path, default=Path("data/mobile-fmp.json"))
    p.add_argument("--output", type=Path, default=Path("work/fundamentals-private.json"))
    args = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    if "StockScout Desktop Mobile Lab" not in (root / "AGENTS.md").read_text(encoding="utf-8"):
        raise ValueError("requires_isolated_mobile_lab")
    def resolve(path):
        return (root / path).resolve() if not path.is_absolute() else path.resolve()
    report, target, cache, ledger = map(resolve, (args.report_dir, args.output, args.cache, args.ledger))
    if not report.is_relative_to(root / "reports") or not target.is_relative_to(root / "work"):
        raise ValueError("private_paths_outside_isolated_lab")
    if not cache.is_relative_to(root / "data") or not ledger.is_relative_to(root / "data"):
        raise ValueError("private_cache_outside_isolated_lab")
    if not cache.name.startswith("mobile-fundamentals") or not ledger.name.startswith("mobile-fmp"):
        raise ValueError("private_cache_requires_ignored_names")
    if target.suffix != ".json" or cache.suffix != ".json" or ledger.suffix != ".json":
        raise ValueError("private_paths_require_json")
    universe = json.loads((report / "swing-universe.json").read_text(encoding="utf-8"))
    if universe.get("schemaVersion") != "stockscout-swing-universe/v1" or universe.get("sessionDate") != args.session.isoformat():
        raise ValueError("universe_session_mismatch")
    tickers = universe.get("tickers", [])
    with (report / "candidates.csv").open(encoding="utf-8-sig", newline="") as f:
        priority = [r["ticker"] for r in csv.DictReader(f)]
    swing = report / "swing.json"
    if swing.exists():
        data = json.loads(swing.read_text(encoding="utf-8"))
        if data.get("sessionDate") == args.session.isoformat():
            priority.extend(swing_priority(data))
    try:
        result = enrich(cache, ledger, tickers, priority, args.session, key=os.environ.get("FMP_API_KEY", ""),
                        limit=args.limit, time_budget=args.time_budget, refresh=not args.no_refresh)
    except (ValueError, OSError):
        if not args.no_refresh:
            raise
        # A corrupt/missing private cache cannot prevent a healthy public recovery publication.
        result = {"schemaVersion": SCHEMA, "sessionDate": args.session.isoformat(), "generatedAt": datetime.now(UTC).isoformat(),
                  "dataVersion": str(uuid4()), "rows": [], "details": {}, "coverage": {"universe": len(set(tickers)), "observed": 0,
                  "missing": len(set(tickers)), "refreshed": 0, "growthComplete": 0, "valueComplete": 0}, "stopReason": "cache_unreadable"}
    write_json(target, result)
    print(json.dumps({"coverage": result["coverage"], "status": result["stopReason"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Provider exceptions can include credential-bearing URLs; never log their text or traceback.
        print(json.dumps({"status": "fundamental_refresh_failed"}), flush=True)
        raise SystemExit(1) from None
