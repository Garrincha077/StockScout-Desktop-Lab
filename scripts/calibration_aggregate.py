"""Aggregate multiple calibration JSON reports into one evidence summary."""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError):
        pass

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from stock_scout.backtest.report_aggregate import (  # noqa: E402
    aggregate_calibration_reports,
    calibration_aggregate_markdown,
)


def _expand_inputs(patterns: list[str]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for pattern in patterns:
        matches = glob.glob(pattern)
        if not matches:
            matches = [pattern]
        for match in matches:
            path = Path(match)
            if not path.exists() or path.suffix.lower() != ".json":
                continue
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(path)
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "inputs",
        nargs="*",
        help="Calibration JSON files or glob patterns. Default: reports/calibration/*.json",
    )
    ap.add_argument("--out", default=None, help="Output JSON path. Default: reports/calibration/aggregate_latest.json")
    ap.add_argument("--min-sample", type=int, default=100, help="Minimum sample for release-grade evidence")
    ap.add_argument("--max-md-rows", type=int, default=12, help="Rows per markdown section")
    args = ap.parse_args()

    patterns = args.inputs or [str(ROOT / "reports" / "calibration" / "*.json")]
    paths = _expand_inputs(patterns)
    if not paths:
        print("No calibration JSON files found.", file=sys.stderr)
        return 1

    aggregate = aggregate_calibration_reports(paths, min_sample=args.min_sample)
    out_path = Path(args.out) if args.out else ROOT / "reports" / "calibration" / "aggregate_latest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(aggregate, indent=2), encoding="utf-8")
    md_path = out_path.with_suffix(".md")
    md_path.write_text(
        calibration_aggregate_markdown(aggregate, max_rows_per_section=args.max_md_rows),
        encoding="utf-8",
    )
    print(f"== aggregated {aggregate.get('source_count')} reports")
    print(f"== wrote {out_path}")
    print(f"== wrote {md_path}")
    for rec in (aggregate.get("recommendations") or [])[:10]:
        print(
            f"  {rec.get('status'):24s} {rec.get('section')}:{rec.get('key')} "
            f"obj={rec.get('objective_excess_mean_pct')} "
            f"3m={rec.get('excess_3m')} 6m={rec.get('excess_6m')} "
            f"runs={rec.get('runs_both_excess_positive')}/{rec.get('runs_present')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

