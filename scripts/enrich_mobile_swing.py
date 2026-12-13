"""Create a run-scoped Swing snapshot in the isolated, keyless mobile lab."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from stock_scout.config.loader import load_config
from stock_scout.pipeline.mobile_swing import enrich_mobile_swing, unavailable_swing, _write_json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--time-budget", type=float, default=1200)
    network = parser.add_mutually_exclusive_group()
    network.add_argument("--refresh", action="store_true")
    network.add_argument("--no-refresh", action="store_true")
    args = parser.parse_args()
    settings = load_config(args.config)
    root = settings.project_root.resolve()
    marker = root / "AGENTS.md"
    if not marker.is_file() or "StockScout Desktop Mobile Lab" not in marker.read_text(encoding="utf-8"):
        raise ValueError("requires_isolated_mobile_lab")
    report_dir = args.report_dir.resolve()
    if not report_dir.is_relative_to((root / settings.reports.output_dir).resolve()):
        raise ValueError("swing_report_outside_isolated_reports")
    try:
        payload = enrich_mobile_swing(settings, args.session, report_dir,
                                       refresh=args.refresh and not args.no_refresh,
                                       time_budget_seconds=args.time_budget)
    except Exception as error:
        # A supplementary screen cannot invalidate the already finished stock scan.
        payload = unavailable_swing(args.session, type(error).__name__)
        _write_json(report_dir / "swing.json", payload)
    print(json.dumps({"sessionDate": payload["sessionDate"], "coverage": payload["coverage"],
                      "refresh": payload.get("refresh")}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
