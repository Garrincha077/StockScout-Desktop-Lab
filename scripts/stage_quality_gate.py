"""Does `stage_quality_score >= 65` identify better stage-1 bases?

Rules pre-registered in `docs/prereg/2026-08-01-stage-quality.md` and honoured
here: population is stage 1 with the phase condition already true, excess is
against the **same-date** all-liquid mean, and the single criterion is that the
gate's cohort beats its complement by at least +0.25 in *both* blocks.

The threshold sweep at the bottom is diagnostic. It may not select a
replacement - fitting a new number to the dates that just judged the old one is
the mistake this file exists to avoid.

Usage:
    python scripts/stage_quality_gate.py
"""
from __future__ import annotations

import gzip
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

CACHE = Path("reports_benchmark/deep_2026")
IS_WINDOWS = ("n1", "n2")
OOS_WINDOWS = ("n3",)
HORIZONS = ("3m", "6m")
SHIPPED_THRESHOLD = 65.0
SWEEP = (50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0)
MIN_GAIN = 0.25

# The scorer's own conditions, restated. Kept as literals rather than imported
# because the point is to test what ships, so a change there should show up here
# as a disagreement rather than be silently followed.
ACCUMULATION_PHASES = {"tightening", "transitioning", "breakout_ready"}
LONG_BASE_PHASES = {"accumulating", "compression", "launching"}
EMA_STACK_PHASES = {"coil_watch", "early_ignition", "stack_thrust"}


def _load(windows: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in windows:
        with gzip.open(CACHE / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            out.extend(json.load(fh).get("records") or [])
    return out


def _phase_condition(r: dict[str, Any]) -> bool:
    return (
        r.get("accumulation_phase") in ACCUMULATION_PHASES
        or r.get("long_base_phase") in LONG_BASE_PHASES
        or r.get("ema_stack_phase") in EMA_STACK_PHASES
    )


def _with_excess(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float]]:
    """Every record that has a forward return, paired with its same-date excess."""
    per_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        per_date[str(r.get("date"))].append(r)
    out: list[tuple[dict[str, Any], float]] = []
    for _, rs in per_date.items():
        base: dict[str, float] = {}
        for h in HORIZONS:
            vals = [float(x["fwd"][h]) for x in rs if (x.get("fwd") or {}).get(h) is not None]
            if vals:
                base[h] = statistics.fmean(vals)
        for r in rs:
            ex = [
                (float(r["fwd"][h]) - base[h]) * 100.0
                for h in HORIZONS
                if (r.get("fwd") or {}).get(h) is not None and h in base
            ]
            if ex:
                out.append((r, statistics.fmean(ex)))
    return out


def _cohort(block: list[tuple[dict[str, Any], float]]) -> list[tuple[float, float]]:
    """(quality, excess) for stage-1 records where the phase condition holds."""
    return [
        (float(r["weinstein_stage_quality_score"]), ex)
        for r, ex in block
        if r.get("weinstein_stage") == 1
        and r.get("weinstein_stage_quality_score") is not None
        and _phase_condition(r)
    ]


def _mean(vals: list[float]) -> float:
    return statistics.fmean(vals) if vals else float("nan")


def main() -> None:
    blocks = {
        "IS": _cohort(_with_excess(_load(IS_WINDOWS))),
        "OOS": _cohort(_with_excess(_load(OOS_WINDOWS))),
    }
    raw = {"IS": _load(IS_WINDOWS), "OOS": _load(OOS_WINDOWS)}
    for name, rows in raw.items():
        s1 = [r for r in rows if r.get("weinstein_stage") == 1]
        gate = [r for r in s1 if _phase_condition(r)
                and (r.get("weinstein_stage_quality_score") or 0) >= SHIPPED_THRESHOLD]
        subs = Counter(r.get("weinstein_substage") for r in gate)
        print(f"{name}: stage 1 = {len(s1)}, bonus fires on {len(gate)} "
              f"({len(gate) / max(1, len(s1)) * 100:.0f}%)  {dict(subs)}")

    print(f"\nthe shipped gate, quality >= {SHIPPED_THRESHOLD:g}")
    print(f"{'':<8}{'A (>=65)':>12}{'n':>8}{'B (<65)':>12}{'n':>8}{'A - B':>10}")
    verdict = {}
    for name, rows in blocks.items():
        a = [ex for q, ex in rows if q >= SHIPPED_THRESHOLD]
        b = [ex for q, ex in rows if q < SHIPPED_THRESHOLD]
        verdict[name] = _mean(a) - _mean(b)
        print(f"{name:<8}{_mean(a):>12.2f}{len(a):>8}{_mean(b):>12.2f}{len(b):>8}"
              f"{verdict[name]:>+10.2f}")

    holds = all(v >= MIN_GAIN for v in verdict.values())
    print(f"\ncriterion: A beats B by >= +{MIN_GAIN} in BOTH blocks -> "
          f"{'HOLDS' if holds else 'FAILS'}")
    print(f"=> {'the bonus stays' if holds else 'the bonus goes'}")

    print("\ndiagnostic sweep (may not select a replacement threshold):")
    print(f"{'threshold':>10}{'IS A-B':>10}{'OOS A-B':>10}{'IS n(A)':>10}{'OOS n(A)':>10}")
    for t in SWEEP:
        row = []
        for name in ("IS", "OOS"):
            rows = blocks[name]
            a = [ex for q, ex in rows if q >= t]
            b = [ex for q, ex in rows if q < t]
            row.append((_mean(a) - _mean(b), len(a)))
        print(f"{t:>10g}{row[0][0]:>+10.2f}{row[1][0]:>+10.2f}"
              f"{row[0][1]:>10}{row[1][1]:>10}")
    print("\nNo threshold in that column may be adopted from this run. If one "
          "looks promising it goes in the backlog as its own registered question.")


if __name__ == "__main__":
    main()
