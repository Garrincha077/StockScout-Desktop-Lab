from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

HORIZON_KEYS = ("1m", "3m", "6m")
PRIMARY_HORIZONS = ("3m", "6m")
FOCUS_TOP_KS = (10, 25, 50, 100)
MIN_RELEASE_SAMPLE = 100

# Re-exported from the scoring package so the backtest and the report cannot
# drift apart on what `rs_quality` means. The blend held out on 2016+ dates it
# had never seen, and a copy of it living in two files is how that stops being
# true without anyone noticing.
from stock_scout.scoring.focus_blend import (  # noqa: E402
    ACTIONABILITY_POINTS,
    RS_QUALITY_BLEND,
)


def agg_returns(values: Iterable[float]) -> dict[str, float | int]:
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return {"n": 0}
    return {
        "n": len(vals),
        "mean_pct": round(statistics.mean(vals) * 100.0, 2),
        "median_pct": round(statistics.median(vals) * 100.0, 2),
        "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
        "stdev_pct": round((statistics.pstdev(vals) if len(vals) > 1 else 0.0) * 100.0, 2),
    }


def mean_or_none(values: list[float]) -> float | None:
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return statistics.mean(vals)


def baseline_stats(
    baseline_by_date: dict[str, dict[str, list[float]]],
    horizons: Iterable[str] = HORIZON_KEYS,
) -> dict[str, dict[str, float | int]]:
    out: dict[str, dict[str, float | int]] = {}
    for h in horizons:
        vals: list[float] = []
        for per_horizon in baseline_by_date.values():
            vals.extend(per_horizon.get(h, []))
        out[h] = agg_returns(vals)
    return out


# Keyed by id() of the baseline mapping, and holding a reference to that mapping
# alongside the memo so its id cannot be recycled underneath a live entry.
_BASELINE_MEAN_MEMO: dict[
    int, tuple[dict[str, dict[str, list[float]]], dict[tuple[str, str], float | None]]
] = {}


def baseline_mean_for_date(
    baseline_by_date: dict[str, dict[str, list[float]]],
    date: str,
    horizon: str,
) -> float | None:
    """Mean forward return of every liquid name on one date, memoised.

    The answer is a constant of (date, horizon), and it was being recomputed
    once per record, per horizon, per aggregation — `aggregate_group` calls it
    inside its record loop, and the report runs ~25 aggregations plus 288
    accumulation-grid combinations plus 54 guppy ones, twice when there is a
    holdout. Each call rebuilt a filtered list of every liquid name on that date
    (~2,400 floats) and pushed it through `statistics.mean`, which uses exact
    rational arithmetic and is far slower than it looks.

    Measured 2026-07-26 on the three-arm deep cache, 4,308 records: **199.2 s
    before, 7.9 s after — 25x**, with all 48 top-level report keys identical.
    The deep monthly cache is 63x larger, where the same arithmetic had run for
    4h44m without finishing.

    Memoising is safe rather than merely fast: `baseline_by_date` is read-only
    for the life of a report, and the cached value is the identical float object
    `mean_or_none` returned, so no aggregate can move by even a last bit.
    """
    entry = _BASELINE_MEAN_MEMO.get(id(baseline_by_date))
    if entry is None or entry[0] is not baseline_by_date:
        entry = (baseline_by_date, {})
        _BASELINE_MEAN_MEMO[id(baseline_by_date)] = entry
    memo = entry[1]
    key = (date, horizon)
    if key not in memo:
        memo[key] = mean_or_none(baseline_by_date.get(date, {}).get(horizon, []))
    return memo[key]


def _record_return(record: dict[str, Any], horizon: str) -> float | None:
    fwd = record.get("fwd") or {}
    value = fwd.get(horizon)
    return float(value) if value is not None and math.isfinite(float(value)) else None


def _record_spy_return(record: dict[str, Any], horizon: str) -> float | None:
    sfwd = record.get("sfwd") or {}
    value = sfwd.get(horizon)
    return float(value) if value is not None and math.isfinite(float(value)) else None


def _release_grade(
    horizon_stats: dict[str, dict[str, Any]],
    baseline: dict[str, dict[str, float | int]],
    min_sample: int = MIN_RELEASE_SAMPLE,
    primary_horizons: Iterable[str] = PRIMARY_HORIZONS,
) -> bool:
    for h in primary_horizons:
        raw = horizon_stats.get(h, {})
        ex_base = raw.get("excess_vs_baseline", {})
        if int(raw.get("n", 0) or 0) < min_sample:
            return False
        if float(ex_base.get("mean_pct", 0.0) or 0.0) <= 0:
            return False
        if float(ex_base.get("median_pct", 0.0) or 0.0) <= 0:
            return False
        base_win = float((baseline.get(h, {}) or {}).get("win_rate_pct", 0.0) or 0.0)
        if float(raw.get("win_rate_pct", 0.0) or 0.0) < base_win:
            return False
    return True


def aggregate_group(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    horizons: Iterable[str] = HORIZON_KEYS,
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for h in horizons:
        raw: list[float] = []
        excess_spy: list[float] = []
        excess_baseline: list[float] = []
        for record in records:
            ret = _record_return(record, h)
            if ret is None:
                continue
            raw.append(ret)
            spy_ret = _record_spy_return(record, h)
            if spy_ret is not None:
                excess_spy.append(ret - spy_ret)
            base_ret = baseline_mean_for_date(baseline_by_date, str(record.get("date")), h)
            if base_ret is not None:
                excess_baseline.append(ret - base_ret)
        out[h] = {
            **agg_returns(raw),
            "excess_vs_spy": agg_returns(excess_spy),
            "excess_vs_baseline": agg_returns(excess_baseline),
        }
    sample_n = max((int(out.get(h, {}).get("n", 0) or 0) for h in horizons), default=0)
    out["low_sample"] = sample_n < min_sample
    out["release_grade"] = _release_grade(out, baseline, min_sample=min_sample)
    return out


def aggregate_by_key(
    records: list[dict[str, Any]],
    key_fn: Callable[[dict[str, Any]], str | None],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    horizons: Iterable[str] = HORIZON_KEYS,
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        key = key_fn(record)
        if key:
            buckets[str(key)].append(record)
    return {
        key: aggregate_group(rows, baseline_by_date, baseline, horizons, min_sample)
        for key, rows in sorted(buckets.items(), key=lambda item: item[0])
    }


def aggregate_any_triggered_setup(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    horizons: Iterable[str] = HORIZON_KEYS,
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        for setup in record.get("triggered_setups") or []:
            buckets[str(setup)].append(record)
    return {
        key: aggregate_group(rows, baseline_by_date, baseline, horizons, min_sample)
        for key, rows in sorted(buckets.items(), key=lambda item: item[0])
    }


def _count_bucket(value: Any, *, prefix: str = "") -> str | None:
    if value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        key = "0"
    elif n == 1:
        key = "1"
    elif n == 2:
        key = "2"
    elif n == 3:
        key = "3"
    else:
        key = "4_plus"
    return f"{prefix}{key}" if prefix else key


def _range_bucket(value: Any, bands: tuple[tuple[float, str], ...], *, prefix: str = "") -> str | None:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    for upper, label in bands:
        if v <= upper:
            return f"{prefix}{label}" if prefix else label
    return None


def _base_context_bucket(record: dict[str, Any]) -> str | None:
    weekly_len = int(record.get("weekly_base_length_bars") or 0)
    monthly_len = int(record.get("monthly_base_length_bars") or 0)
    if bool(record.get("monthly_secular_base")) or monthly_len >= 12:
        return "monthly_secular_12m_plus"
    if weekly_len >= 40:
        return "weekly_40w_plus"
    if weekly_len >= 20:
        return "weekly_20_39w"
    return None


def _launch_slope_bucket(record: dict[str, Any]) -> str | None:
    has_launch_context = any(
        record.get(key) is not None
        for key in ("ema_stack_launch_score", "rwb_squeeze_score", "long_base_score")
    )
    if not has_launch_context:
        return None
    state = record.get("launch_30w_slope_state")
    if state:
        return str(state)
    slope = record.get("launch_30w_slope_pct")
    if slope is None:
        return "unknown"
    try:
        value = float(slope)
    except (TypeError, ValueError):
        return "unknown"
    if value >= 0.75:
        return "upward"
    if value <= -0.75:
        return "downward"
    return "flat"


def focus_blend_score(record: dict[str, Any], blend: dict[str, float]) -> float:
    score = float(record.get("score") or 0.0)
    accumulation = float(record.get("accumulation_score") or 0.0)
    setup_quality = float(record.get("setup_quality") or 0.0)
    rs_rating = float(record.get("rs_rating") or 0.0)
    actionability = ACTIONABILITY_POINTS.get(str(record.get("actionability") or ""), 0.0)
    existing_focus = float(record.get("focus_score") or score)
    values = {
        "score": score,
        "accumulation": accumulation,
        "setup_quality": setup_quality,
        "rs_rating": rs_rating,
        "actionability": actionability,
        "existing_focus": existing_focus,
    }
    return sum(float(weight) * values.get(name, 0.0) for name, weight in blend.items())


FOCUS_BLENDS: dict[str, dict[str, float]] = {
    "current_focus": {"existing_focus": 1.0},
    "total_score": {"score": 1.0},
    "balanced_rs_quality": {
        "score": 0.45,
        "rs_rating": 0.25,
        "setup_quality": 0.20,
        "actionability": 0.10,
    },
    "accumulation_lead": {
        "score": 0.35,
        "accumulation": 0.35,
        "setup_quality": 0.20,
        "rs_rating": 0.10,
    },
    "rs_quality": RS_QUALITY_BLEND,
}


def focus_topk_portfolios(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    spy_fwd_by_date: dict[str, dict[str, float | None]],
    score_fn: Callable[[dict[str, Any]], float] | None = None,
    top_ks: Iterable[int] = FOCUS_TOP_KS,
    horizons: Iterable[str] = HORIZON_KEYS,
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, dict[str, Any]]:
    score_fn = score_fn or (lambda r: float(r.get("focus_score") or r.get("score") or 0.0))
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_date[str(record.get("date"))].append(record)

    baseline = baseline_stats(baseline_by_date, horizons)
    out: dict[str, dict[str, Any]] = {}
    for k in top_ks:
        k_key = f"top_{int(k)}"
        horizon_stats: dict[str, Any] = {}
        holdings_n = 0
        for h in horizons:
            raw_ports: list[float] = []
            excess_spy: list[float] = []
            excess_baseline: list[float] = []
            for date, rows in by_date.items():
                ranked = sorted(rows, key=score_fn, reverse=True)
                picks = ranked[: int(k)]
                values = [_record_return(r, h) for r in picks]
                values = [v for v in values if v is not None]
                if not values:
                    continue
                if h == next(iter(horizons)):
                    holdings_n += len(values)
                port_ret = statistics.mean(values)
                raw_ports.append(port_ret)
                spy_ret = spy_fwd_by_date.get(date, {}).get(h)
                if spy_ret is not None:
                    excess_spy.append(port_ret - float(spy_ret))
                base_ret = baseline_mean_for_date(baseline_by_date, date, h)
                if base_ret is not None:
                    excess_baseline.append(port_ret - base_ret)
            horizon_stats[h] = {
                **agg_returns(raw_ports),
                "excess_vs_spy": agg_returns(excess_spy),
                "excess_vs_baseline": agg_returns(excess_baseline),
            }
        horizon_stats["positions_n"] = holdings_n
        horizon_stats["low_sample"] = holdings_n < min_sample
        horizon_stats["release_grade"] = (
            holdings_n >= min_sample and _release_grade(horizon_stats, baseline, min_sample=1)
        )
        out[k_key] = horizon_stats
    return out


def focus_rank_deciles(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    horizons: Iterable[str] = HORIZON_KEYS,
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, dict[str, Any]]:
    decile_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_date[str(record.get("date"))].append(record)
    for rows in by_date.values():
        ranked = sorted(rows, key=lambda r: float(r.get("focus_score") or r.get("score") or 0.0), reverse=True)
        if not ranked:
            continue
        for idx, record in enumerate(ranked):
            decile = min(10, int(idx / max(1, len(ranked)) * 10) + 1)
            decile_rows[f"D{decile}"].append(record)
    return {
        key: aggregate_group(rows, baseline_by_date, baseline, horizons, min_sample)
        for key, rows in sorted(decile_rows.items(), key=lambda item: item[0])
    }


def _passes_filter_stats(
    stats: dict[str, Any],
    baseline: dict[str, dict[str, float | int]],
    min_sample: int,
) -> bool:
    return _release_grade(stats, baseline, min_sample=min_sample)


ACCUMULATION_PHASE_SETS: dict[str, set[str] | None] = {
    "all_phases": None,
    "tight_or_better": {"tightening", "transitioning", "breakout_ready"},
    "transition_or_ready": {"transitioning", "breakout_ready"},
    "ready_only": {"breakout_ready"},
}


def accumulation_select(
    records: list[dict[str, Any]],
    params: dict[str, Any],
) -> list[dict[str, Any]]:
    """The records one accumulation parameter set keeps.

    Shared with `evaluate_accumulation_grid` rather than copied, so that
    applying a chosen threshold to held-out data cannot silently select a
    different cohort than the grid selected when it chose that threshold.
    """
    score_min = float(params["accumulation_score_min"])
    footprint_min = float(params["footprint_score_min"])
    event_min = int(params["support_volume_events_min"])
    require_dryup = bool(params["require_dryup"])
    phases = ACCUMULATION_PHASE_SETS[params["phase_set"]]
    return [
        r for r in records
        if r.get("accumulation_score") is not None
        and float(r.get("accumulation_score") or 0.0) >= score_min
        and float(r.get("institutional_footprint_score") or 0.0) >= footprint_min
        and int(r.get("support_volume_events") or 0) >= event_min
        and (not require_dryup or bool(r.get("dryup_after_accumulation")))
        and (phases is None or r.get("accumulation_phase") in phases)
    ]


def evaluate_accumulation_grid(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    score_grid = (45, 55, 65, 70)
    footprint_grid = (45, 55, 65)
    event_grid = (2, 3, 4)
    dryup_grid = (False, True)
    candidates: list[dict[str, Any]] = []
    for score_min in score_grid:
        for footprint_min in footprint_grid:
            for event_min in event_grid:
                for require_dryup in dryup_grid:
                    for phase_name in ACCUMULATION_PHASE_SETS:
                        params = {
                            "accumulation_score_min": score_min,
                            "footprint_score_min": footprint_min,
                            "support_volume_events_min": event_min,
                            "require_dryup": require_dryup,
                            "phase_set": phase_name,
                        }
                        subset = accumulation_select(records, params)
                        stats = aggregate_group(subset, baseline_by_date, baseline, min_sample=min_sample)
                        objective = _objective(stats)
                        candidates.append({
                            "params": params,
                            "stats": stats,
                            "objective": objective,
                            "release_grade": _passes_filter_stats(stats, baseline, min_sample),
                        })
    candidates.sort(key=lambda row: row["objective"], reverse=True)
    best = candidates[0] if candidates else None
    passing = [c for c in candidates if c["release_grade"]]
    return {
        "status": "candidate" if passing else "insufficient_edge",
        "best": passing[0] if passing else best,
        "top_candidates": candidates[:10],
    }


def guppy_select(
    records: list[dict[str, Any]],
    params: dict[str, Any],
) -> list[dict[str, Any]]:
    """The records one guppy parameter set keeps. Shared with the grid."""
    fresh_bars = int(params["fresh_rwb_cross_bars"])
    spread_max = float(params["tight_spread_pct"])
    min_rlc = int(params["min_rlc"])
    require_positive_rs = bool(params["require_positive_rs_3m"])
    subset = []
    for r in records:
        raw = r.get("guppy_raw_features") or {}
        if "guppy" not in (r.get("triggered_setups") or []):
            continue
        bars = raw.get("bars_since_guppy_rwb_cross")
        spread = raw.get("guppy_spread_pct")
        rlc = int(raw.get("guppy_rlc") or 0)
        rs_3m = r.get("rs_score_3m")
        fresh_ok = bars is not None and int(bars) <= fresh_bars
        tight_ok = spread is not None and abs(float(spread)) <= spread_max
        if not (fresh_ok or tight_ok):
            continue
        if rlc < min_rlc:
            continue
        if require_positive_rs and (rs_3m is None or float(rs_3m) < 0.0):
            continue
        subset.append(r)
    return subset


def evaluate_guppy_grid(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    baseline: dict[str, dict[str, float | int]],
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    fresh_grid = (5, 10, 15)
    spread_grid = (1.5, 2.5, 3.5)
    rlc_grid = (4, 5, 6)
    rs_grid = (False, True)
    candidates: list[dict[str, Any]] = []
    for fresh_bars in fresh_grid:
        for spread_max in spread_grid:
            for min_rlc in rlc_grid:
                for require_positive_rs in rs_grid:
                    params = {
                        "fresh_rwb_cross_bars": fresh_bars,
                        "tight_spread_pct": spread_max,
                        "min_rlc": min_rlc,
                        "require_positive_rs_3m": require_positive_rs,
                    }
                    subset = guppy_select(records, params)
                    stats = aggregate_group(subset, baseline_by_date, baseline, min_sample=min_sample)
                    objective = _objective(stats)
                    candidates.append({
                        "params": params,
                        "stats": stats,
                        "objective": objective,
                        "release_grade": _passes_filter_stats(stats, baseline, min_sample),
                    })
    candidates.sort(key=lambda row: row["objective"], reverse=True)
    best = candidates[0] if candidates else None
    passing = [c for c in candidates if c["release_grade"]]
    return {
        "status": "candidate" if passing else "insufficient_edge",
        "best": passing[0] if passing else best,
        "top_candidates": candidates[:10],
    }


def evaluate_focus_grid(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    spy_fwd_by_date: dict[str, dict[str, float | None]],
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    rows = []
    for name, blend in FOCUS_BLENDS.items():
        topk = focus_topk_portfolios(
            records,
            baseline_by_date,
            spy_fwd_by_date,
            score_fn=lambda r, b=blend: focus_blend_score(r, b),
            min_sample=min_sample,
        )
        best_key = max(topk, key=lambda k: _objective(topk[k])) if topk else None
        best = topk[best_key] if best_key else None
        rows.append({
            "name": name,
            "blend": blend,
            "topk": topk,
            "best_topk": best_key,
            "objective": _objective(best or {}),
            "release_grade": any(topk[k].get("release_grade") for k in ("top_25", "top_50") if k in topk),
        })
    rows.sort(key=lambda row: row["objective"], reverse=True)
    passing = [row for row in rows if row["release_grade"]]
    return {
        "status": "candidate" if passing else "insufficient_edge",
        "best": passing[0] if passing else (rows[0] if rows else None),
        "all": rows,
    }


def _objective(stats: dict[str, Any]) -> float:
    vals: list[float] = []
    for h in PRIMARY_HORIZONS:
        ex = (stats.get(h, {}) or {}).get("excess_vs_baseline", {})
        vals.append(float(ex.get("mean_pct", 0.0) or 0.0))
    return round(sum(vals) / len(vals), 4) if vals else -9999.0


def apply_tuned_params(
    tuning_summary: dict[str, Any],
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    spy_fwd_by_date: dict[str, dict[str, float | None]],
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    """Score thresholds chosen elsewhere against records they never saw.

    Rebuilding a whole report on the held-out dates asks *would the grid choose
    this again*, which is a question about stability. The question a threshold
    change has to answer is *what does this threshold earn on data it was not
    chosen on*. A grid re-tuned on the test block answers the first and quietly
    skips the second — and the second is the one that keeps an overfit threshold
    out of production.

    So: no searching here. The parameters come in fixed, and the only thing
    computed is what they earned. Selection reuses the very functions the grids
    select with, so a threshold cannot pick a different cohort here than it
    picked when it was chosen.
    """
    baseline = baseline_stats(baseline_by_date)
    out: dict[str, Any] = {}

    def _scored(params: dict[str, Any], subset: list[dict[str, Any]]) -> dict[str, Any]:
        stats = aggregate_group(subset, baseline_by_date, baseline, min_sample=min_sample)
        return {
            "params": params,
            "n": max((int(stats.get(h, {}).get("n", 0) or 0) for h in HORIZON_KEYS), default=0),
            "stats": stats,
            "objective": _objective(stats),
            "release_grade": _passes_filter_stats(stats, baseline, min_sample),
        }

    acc = (tuning_summary.get("accumulation") or {}).get("params")
    if acc:
        out["accumulation"] = _scored(acc, accumulation_select(records, acc))

    gup = (tuning_summary.get("guppy") or {}).get("params")
    if gup:
        out["guppy"] = _scored(gup, guppy_select(records, gup))

    focus = tuning_summary.get("focus") or {}
    blend, k_key = focus.get("blend"), focus.get("best_topk")
    if blend and k_key:
        k = int(str(k_key).rsplit("_", 1)[-1])
        topk = focus_topk_portfolios(
            records,
            baseline_by_date,
            spy_fwd_by_date,
            score_fn=lambda r: focus_blend_score(r, blend),
            top_ks=(k,),
            min_sample=min_sample,
        )
        stats = topk.get(k_key, {})
        out["focus"] = {
            "name": focus.get("name"),
            "blend": blend,
            "top_k": k_key,
            "n": int(stats.get("positions_n", 0) or 0),
            "stats": stats,
            "objective": _objective(stats),
            "release_grade": bool(stats.get("release_grade")),
        }

    return out


def build_calibration_report(
    records: list[dict[str, Any]],
    baseline_by_date: dict[str, dict[str, list[float]]],
    spy_fwd_by_date: dict[str, dict[str, float | None]],
    metadata: dict[str, Any],
    min_sample: int = MIN_RELEASE_SAMPLE,
) -> dict[str, Any]:
    # Bound the memo to one report: `recalibrate.py --holdout` builds a fresh
    # baseline mapping per split, and without this they would accumulate.
    _BASELINE_MEAN_MEMO.clear()
    baseline = baseline_stats(baseline_by_date)
    focus_current = focus_topk_portfolios(records, baseline_by_date, spy_fwd_by_date, min_sample=min_sample)
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "calibration",
        "min_release_sample": min_sample,
        **metadata,
        "baseline_all_liquid": baseline,
        "by_primary_setup": aggregate_by_key(records, lambda r: r.get("primary_setup"), baseline_by_date, baseline, min_sample=min_sample),
        "by_any_triggered_setup": aggregate_any_triggered_setup(records, baseline_by_date, baseline, min_sample=min_sample),
        "by_setup_combo": aggregate_by_key(records, lambda r: r.get("setup_combo"), baseline_by_date, baseline, min_sample=min_sample),
        "by_actionability": aggregate_by_key(records, lambda r: r.get("actionability"), baseline_by_date, baseline, min_sample=min_sample),
        "by_accumulation_phase": aggregate_by_key(records, lambda r: r.get("accumulation_phase"), baseline_by_date, baseline, min_sample=min_sample),
        "by_guppy_sub_state": aggregate_by_key(records, lambda r: r.get("guppy_sub_state"), baseline_by_date, baseline, min_sample=min_sample),
        "by_long_base_phase": aggregate_by_key(records, lambda r: r.get("long_base_phase"), baseline_by_date, baseline, min_sample=min_sample),
        "by_long_base_demand_spikes": aggregate_by_key(records, lambda r: _count_bucket(r.get("demand_spike_count"), prefix="demand_"), baseline_by_date, baseline, min_sample=min_sample),
        "by_long_base_demand_supply_ratio": aggregate_by_key(records, lambda r: r.get("demand_supply_ratio_bucket"), baseline_by_date, baseline, min_sample=min_sample),
        "by_long_base_dryup_near_pivot": aggregate_by_key(
            records,
            lambda r: None if r.get("long_base_score") is None else f"dryup_{bool(r.get('dryup_near_pivot'))}",
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_long_base_context": aggregate_by_key(records, _base_context_bucket, baseline_by_date, baseline, min_sample=min_sample),
        "by_rwb_squeeze_phase": aggregate_by_key(records, lambda r: r.get("rwb_squeeze_phase"), baseline_by_date, baseline, min_sample=min_sample),
        "by_rwb_band_width": aggregate_by_key(
            records,
            lambda r: _range_bucket(
                r.get("weekly_rwb_band_width_pct"),
                ((3.0, "lte_3"), (6.0, "3_6"), (9.0, "6_9"), (12.0, "9_12"), (999.0, "gt_12")),
                prefix="band_",
            ),
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_rwb_thrust_rel_volume": aggregate_by_key(
            records,
            lambda r: _range_bucket(
                r.get("rwb_thrust_rel_volume"),
                ((1.0, "lte_1"), (1.5, "1_1p5"), (2.0, "1p5_2"), (3.0, "2_3"), (999.0, "gt_3")),
                prefix="rv_",
            ),
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_rwb_prior_attempts": aggregate_by_key(records, lambda r: _count_bucket(r.get("prior_rwb_thrust_attempts"), prefix="prior_"), baseline_by_date, baseline, min_sample=min_sample),
        "by_rwb_trendline_breakout": aggregate_by_key(
            records,
            lambda r: None if r.get("rwb_squeeze_score") is None else f"trendline_{bool(r.get('weekly_trendline_breakout'))}",
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_ema_stack_phase": aggregate_by_key(records, lambda r: r.get("ema_stack_phase"), baseline_by_date, baseline, min_sample=min_sample),
        "by_ema_stack_coil_bars_ago": aggregate_by_key(
            records,
            lambda r: _count_bucket(r.get("recent_coil_bars_ago"), prefix="coil_bars_"),
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_ema_stack_width": aggregate_by_key(
            records,
            lambda r: _range_bucket(
                r.get("weekly_stack_width_pct"),
                ((8.0, "lte_8"), (12.0, "8_12"), (18.0, "12_18"), (22.0, "18_22"), (999.0, "gt_22")),
                prefix="stack_",
            ),
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_ema_stack_thrust_rel_volume": aggregate_by_key(
            records,
            lambda r: _range_bucket(
                r.get("current_thrust_rel_volume"),
                ((1.0, "lte_1"), (1.5, "1_1p5"), (2.0, "1p5_2"), (3.0, "2_3"), (999.0, "gt_3")),
                prefix="rv_",
            ),
            baseline_by_date,
            baseline,
            min_sample=min_sample,
        ),
        "by_launch_30w_slope_state": aggregate_by_key(records, _launch_slope_bucket, baseline_by_date, baseline, min_sample=min_sample),
        "by_regime_state": aggregate_by_key(records, lambda r: r.get("regime_state"), baseline_by_date, baseline, min_sample=min_sample),
        # `markdown_report` has always printed these; nothing ever built them,
        # so that section of every report has been silently empty. It matters
        # more than it looks: profiling the bottom focus-score decile on 2016+
        # put 84% of it in Weinstein 3B/4x, which makes the stage the sharpest
        # label the study has found for what to avoid.
        "by_stage_substage": aggregate_by_key(records, lambda r: r.get("weinstein_substage"), baseline_by_date, baseline, min_sample=min_sample),
        "by_stage": aggregate_by_key(records, lambda r: r.get("weinstein_stage"), baseline_by_date, baseline, min_sample=min_sample),
        "by_stage_range_state": aggregate_by_key(records, lambda r: r.get("weinstein_stage_range_state"), baseline_by_date, baseline, min_sample=min_sample),
        "by_stage_trade_bias": aggregate_by_key(records, lambda r: r.get("weinstein_stage_trade_bias"), baseline_by_date, baseline, min_sample=min_sample),
        "by_long_term_context": aggregate_by_key(records, lambda r: r.get("weinstein_long_term_context"), baseline_by_date, baseline, min_sample=min_sample),
        "focus_topk_current": focus_current,
        "focus_rank_deciles": focus_rank_deciles(records, baseline_by_date, baseline, min_sample=min_sample),
    }
    report["tuning"] = {
        "focus": evaluate_focus_grid(records, baseline_by_date, spy_fwd_by_date, min_sample=min_sample),
        "accumulation": evaluate_accumulation_grid(records, baseline_by_date, baseline, min_sample=min_sample),
        "guppy": evaluate_guppy_grid(records, baseline_by_date, baseline, min_sample=min_sample),
    }
    report["tuning_summary"] = tuning_summary(report["tuning"])
    return report


def tuning_summary(tuning: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for area, block in tuning.items():
        best = block.get("best") if isinstance(block, dict) else None
        status = block.get("status", "insufficient_edge") if isinstance(block, dict) else "insufficient_edge"
        if area == "focus" and best:
            out[area] = {
                "status": status,
                "name": best.get("name"),
                "blend": best.get("blend"),
                "best_topk": best.get("best_topk"),
                "objective": best.get("objective"),
            }
        elif best:
            out[area] = {
                "status": status,
                "params": best.get("params"),
                "objective": best.get("objective"),
            }
        else:
            out[area] = {"status": "insufficient_edge"}
    return out


def _fmt_stat(block: dict[str, Any], horizon: str) -> str:
    h = block.get(horizon, {}) or {}
    ex = h.get("excess_vs_baseline", {}) or {}
    if not h or int(h.get("n", 0) or 0) == 0:
        return "n=0"
    return (
        f"n={h.get('n')} mean={h.get('mean_pct')}% med={h.get('median_pct')}% "
        f"win={h.get('win_rate_pct')}% exBase={ex.get('mean_pct')}%"
    )


def _append_launch_focus_section(lines: list[str], report: dict[str, Any]) -> None:
    if report.get("setup_focus") != "launch":
        return

    focus_rows: tuple[tuple[str, str, str], ...] = (
        ("EMA Stack", "Stack Thrust", "by_ema_stack_phase:stack_thrust"),
        ("EMA Stack", "Early Ignition", "by_ema_stack_phase:early_ignition"),
        ("EMA Stack", "Extended Leader", "by_ema_stack_phase:extended_leader"),
        ("RWB", "RWB Thrust", "by_rwb_squeeze_phase:thrusting"),
        ("RWB", "Trendline Breakout", "by_rwb_squeeze_phase:trendline_breakout"),
        ("RWB", "Confirmed", "by_rwb_squeeze_phase:confirmed"),
        ("Long Base", "Accumulating", "by_long_base_phase:accumulating"),
        ("Long Base", "Launching", "by_long_base_phase:launching"),
        ("Long Base", "Extended", "by_long_base_phase:extended"),
        ("Accumulation", "Breakout Ready", "by_accumulation_phase:breakout_ready"),
        ("Accumulation", "Transitioning", "by_accumulation_phase:transitioning"),
    )

    lines.append("## Launch Focus")
    lines.append(
        "Edge-phase view for EMA Stack, RWB, Long Base, and Accumulation. "
        "`Stack Thrust` is the current release-grade phase; `Early Ignition` and "
        "`RWB Thrust` stay research/watch-only until weekly samples confirm them."
    )
    lines.append("")
    lines.append("| Family | Phase | 3m | 6m | Low sample | Release grade |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for family, label, ref in focus_rows:
        section, key = ref.split(":", 1)
        block = (report.get(section) or {}).get(key)
        if not block:
            continue
        lines.append(
            f"| {family} | {label} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | "
            f"{block.get('low_sample')} | {block.get('release_grade')} |"
        )
    lines.append("")


def markdown_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Stock Scout Edge Calibration")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- Generated: `{report.get('generated_utc')}`")
    lines.append(f"- Cadence: `{report.get('cadence')}`")
    if report.get("setup_focus"):
        lines.append(f"- Setup focus: `{report.get('setup_focus')}`")
    lines.append(f"- Rebalance dates: {len(report.get('rebalance_dates') or [])}")
    lines.append(f"- Tickers scanned: {report.get('tickers_scanned')}")
    lines.append(f"- Signals scored: {report.get('signals')}")
    lines.append(f"- Min release sample: {report.get('min_release_sample')}")
    lines.append("- Caveat: current universe is survivorship-biased; use this for relative calibration, not absolute return promises.")
    lines.append("")
    lines.append("## Baseline")
    for h in HORIZON_KEYS:
        b = report.get("baseline_all_liquid", {}).get(h, {})
        lines.append(f"- {h}: n={b.get('n', 0)} mean={b.get('mean_pct')}% median={b.get('median_pct')}% win={b.get('win_rate_pct')}%")
    lines.append("")
    lines.append("## Focus Top-K")
    lines.append("| Bucket | 3m | 6m | Release grade |")
    lines.append("| --- | --- | --- | --- |")
    for key, block in (report.get("focus_topk_current") or {}).items():
        lines.append(f"| {key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('release_grade')} |")
    lines.append("")
    lines.append("## Primary Setup Edge")
    lines.append("| Setup | 3m | 6m | Low sample | Release grade |")
    lines.append("| --- | --- | --- | --- | --- |")
    for key, block in (report.get("by_primary_setup") or {}).items():
        lines.append(f"| {key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('low_sample')} | {block.get('release_grade')} |")
    lines.append("")
    if report.get("by_stage_substage"):
        lines.append("## Stage Diagnostics")
        lines.append("| Stage/Substage | 3m | 6m |")
        lines.append("| --- | --- | --- |")
        for key, block in (report.get("by_stage_substage") or {}).items():
            lines.append(f"| {key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} |")
        lines.append("")
    if report.get("by_stage_range_state") or report.get("by_stage_trade_bias"):
        lines.append("## Stage v2 Range Diagnostics")
        lines.append("| Bucket | 3m | 6m |")
        lines.append("| --- | --- | --- |")
        for section in (
            "by_stage_range_state",
            "by_stage_trade_bias",
            "by_stage_quality_bucket",
            "by_short_quality_bucket",
        ):
            for key, block in (report.get(section) or {}).items():
                label = section.replace("by_stage_", "").replace("by_", "")
                lines.append(f"| {label}:{key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} |")
        lines.append("")
    lines.append("## Any Triggered Setup Edge")
    lines.append("| Setup | 3m | 6m | Low sample | Release grade |")
    lines.append("| --- | --- | --- | --- | --- |")
    for key, block in (report.get("by_any_triggered_setup") or {}).items():
        lines.append(f"| {key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('low_sample')} | {block.get('release_grade')} |")
    lines.append("")
    _append_launch_focus_section(lines, report)
    if report.get("by_long_base_phase"):
        lines.append("## Long Base Launch Diagnostics")
        lines.append("| Bucket | 3m | 6m | Low sample | Release grade |")
        lines.append("| --- | --- | --- | --- | --- |")
        for section in (
            "by_long_base_phase",
            "by_long_base_demand_spikes",
            "by_long_base_demand_supply_ratio",
            "by_long_base_dryup_near_pivot",
            "by_long_base_context",
        ):
            for key, block in (report.get(section) or {}).items():
                lines.append(f"| {section.replace('by_long_base_', '')}:{key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('low_sample')} | {block.get('release_grade')} |")
        lines.append("")
    if report.get("by_rwb_squeeze_phase"):
        lines.append("## RWB Squeeze Thrust Diagnostics")
        lines.append("| Bucket | 3m | 6m | Low sample | Release grade |")
        lines.append("| --- | --- | --- | --- | --- |")
        for section in (
            "by_rwb_squeeze_phase",
            "by_rwb_band_width",
            "by_rwb_thrust_rel_volume",
            "by_rwb_prior_attempts",
            "by_rwb_trendline_breakout",
        ):
            for key, block in (report.get(section) or {}).items():
                label = section.replace("by_rwb_", "")
                lines.append(f"| {label}:{key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('low_sample')} | {block.get('release_grade')} |")
        lines.append("")
    if report.get("by_ema_stack_phase"):
        lines.append("## EMA Stack Launch Diagnostics")
        lines.append("| Bucket | 3m | 6m | Low sample | Release grade |")
        lines.append("| --- | --- | --- | --- | --- |")
        for section in (
            "by_ema_stack_phase",
            "by_ema_stack_coil_bars_ago",
            "by_ema_stack_width",
            "by_ema_stack_thrust_rel_volume",
            "by_launch_30w_slope_state",
        ):
            for key, block in (report.get(section) or {}).items():
                label = section.replace("by_ema_stack_", "").replace("by_launch_", "")
                lines.append(f"| {label}:{key} | {_fmt_stat(block, '3m')} | {_fmt_stat(block, '6m')} | {block.get('low_sample')} | {block.get('release_grade')} |")
        lines.append("")
    lines.append("## Tuning Recommendations")
    summary = report.get("tuning_summary") or {}
    for area in ("focus", "accumulation", "guppy"):
        item = summary.get(area, {})
        status = item.get("status", "insufficient_edge")
        lines.append(f"- **{area}**: `{status}`")
        if status == "candidate":
            if area == "focus":
                lines.append(f"  - Blend `{item.get('name')}` on `{item.get('best_topk')}`: `{item.get('blend')}`")
            else:
                lines.append(f"  - Params: `{item.get('params')}`")
        else:
            lines.append("  - No release-grade tuning change. Keep current production thresholds.")
    lines.append("")
    lines.append("## Guardrails")
    lines.append("- A recommendation must beat all-liquid baseline on both 3m and 6m.")
    lines.append("- Mean-only wins are not release-grade if median or win-rate do not confirm.")
    lines.append("- Low-sample findings are research/watch-only, not auto-tuning candidates.")
    return "\n".join(lines) + "\n"
