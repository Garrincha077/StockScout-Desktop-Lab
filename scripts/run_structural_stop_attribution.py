"""Run the preregistered structural-stop capacity-attribution study.

The runner reuses the frozen primary-detector replayer.  It is read-only
against an isolated DuckDB copy and never scans, rescales rankings, rewrites
reports, changes detectors, or changes production rules.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from run_tactical_stop_backtest import (
    ENTRY_CLOSE_TOLERANCE,
    CopiedMarket,
    PrimaryReplayer,
    _hash_file,
    _pairs,
    _process_cache,
)

from stock_scout.backtest.structural_stop_attribution import (
    build_structural_stop_attribution_report,
    markdown_structural_stop_attribution_report,
)
from stock_scout.config.loader import load_config
from stock_scout.data.market_store import market_store_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, type=Path, help="YAML pointing to a copied DuckDB store")
    parser.add_argument("--is-cache", action="append", type=Path, required=True)
    parser.add_argument("--is-path", action="append", type=Path, required=True)
    parser.add_argument("--oos-cache", action="append", type=Path, required=True)
    parser.add_argument("--oos-path", action="append", type=Path, required=True)
    parser.add_argument("--out", required=True, type=Path, help="new output stem, without .json/.md")
    args = parser.parse_args()

    settings = load_config(args.config)
    copied_path = market_store_path(settings).resolve()
    live_path = market_store_path(load_config()).resolve()
    if copied_path == live_path:
        raise ValueError("refusing live DuckDB: --config must resolve to an isolated market-store copy")
    if not copied_path.is_file():
        raise ValueError(f"copied DuckDB does not exist: {copied_path}")

    market = CopiedMarket(settings)
    try:
        replayer = PrimaryReplayer(settings, market)
        seen: set[tuple[str, str]] = set()
        points_by_block: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
        skipped: dict[str, Counter[str]] = {"is": Counter(), "oos": Counter()}
        inputs: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
        for block, pairs in (
            ("is", _pairs(args.is_cache, args.is_path, "is")),
            ("oos", _pairs(args.oos_cache, args.oos_path, "oos")),
        ):
            for cache_path, path_path in pairs:
                points, counts, source = _process_cache(
                    block=block,
                    cache_path=cache_path,
                    path_path=path_path,
                    replayer=replayer,
                    seen_keys=seen,
                )
                points_by_block[block].extend(points)
                skipped[block].update(counts)
                inputs[block].append(source)
        summary = {
            "copied_duckdb": str(copied_path),
            "copied_duckdb_sha256": _hash_file(copied_path),
            "config": str(args.config),
            "entry_close_tolerance": ENTRY_CLOSE_TOLERANCE,
            "windows": inputs,
            "replay_exclusions": {block: dict(sorted(counts.items())) for block, counts in skipped.items()},
            "entry_ready_after_replay": {block: len(points) for block, points in points_by_block.items()},
        }
        report = build_structural_stop_attribution_report(
            points_by_block=points_by_block,
            input_summary=summary,
        )
    finally:
        market.close()

    output_json = args.out.with_suffix(".json")
    output_markdown = args.out.with_suffix(".md")
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    output_markdown.write_text(markdown_structural_stop_attribution_report(report), encoding="utf-8")
    print(f"wrote {output_json}")
    print(f"wrote {output_markdown}")
    print(f"hypothesis: {report['hypothesis']['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
