"""Optional individual-use FMP enrichment; public reports contain status only."""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import date
from pathlib import Path

from stock_scout.config.loader import load_config
from stock_scout.pipeline.mobile_fmp import enrich_mobile_fmp, write_json


def report_tickers(report: Path) -> list[str]:
    """Resume over the same isolated run universe; never invoke the scanner."""
    names = []
    candidates = report / "candidates.csv"
    if candidates.is_file():
        with candidates.open(encoding="utf-8-sig", newline="") as handle:
            names.extend(row.get("ticker", "") for row in csv.DictReader(handle))
    registry = report / "swing-universe.json"
    if registry.is_file():
        payload = json.loads(registry.read_text(encoding="utf-8"))
        names.extend(payload.get("tickers", []))
    return list(dict.fromkeys(names))


def prioritise_tickers(names: list[str], priority: str) -> list[str]:
    """Prioritise verified accessible references within the existing universe."""
    selected = list(dict.fromkeys(t.strip().upper() for t in priority.split(",") if t.strip().upper() in names))
    return selected + [name for name in names if name not in selected]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--daily-calls", type=int, default=100)
    parser.add_argument("--no-income", action="store_true", help="Profile + IPO reference only; avoid inaccessible statements")
    parser.add_argument("--tickers", help="Optional comma-separated priority list for a small private test")
    parser.add_argument("--priority-tickers", default="AAPL,ROKU", help="Accessible reference probes first, within the same universe; remaining names retain scan order")
    parser.add_argument("--private-export", type=Path, help="Write owner-only browser import under ignored data/ or work/")
    args = parser.parse_args()
    settings = load_config(args.config)
    root = settings.project_root.resolve()
    marker = root / "AGENTS.md"
    if not marker.is_file() or "StockScout Desktop Mobile Lab" not in marker.read_text(encoding="utf-8"):
        raise ValueError("requires_isolated_mobile_lab")
    report = args.report_dir.resolve()
    if not report.is_relative_to((root / settings.reports.output_dir).resolve()):
        raise ValueError("fmp_report_outside_isolated_reports")
    if args.private_export:
        target = args.private_export.resolve()
        allowed_work = target.is_relative_to(root / "work")
        allowed_cache = target.parent == root / "data" and target.name.startswith("mobile-fmp") and target.suffix == ".json"
        if not allowed_work and not allowed_cache:
            raise ValueError("fmp_private_export_requires_ignored_location")
    names = args.tickers.split(",") if args.tickers else report_tickers(report)
    names = prioritise_tickers(names, args.priority_tickers)
    status, imported = enrich_mobile_fmp(root / "data" / "mobile-fmp.json", names, args.session,
                                         api_key=os.environ.get("FMP_API_KEY", "").strip(),
                                         refresh=args.refresh, daily_calls=args.daily_calls,
                                         include_income=not args.no_income)
    write_json(report / "fmp-status.json", status)
    if args.private_export:
        write_json(args.private_export.resolve(), imported)
    # Safe status vocabulary and aggregate counts; no provider values or URL.
    print(json.dumps(status, allow_nan=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
