"""Run the fixed MA Cluster RVOL Thrust pilot from a point-in-time cache.

The selection rules live in the pre-registered JSON, not in command-line
flags.  This is intentionally evidence-only: it cannot change scan ranking,
detector configuration or a tactical stop.
"""
from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean
from typing import Any

from stock_scout.backtest.exits import HORIZON_BARS
from stock_scout.backtest.signal_cache import read_cache
from stock_scout.scoring.risk_levels import clamp_invalidation

SETUP_ID = "ma_cluster_rvol_thrust"
SOURCE_SETUP = "ma_cluster_volume_breakout"
DEFAULT_HORIZONS = ("3m", "6m")
# The market store has ticker rather than issuer identifiers.  This fixed,
# pre-declared map prevents the known US dual-class pairs from counting twice
# in the confirmation run.  It is never inferred from outcomes.
ISSUER_ALIASES = {
    "GOOG": "ALPHABET",
    "GOOGL": "ALPHABET",
    "FOX": "FOX",
    "FOXA": "FOX",
    "NWS": "NEWS_CORP",
    "NWSA": "NEWS_CORP",
}


def _float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _load_spec(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    expected = {
        "experiment_id", "preregistration", "setup_id", "parameters",
        "train_end", "oos_start", "purge_calendar_days", "rs_match_tolerance", "horizons", "issuer_dedupe",
    }
    if not isinstance(value, dict) or set(value) - expected:
        raise ValueError("invalid MA-cluster pilot specification")
    if value.get("setup_id") != SETUP_ID:
        raise ValueError(f"pilot setup_id must be {SETUP_ID!r}")
    if not Path(str(value.get("preregistration", ""))).is_file():
        raise ValueError("pre-registration must exist before replay")
    parameters = value.get("parameters")
    if not isinstance(parameters, dict) or set(parameters) != {"max_tier"}:
        raise ValueError("pilot parameters must contain only max_tier")
    max_tier = int(parameters["max_tier"])
    if max_tier not in {1, 2, 3}:
        raise ValueError("max_tier must be 1, 2, or 3")
    horizons = tuple(str(item) for item in value.get("horizons", DEFAULT_HORIZONS))
    if not horizons or any(item not in HORIZON_BARS for item in horizons):
        raise ValueError("invalid horizons")
    if date.fromisoformat(str(value["train_end"])) >= date.fromisoformat(str(value["oos_start"])):
        raise ValueError("train_end must precede oos_start")
    if int(value.get("purge_calendar_days", 0)) < max(HORIZON_BARS.values()):
        raise ValueError("purge must cover the maximum path horizon")
    return value


def _assessment(raw: Mapping[str, Any], *, max_tier: int | None) -> dict[str, Any] | None:
    options: list[dict[str, Any]] = []
    for key, timeframe in (("ma_cluster_thrust_daily", "daily"), ("ma_cluster_thrust_weekly", "weekly")):
        value = raw.get(key)
        if not isinstance(value, Mapping) or value.get("available") is not True:
            continue
        tier = value.get("tier")
        if max_tier is not None and (not isinstance(tier, int) or tier > max_tier):
            continue
        stop = _float(value.get("research_stop_level"))
        if stop is None or stop <= 0:
            continue
        options.append({**dict(value), "timeframe": timeframe})
    if not options:
        return None
    return min(
        options,
        key=lambda value: (
            int(value.get("tier")) if isinstance(value.get("tier"), int) else 99,
            -float(value.get("nearest_score") or 0.0),
            str(value["timeframe"]),
        ),
    )


def _r_values(path: list[float] | None, entry: float | None, stop: float | None, horizons: tuple[str, ...]) -> tuple[dict[str, float | None], dict[str, bool]]:
    if not path or entry is None or entry <= 0 or stop is None:
        return ({horizon: None for horizon in horizons}, {horizon: False for horizon in horizons})
    bounded_stop = clamp_invalidation(entry, stop)
    if bounded_stop is None or bounded_stop >= entry:
        return ({horizon: None for horizon in horizons}, {horizon: False for horizon in horizons})
    risk = (entry - bounded_stop) / entry
    if risk <= 0:
        return ({horizon: None for horizon in horizons}, {horizon: False for horizon in horizons})
    stop_ratio = bounded_stop / entry
    values: dict[str, float | None] = {}
    stopped: dict[str, bool] = {}
    for horizon in horizons:
        bars = HORIZON_BARS[horizon]
        if len(path) < bars:
            values[horizon], stopped[horizon] = None, False
            continue
        breach = next((ratio for ratio in path[:bars] if ratio <= stop_ratio), None)
        values[horizon] = round(((breach if breach is not None else path[bars - 1]) - 1.0) / risk, 6)
        stopped[horizon] = breach is not None
    return values, stopped


def _block(as_of: str, spec: Mapping[str, Any]) -> str | None:
    current = date.fromisoformat(as_of)
    oos_start = date.fromisoformat(str(spec["oos_start"]))
    if current >= oos_start:
        return "oos"
    if current > date.fromisoformat(str(spec["train_end"])):
        return None
    if current >= oos_start - timedelta(days=int(spec["purge_calendar_days"])):
        return None
    return "is"


def _controls(selected: list[dict[str, Any]], pool: list[dict[str, Any]], tolerance: float) -> tuple[list[dict[str, Any]], int]:
    selected_keys = {(row["ticker"], row["date"]) for row in selected}
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pool:
        if row["r_eligible"] and (row["ticker"], row["date"]) not in selected_keys:
            by_date[row["date"]].append(row)
    used: set[tuple[str, str]] = set()
    matches: list[dict[str, Any]] = []
    missing = 0
    for pick in sorted(selected, key=lambda row: (row["date"], row["ticker"])):
        rs = pick["rs_rating"]
        if rs is None:
            missing += 1
            continue
        available = [
            row for row in by_date[pick["date"]]
            if (row["ticker"], row["date"]) not in used
            and row["rs_rating"] is not None
            and abs(float(row["rs_rating"]) - rs) <= tolerance
        ]
        if not available:
            missing += 1
            continue
        match = min(available, key=lambda row: (abs(float(row["rs_rating"]) - rs), row["ticker"]))
        used.add((match["ticker"], match["date"]))
        matches.append(match)
    return matches, missing


def _mean(values: list[float | None]) -> float | None:
    valid = [value for value in values if value is not None]
    return round(fmean(valid), 4) if valid else None


def _summary(selected: list[dict[str, Any]], controls: list[dict[str, Any]], missing: int, universe: int, horizons: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "coverage": {
            "universe_opportunities": universe,
            "selected": len(selected),
            "selected_pct": round(len(selected) / universe * 100.0, 3) if universe else 0.0,
            "eligible_for_r": sum(row["r_eligible"] for row in selected),
        },
        "unmatched_rs_controls": missing,
        "horizons": {},
    }
    for horizon in horizons:
        selected_mean = _mean([row["r"][horizon] for row in selected])
        control_mean = _mean([row["r"][horizon] for row in controls])
        stops = [row["stopped"][horizon] for row in selected if row["r"][horizon] is not None]
        out["horizons"][horizon] = {
            "n": sum(row["r"][horizon] is not None for row in selected),
            "mean_r": selected_mean,
            "control_n": sum(row["r"][horizon] is not None for row in controls),
            "mean_r_excess_vs_rs_control": round(selected_mean - control_mean, 4) if selected_mean is not None and control_mean is not None else None,
            "stop_out_rate": round(sum(stops) / len(stops), 4) if stops else None,
        }
    return out


def _dedupe_issuers(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Retain one deterministic share class per issuer/date before controls."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        issuer = ISSUER_ALIASES.get(row["ticker"], row["ticker"])
        groups[(row["date"], issuer)].append(row)
    retained = [
        min(
            values,
            key=lambda row: (
                0 if row["selected"] else 1,
                int(row["tier"]) if row["tier"] is not None else 99,
                -float(row.get("nearest_score") or 0.0),
                row["ticker"],
            ),
        )
        for values in groups.values()
    ]
    return retained, len(rows) - len(retained)


def run(spec: Mapping[str, Any], opportunities: list[Mapping[str, Any]], paths: Mapping[str, list[float]], entries: Mapping[str, float]) -> dict[str, Any]:
    max_tier = int(spec["parameters"]["max_tier"])
    horizons = tuple(str(value) for value in spec["horizons"])
    blocks: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
    discarded = 0
    for opportunity in opportunities:
        ticker, as_of = str(opportunity.get("ticker")), str(opportunity.get("date"))
        target_block = _block(as_of, spec)
        if target_block is None:
            discarded += 1
            continue
        evaluation = (opportunity.get("setup_evaluations") or {}).get(SOURCE_SETUP) or {}
        raw = evaluation.get("raw_features") if isinstance(evaluation, Mapping) else None
        if not isinstance(raw, Mapping):
            continue
        available = _assessment(raw, max_tier=None)
        if available is None:
            continue
        selected = _assessment(raw, max_tier=max_tier)
        key = str(opportunity.get("path_key") or f"{ticker}|{as_of}")
        entry = _float(entries.get(key))
        r, stopped = _r_values(paths.get(key), entry, _float(available.get("research_stop_level")), horizons)
        blocks[target_block].append({
            "ticker": ticker, "date": as_of, "path_key": key,
            "rs_rating": _float(opportunity.get("rs_rating")),
            "selected": selected is not None,
            "tier": selected.get("tier") if selected is not None else None,
            "timeframe": selected.get("timeframe") if selected is not None else None,
            "nearest_score": selected.get("nearest_score") if selected is not None else available.get("nearest_score"),
            "r": r, "stopped": stopped,
            "r_eligible": any(value is not None for value in r.values()),
        })

    report_blocks: dict[str, Any] = {}
    for name, rows in blocks.items():
        duplicate_share_classes = 0
        if bool(spec.get("issuer_dedupe", False)):
            rows, duplicate_share_classes = _dedupe_issuers(rows)
        picks = [row for row in rows if row["selected"]]
        matches, missing = _controls(picks, rows, float(spec["rs_match_tolerance"]))
        by_tier: dict[str, Any] = {}
        non_selected = [row for row in rows if not row["selected"]]
        for tier in range(1, max_tier + 1):
            tier_picks = [row for row in picks if row["tier"] == tier]
            tier_controls, tier_missing = _controls(
                tier_picks,
                non_selected,
                float(spec["rs_match_tolerance"]),
            )
            by_tier[str(tier)] = _summary(
                tier_picks, tier_controls, tier_missing, len(rows), horizons
            )
        report_blocks[name] = {
            "primary": _summary(picks, matches, missing, len(rows), horizons),
            "issuer_share_class_rows_removed": duplicate_share_classes,
            "by_tier": by_tier,
            "examples": sorted(picks, key=lambda row: (int(row["tier"]), row["date"], row["ticker"]))[:10],
        }
    return {
        "experiment": dict(spec),
        "method": {
            "outcome": "close-exit mean R; breaching close realizes the static research stop",
            "control": "same-date, non-selected nearest-RS match without replacement",
            "join_key": "(ticker, date)",
            "ranking_change": "none; pilot evidence only",
        },
        "input": {"opportunities_seen": len(opportunities), "discarded_by_temporal_or_purged_split": discarded, "paths_available": len(paths)},
        "blocks": report_blocks,
    }


def _markdown(report: Mapping[str, Any]) -> str:
    exp = report["experiment"]
    lines = [
        f"# Setup experiment: {exp['experiment_id']}", "",
        f"- Pre-registration: `{exp['preregistration']}`",
        f"- Fixed tiers: 1 through {exp['parameters']['max_tier']}; daily or weekly.",
        f"- Split: IS through {exp['train_end']}; OOS from {exp['oos_start']}; purge {exp['purge_calendar_days']} days.",
        "- Pilot evidence only; this does not modify ranking or a production stop.",
    ]
    for name, block in report["blocks"].items():
        summary = block["primary"]
        lines.extend(("", f"## {name.upper()}", "", "| arm | selected / MA-data eligible | 3m mean R | 3m RS-control excess | 3m stop-out | 6m mean R | 6m RS-control excess | 6m stop-out |", "|---|---:|---:|---:|---:|---:|---:|---:|"))
        h3, h6 = summary["horizons"].get("3m", {}), summary["horizons"].get("6m", {})
        coverage = summary["coverage"]
        lines.append(f"| Tier 1-{exp['parameters']['max_tier']} | {coverage['selected']}/{coverage['universe_opportunities']} ({coverage['selected_pct']}%) | {h3.get('mean_r')} | {h3.get('mean_r_excess_vs_rs_control')} | {h3.get('stop_out_rate')} | {h6.get('mean_r')} | {h6.get('mean_r_excess_vs_rs_control')} | {h6.get('stop_out_rate')} |")
        lines.append(f"- Unmatched RS controls: {summary['unmatched_rs_controls']}")
        if block["examples"]:
            lines.append("- Examples: " + ", ".join(f"{row['ticker']} ({row['date']}, T{row['tier']} {row['timeframe']})" for row in block["examples"][:5]))
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", required=True, type=Path)
    ap.add_argument("--cache", required=True, type=Path)
    ap.add_argument("--paths", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    spec = _load_spec(args.spec)
    cache = read_cache(args.cache, include_opportunities=True)
    with gzip.open(args.paths, "rt", encoding="utf-8") as fh:
        sidecar = json.load(fh)
    paths, entries = sidecar.get("paths"), sidecar.get("entries")
    if not isinstance(paths, dict) or not isinstance(entries, dict):
        raise ValueError("invalid path sidecar")
    report = run(spec, cache["opportunities"], paths, entries)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    args.out.with_suffix(".md").write_text(_markdown(report), encoding="utf-8")
    print(f"wrote {args.out.with_suffix('.json')}")
    print(f"wrote {args.out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
