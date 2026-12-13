from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PRIMARY_HORIZONS = ("3m", "6m")
DEFAULT_SECTIONS = (
    "by_primary_setup",
    "by_any_triggered_setup",
    "by_actionability",
    "by_accumulation_phase",
    "by_long_base_phase",
    "by_long_base_context",
    "by_rwb_squeeze_phase",
    "by_rwb_band_width",
    "by_rwb_thrust_rel_volume",
    "by_rwb_prior_attempts",
    "by_rwb_trendline_breakout",
    "by_ema_stack_phase",
    "by_ema_stack_width",
    "by_ema_stack_thrust_rel_volume",
    "by_ema_stack_coil_bars_ago",
    "by_launch_30w_slope_state",
    "focus_topk_current",
)


def _clean_float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _clean_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _weighted_avg(total: float, weight: int) -> float | None:
    if weight <= 0:
        return None
    return round(total / weight, 2)


def _status_for_entry(entry: dict[str, Any], *, min_sample: int, source_count: int) -> str:
    h3 = entry["horizons"].get("3m", {})
    h6 = entry["horizons"].get("6m", {})
    n_min = min(_clean_int(h3.get("n")), _clean_int(h6.get("n")))
    ex3 = _clean_float(h3.get("weighted_excess_mean_pct"))
    ex6 = _clean_float(h6.get("weighted_excess_mean_pct"))
    med3 = _clean_float(h3.get("weighted_excess_median_pct"))
    med6 = _clean_float(h6.get("weighted_excess_median_pct"))
    present = _clean_int(entry.get("runs_present"))
    both_positive = _clean_int(entry.get("runs_both_excess_positive"))
    required_positive = max(1, math.ceil(present * 0.5))
    if n_min < min_sample:
        if ex3 is not None and ex6 is not None and ex3 > 0 and ex6 > 0:
            return "watch_only_low_sample"
        return "low_sample"
    if present < min(2, source_count):
        return "single_run_only"
    if ex3 is not None and ex6 is not None and ex3 > 0 and ex6 > 0 and both_positive >= required_positive:
        if med3 is not None and med6 is not None and med3 > 0 and med6 > 0:
            return "release_candidate"
        return "positive_but_mean_led"
    if ex3 is not None and ex6 is not None and ex3 < 0 and ex6 < 0:
        return "downweight_candidate"
    return "mixed"


def _objective(entry: dict[str, Any]) -> float | None:
    vals: list[float] = []
    for horizon in PRIMARY_HORIZONS:
        v = _clean_float((entry.get("horizons") or {}).get(horizon, {}).get("weighted_excess_mean_pct"))
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    return round(sum(vals) / len(vals), 3)


def _source_label(path: Path, report: dict[str, Any]) -> str:
    cadence = report.get("cadence") or "unknown"
    tickers = report.get("tickers_scanned")
    sample = report.get("random_sample")
    seed = report.get("sample_seed")
    bits = [path.stem, f"cadence={cadence}"]
    if tickers is not None:
        bits.append(f"tickers={tickers}")
    if sample is not None:
        bits.append(f"sample={sample}")
    if seed is not None:
        bits.append(f"seed={seed}")
    return " | ".join(bits)


def load_calibration_reports(paths: list[str | Path]) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    for raw_path in paths:
        path = Path(raw_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("mode") != "calibration":
            continue
        reports.append(
            {
                "path": str(path),
                "label": _source_label(path, data),
                "report": data,
            }
        )
    return reports


def aggregate_calibration_reports(
    paths: list[str | Path],
    *,
    sections: tuple[str, ...] = DEFAULT_SECTIONS,
    min_sample: int = 100,
) -> dict[str, Any]:
    sources = load_calibration_reports(paths)
    source_count = len(sources)
    aggregate: dict[str, Any] = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "calibration_aggregate",
        "min_sample": min_sample,
        "source_count": source_count,
        "sources": [
            {
                "path": src["path"],
                "label": src["label"],
                "cadence": src["report"].get("cadence"),
                "tickers_scanned": src["report"].get("tickers_scanned"),
                "signals": src["report"].get("signals"),
                "random_sample": src["report"].get("random_sample"),
                "sample_seed": src["report"].get("sample_seed"),
            }
            for src in sources
        ],
        "sections": {},
    }
    for section in sections:
        section_rows: dict[str, dict[str, Any]] = {}
        for src_idx, src in enumerate(sources):
            report = src["report"]
            baseline = report.get("baseline_all_liquid") or {}
            rows = report.get(section) or {}
            if not isinstance(rows, dict):
                continue
            for key, block in rows.items():
                if not isinstance(block, dict):
                    continue
                row = section_rows.setdefault(
                    str(key),
                    {
                        "key": str(key),
                        "runs_present": 0,
                        "runs_both_excess_positive": 0,
                        "horizons": {
                            h: {
                                "n": 0,
                                "_mean_weight": 0,
                                "_mean_total": 0.0,
                                "_median_weight": 0,
                                "_median_total": 0.0,
                                "_win_weight": 0,
                                "_win_total": 0.0,
                                "_ex_mean_weight": 0,
                                "_ex_mean_total": 0.0,
                                "_ex_median_weight": 0,
                                "_ex_median_total": 0.0,
                                "positive_excess_runs": 0,
                                "positive_excess_median_runs": 0,
                                "win_beats_baseline_runs": 0,
                                "release_sample_runs": 0,
                            }
                            for h in PRIMARY_HORIZONS
                        },
                        "source_labels": [],
                    },
                )
                present_this_run = False
                run_excess_positive = True
                for horizon in PRIMARY_HORIZONS:
                    h_block = block.get(horizon) or {}
                    n = _clean_int(h_block.get("n"))
                    if n <= 0:
                        run_excess_positive = False
                        continue
                    present_this_run = True
                    hrow = row["horizons"][horizon]
                    hrow["n"] += n
                    for metric, total_key, weight_key in (
                        ("mean_pct", "_mean_total", "_mean_weight"),
                        ("median_pct", "_median_total", "_median_weight"),
                        ("win_rate_pct", "_win_total", "_win_weight"),
                    ):
                        value = _clean_float(h_block.get(metric))
                        if value is not None:
                            hrow[total_key] += value * n
                            hrow[weight_key] += n
                    ex = h_block.get("excess_vs_baseline") or h_block.get("excess") or {}
                    ex_mean = _clean_float(ex.get("mean_pct"))
                    if ex_mean is not None:
                        hrow["_ex_mean_total"] += ex_mean * n
                        hrow["_ex_mean_weight"] += n
                        if ex_mean > 0:
                            hrow["positive_excess_runs"] += 1
                        else:
                            run_excess_positive = False
                    else:
                        run_excess_positive = False
                    ex_med = _clean_float(ex.get("median_pct"))
                    if ex_med is not None:
                        hrow["_ex_median_total"] += ex_med * n
                        hrow["_ex_median_weight"] += n
                        if ex_med > 0:
                            hrow["positive_excess_median_runs"] += 1
                    baseline_win = _clean_float((baseline.get(horizon) or {}).get("win_rate_pct"))
                    win = _clean_float(h_block.get("win_rate_pct"))
                    if baseline_win is not None and win is not None and win >= baseline_win:
                        hrow["win_beats_baseline_runs"] += 1
                    if n >= min_sample:
                        hrow["release_sample_runs"] += 1
                if present_this_run:
                    row["runs_present"] += 1
                    row["source_labels"].append(src["label"])
                    if run_excess_positive:
                        row["runs_both_excess_positive"] += 1
        finalized: dict[str, Any] = {}
        for key, row in section_rows.items():
            for horizon in PRIMARY_HORIZONS:
                hrow = row["horizons"][horizon]
                hrow["weighted_mean_pct"] = _weighted_avg(hrow.pop("_mean_total"), hrow.pop("_mean_weight"))
                hrow["weighted_median_pct"] = _weighted_avg(hrow.pop("_median_total"), hrow.pop("_median_weight"))
                hrow["weighted_win_rate_pct"] = _weighted_avg(hrow.pop("_win_total"), hrow.pop("_win_weight"))
                hrow["weighted_excess_mean_pct"] = _weighted_avg(hrow.pop("_ex_mean_total"), hrow.pop("_ex_mean_weight"))
                hrow["weighted_excess_median_pct"] = _weighted_avg(hrow.pop("_ex_median_total"), hrow.pop("_ex_median_weight"))
            row["objective_excess_mean_pct"] = _objective(row)
            row["status"] = _status_for_entry(row, min_sample=min_sample, source_count=source_count)
            finalized[key] = row
        aggregate["sections"][section] = dict(
            sorted(
                finalized.items(),
                key=lambda item: (
                    item[1].get("status") not in {"release_candidate", "positive_but_mean_led", "watch_only_low_sample"},
                    -(_clean_float(item[1].get("objective_excess_mean_pct")) or -999.0),
                    item[0],
                ),
            )
        )
    aggregate["recommendations"] = build_recommendations(aggregate)
    return aggregate


def build_recommendations(aggregate: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for section, rows in (aggregate.get("sections") or {}).items():
        if section not in {
            "by_primary_setup",
            "by_any_triggered_setup",
            "by_accumulation_phase",
            "by_long_base_phase",
            "by_rwb_squeeze_phase",
            "by_ema_stack_phase",
            "by_launch_30w_slope_state",
            "focus_topk_current",
        }:
            continue
        for key, row in rows.items():
            status = row.get("status")
            if status not in {"release_candidate", "positive_but_mean_led", "watch_only_low_sample", "downweight_candidate"}:
                continue
            out.append(
                {
                    "section": section,
                    "key": key,
                    "status": status,
                    "objective_excess_mean_pct": row.get("objective_excess_mean_pct"),
                    "runs_present": row.get("runs_present"),
                    "runs_both_excess_positive": row.get("runs_both_excess_positive"),
                    "n_3m": row.get("horizons", {}).get("3m", {}).get("n"),
                    "n_6m": row.get("horizons", {}).get("6m", {}).get("n"),
                    "excess_3m": row.get("horizons", {}).get("3m", {}).get("weighted_excess_mean_pct"),
                    "excess_6m": row.get("horizons", {}).get("6m", {}).get("weighted_excess_mean_pct"),
                }
            )
    return sorted(
        out,
        key=lambda row: (
            row["status"] == "downweight_candidate",
            row["status"] != "release_candidate",
            -(row.get("objective_excess_mean_pct") or -999.0),
        ),
    )


def calibration_aggregate_markdown(aggregate: dict[str, Any], *, max_rows_per_section: int = 12) -> str:
    lines: list[str] = []
    lines.append("# Stock Scout Calibration Aggregate")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- Generated: `{aggregate.get('generated_utc')}`")
    lines.append(f"- Source reports: {aggregate.get('source_count')}")
    lines.append(f"- Min sample guardrail: {aggregate.get('min_sample')}")
    lines.append("- Caveat: overlapping reports are evidence checks, not independent datasets.")
    lines.append("")
    lines.append("## Source Reports")
    lines.append("| Report | Cadence | Tickers | Signals | Sample | Seed |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
    for src in aggregate.get("sources") or []:
        path = Path(src.get("path") or "")
        lines.append(
            f"| `{path.name}` | {src.get('cadence')} | {src.get('tickers_scanned')} | "
            f"{src.get('signals')} | {src.get('random_sample')} | {src.get('sample_seed')} |"
        )
    lines.append("")
    lines.append("## Recommendations")
    recs = aggregate.get("recommendations") or []
    if not recs:
        lines.append("- No stable release-grade or watch-only finding across the selected reports.")
    else:
        lines.append("| Section | Key | Status | Obj ex | 3m ex | 6m ex | Runs | N |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |")
        for rec in recs[:20]:
            n_min = min(_clean_int(rec.get("n_3m")), _clean_int(rec.get("n_6m")))
            lines.append(
                f"| {rec.get('section')} | `{rec.get('key')}` | `{rec.get('status')}` | "
                f"{rec.get('objective_excess_mean_pct')} | {rec.get('excess_3m')} | {rec.get('excess_6m')} | "
                f"{rec.get('runs_both_excess_positive')}/{rec.get('runs_present')} | {n_min} |"
            )
    lines.append("")
    for section, rows in (aggregate.get("sections") or {}).items():
        if not rows:
            continue
        lines.append(f"## {section}")
        lines.append("| Key | Status | Obj ex | 3m n/ex/win | 6m n/ex/win | Runs +/+ |")
        lines.append("| --- | --- | ---: | --- | --- | ---: |")
        for key, row in list(rows.items())[:max_rows_per_section]:
            h3 = row.get("horizons", {}).get("3m", {})
            h6 = row.get("horizons", {}).get("6m", {})
            lines.append(
                f"| `{key}` | `{row.get('status')}` | {row.get('objective_excess_mean_pct')} | "
                f"{h3.get('n')} / {h3.get('weighted_excess_mean_pct')} / {h3.get('weighted_win_rate_pct')} | "
                f"{h6.get('n')} / {h6.get('weighted_excess_mean_pct')} / {h6.get('weighted_win_rate_pct')} | "
                f"{row.get('runs_both_excess_positive')}/{row.get('runs_present')} |"
            )
        lines.append("")
    lines.append("## How To Use")
    lines.append("- `release_candidate`: enough sample and 3m/6m excess are stable enough to consider a scoring change.")
    lines.append("- `positive_but_mean_led`: mean is good, but median confirmation is weaker; use as a ranking bonus, not a hard rule.")
    lines.append("- `watch_only_low_sample`: explosive or promising, but too few signals for release tuning.")
    lines.append("- `downweight_candidate`: repeatedly weak versus the all-liquid baseline.")
    return "\n".join(lines) + "\n"

