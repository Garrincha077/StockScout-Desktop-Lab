"""Run one pre-registered setup replay from opportunity caches and price paths.

Example (the DuckDB scan that produced the cache must have used a copied store):

    PYTHONPATH=src .venv/Scripts/python.exe scripts/run_setup_experiment.py \
        --spec docs/prereg/tight_breakout_setup_lab_v1.json \
        --cache reports_benchmark/tight_lab.json.gz \
        --paths reports_benchmark/tight_lab.paths.json.gz \
        --out reports_benchmark/tight_breakout_pilot

This script has no grid-search flags by design. It validates the fixed
allowlist specification before it reads data, then emits JSON and Markdown
evidence only. It cannot alter production ranking.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
from typing import Any

from stock_scout.backtest.setup_experiment import (
    ExperimentSpec,
    markdown_report,
    run_experiment,
)
from stock_scout.backtest.signal_cache import read_cache


def _load_spec(path: Path) -> ExperimentSpec:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid experiment JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("experiment specification must be a JSON object")
    return ExperimentSpec.from_mapping(value)


def _load_paths(path: Path) -> tuple[dict[str, list[float]], dict[str, float]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        value = json.load(fh)
    paths = value.get("paths") or {}
    entries = value.get("entries") or {}
    if not isinstance(paths, dict) or not isinstance(entries, dict):
        raise ValueError(f"path sidecar {path} has invalid paths/entries blocks")
    return paths, entries


def _merge_mapping(target: dict[str, Any], incoming: dict[str, Any], label: str) -> None:
    overlap = set(target) & set(incoming)
    if overlap:
        raise ValueError(f"duplicate {label} key across inputs: {sorted(overlap)[0]}")
    target.update(incoming)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True, type=Path, help="fixed pre-registered experiment JSON")
    ap.add_argument("--cache", required=True, action="append", type=Path, help="opportunity cache; repeat for windows")
    ap.add_argument("--paths", required=True, action="append", type=Path, help="matching path sidecar; repeat for windows")
    ap.add_argument("--out", required=True, type=Path, help="output stem, without .json/.md")
    args = ap.parse_args()
    if len(args.cache) != len(args.paths):
        ap.error("pass exactly one --paths file for each --cache file")

    spec = _load_spec(args.spec)
    preregistration = Path(spec.preregistration)
    if not preregistration.is_file():
        raise ValueError(f"pre-registration must exist before a replay: {preregistration}")

    opportunities: list[dict[str, Any]] = []
    paths: dict[str, list[float]] = {}
    entries: dict[str, float] = {}
    for cache_path, path_path in zip(args.cache, args.paths, strict=True):
        cache = read_cache(cache_path, include_opportunities=True)
        cache_opportunities = cache["opportunities"]
        if not cache_opportunities:
            raise ValueError(
                f"{cache_path} has no opportunity evaluations; run a new point-in-time backtest cache first"
            )
        opportunities.extend(cache_opportunities)
        path_values, entry_values = _load_paths(path_path)
        _merge_mapping(paths, path_values, "path")
        _merge_mapping(entries, entry_values, "entry")

    report = run_experiment(spec, opportunities, paths, entries)
    report["input"]["cache_files"] = [str(path) for path in args.cache]
    report["input"]["path_files"] = [str(path) for path in args.paths]
    out_json = args.out.with_suffix(".json")
    out_md = args.out.with_suffix(".md")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    out_md.write_text(markdown_report(report), encoding="utf-8")
    print(f"wrote {out_json}")
    print(f"wrote {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
