from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REVIEW_SCHEMA_VERSION = 1
_ACTIONABILITY_ORDER = {
    "actionable_now": 0,
    "near_actionable": 1,
    "forming": 2,
    "watch": 3,
    "extended_too_late": 4,
    "excluded": 5,
}
_EXTENDED_PHASES = {
    "extended",
    "extended_leader",
    "stage_2_extended",
    "vertical_run",
}


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    raise TypeError(f"Unsupported candidate type: {type(value)!r}")


def _float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _first_float(*values: Any) -> float | None:
    for value in values:
        parsed = _float(value)
        if parsed is not None:
            return parsed
    return None


def _pct_distance(price: Any, level: Any) -> float | None:
    price_f = _float(price)
    level_f = _float(level)
    if price_f is None or level_f is None or level_f == 0:
        return None
    return round((price_f / level_f - 1.0) * 100.0, 3)


def _stop_pct(trigger: Any, invalidation: Any) -> float | None:
    trigger_f = _float(trigger)
    stop_f = _float(invalidation)
    if trigger_f is None or stop_f is None or trigger_f <= 0 or stop_f >= trigger_f:
        return None
    return round((trigger_f - stop_f) / trigger_f * 100.0, 3)


def _proposal_id(as_of: str, ticker: str, setup: str) -> str:
    safe_setup = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in setup)
    return f"{as_of}-{ticker.upper()}-{safe_setup}"


def _setup_metrics(candidate: dict, setup_name: str, setup: dict) -> dict:
    raw = setup.get("raw_features") if isinstance(setup.get("raw_features"), dict) else {}
    width = _first_float(
        raw.get("ma_cluster_width_pct"),
        raw.get("weekly_stack_width_pct"),
        raw.get("weekly_rwb_band_width_pct"),
        raw.get("sma_compression_pct"),
        candidate.get("ma_cluster_width_pct"),
        candidate.get("weekly_stack_width_pct"),
        candidate.get("weekly_rwb_band_width_pct"),
        candidate.get("sma_compression_pct"),
    )
    rvol = _first_float(
        raw.get("breakout_rel_volume_20d"),
        raw.get("current_thrust_rel_volume"),
        raw.get("rwb_thrust_rel_volume"),
        raw.get("weekly_breakout_rvol"),
        candidate.get("ma_cluster_breakout_rel_volume_20d"),
        candidate.get("current_thrust_rel_volume"),
        candidate.get("rwb_thrust_rel_volume"),
        candidate.get("weekly_breakout_rvol"),
    )
    close_location = _first_float(
        raw.get("breakout_close_location"),
        raw.get("current_thrust_close_location"),
        raw.get("rwb_thrust_close_location"),
        raw.get("weekly_close_location"),
        candidate.get("ma_cluster_breakout_close_location"),
        candidate.get("current_thrust_close_location"),
        candidate.get("rwb_thrust_close_location"),
    )
    breakout_age = _first_float(
        raw.get("breakout_age_bars"),
        candidate.get("ma_cluster_breakout_age_bars"),
    )
    slope_30w = _first_float(
        raw.get("weekly_30w_slope_pct"),
        candidate.get("ma_cluster_weekly_30w_slope_pct"),
        candidate.get("launch_30w_slope_pct"),
        candidate.get("weekly_30w_slope_pct"),
    )
    sma200_slope = _first_float(
        raw.get("daily_sma200_slope_pct"),
        candidate.get("ma_cluster_sma200_slope_pct"),
    )
    mas_crossed = _first_float(raw.get("mas_crossed"), candidate.get("ma_cluster_mas_crossed"))
    distance_from_structure = _first_float(
        raw.get("distance_from_cluster_top_pct"),
        raw.get("distance_to_cluster_top_pct"),
        candidate.get("ma_cluster_distance_from_top_pct"),
        raw.get("extension_above_stack_pct"),
        raw.get("rwb_extension_above_band_pct"),
    )
    return {
        "width_pct": width,
        "breakout_rvol": rvol,
        "close_location": close_location,
        "breakout_age_bars": int(breakout_age) if breakout_age is not None else None,
        "weekly_30w_slope_pct": slope_30w,
        "sma200_slope_pct": sma200_slope,
        "mas_crossed": int(mas_crossed) if mas_crossed is not None else None,
        "distance_from_structure_pct": distance_from_structure,
        "held_above_structure": raw.get("held_above_cluster", candidate.get("ma_cluster_held_above")),
        "setup_name": setup_name,
    }


def _review_rank(record: dict) -> float:
    setup_score = _float(record.get("setup_score")) or 0.0
    candidate_score = _float(record.get("candidate_score")) or 0.0
    rs = _float(record.get("rs_rating")) or 0.0
    slope = _float(record.get("weekly_30w_slope_pct"))
    rvol = _float(record.get("breakout_rvol"))
    stop = _float(record.get("stop_distance_pct"))
    phase = str(record.get("phase") or "")

    trend_score = 50.0 if slope is None else max(0.0, min(100.0, 50.0 + slope * 12.5))
    volume_score = 45.0 if rvol is None else max(0.0, min(100.0, rvol / 2.0 * 100.0))
    risk_score = 40.0 if stop is None else max(0.0, min(100.0, 100.0 - stop * 10.0))
    value = (
        0.38 * setup_score
        + 0.22 * rs
        + 0.14 * candidate_score
        + 0.10 * trend_score
        + 0.08 * volume_score
        + 0.08 * risk_score
    )
    if record.get("actionability") == "actionable_now":
        value += 8.0
    elif record.get("actionability") == "near_actionable":
        value += 4.0
    if phase in _EXTENDED_PHASES or record.get("actionability") == "extended_too_late":
        value -= 25.0
    if phase == "weak_breakout":
        value -= 8.0
    return round(max(0.0, min(100.0, value)), 1)


def _candidate_setup_records(candidate_value: Any, *, source: str) -> list[dict]:
    candidate = _as_dict(candidate_value)
    ticker = str(candidate.get("ticker") or "").upper()
    as_of = str(candidate.get("as_of") or "")
    if not ticker:
        return []
    setups = candidate.get("setups") if isinstance(candidate.get("setups"), dict) else {}
    primary_setup = str(candidate.get("primary_setup") or "")
    if primary_setup and primary_setup not in setups:
        setups = {
            **setups,
            primary_setup: {
                "setup_name": primary_setup,
                "triggered": True,
                "score": candidate.get("score"),
                "trigger_level": candidate.get("trigger_level"),
                "invalidation_level": candidate.get("invalidation_level"),
                "sub_state": candidate.get("actionability_reason"),
                "warning_flags": [],
                "failed_conditions": [],
                "raw_features": {},
            },
        }

    records: list[dict] = []
    for setup_name, setup_value in setups.items():
        if not isinstance(setup_value, dict):
            continue
        setup_score = _float(setup_value.get("score")) or 0.0
        triggered = bool(setup_value.get("triggered"))
        if not (triggered or setup_score >= 50.0 or setup_name == primary_setup):
            continue
        trigger = _first_float(setup_value.get("trigger_level"), candidate.get("trigger_level"))
        invalidation = _first_float(
            setup_value.get("invalidation_level"), candidate.get("invalidation_level")
        )
        phase = setup_value.get("sub_state")
        actionability = str(candidate.get("actionability") or ("excluded" if source == "excluded" else "watch"))
        warning_flags = [str(v) for v in (setup_value.get("warning_flags") or [])]
        candidate_flags = [
            str(flag.get("code"))
            for flag in (candidate.get("flags") or [])
            if isinstance(flag, dict) and flag.get("code")
        ]
        metrics = _setup_metrics(candidate, str(setup_name), setup_value)
        record = {
            "proposal_id": _proposal_id(as_of, ticker, str(setup_name)),
            "ticker": ticker,
            "as_of": as_of,
            "setup": str(setup_name),
            "phase": phase,
            "setup_triggered": triggered,
            "actionability": actionability,
            "actionability_reason": candidate.get("actionability_reason"),
            "source": source,
            "scan_price": _float(candidate.get("price")),
            "trigger": trigger,
            "invalidation": invalidation,
            "distance_to_trigger_pct": _pct_distance(candidate.get("price"), trigger),
            "stop_distance_pct": _stop_pct(trigger, invalidation),
            "setup_score": setup_score,
            "candidate_score": _float(candidate.get("score")),
            "focus_score": _float(candidate.get("focus_score")),
            "rs_rating": _float(candidate.get("rs_rating")),
            "rs_score_3m": _float(candidate.get("rs_score_3m")),
            "rs_score_6m": _float(candidate.get("rs_score_6m")),
            "sector": candidate.get("sector"),
            "industry": candidate.get("industry"),
            "data_status": candidate.get("data_status", "OK"),
            "m_and_a_confidence": candidate.get("m_and_a_confidence", "none"),
            "next_earnings_date": candidate.get("next_earnings_date"),
            "warnings": sorted(set(warning_flags + candidate_flags + list(candidate.get("data_quality_issues") or []))),
            "failed_conditions": [str(v) for v in (setup_value.get("failed_conditions") or [])],
            **metrics,
        }
        record["review_rank"] = _review_rank(record)
        records.append(record)
    return records


def build_review_records(
    candidates: Iterable[Any],
    excluded: Iterable[Any] | None = None,
    *,
    max_per_setup: int = 500,
) -> list[dict]:
    records: list[dict] = []
    for candidate in candidates:
        records.extend(_candidate_setup_records(candidate, source="candidate"))
    for candidate in excluded or []:
        records.extend(_candidate_setup_records(candidate, source="excluded"))

    by_setup: dict[str, list[dict]] = {}
    for record in records:
        by_setup.setdefault(record["setup"], []).append(record)
    selected: list[dict] = []
    for setup_records in by_setup.values():
        setup_records.sort(
            key=lambda row: (
                _ACTIONABILITY_ORDER.get(str(row.get("actionability")), 9),
                -(row.get("review_rank") or 0),
                -(row.get("setup_score") or 0),
                -(row.get("rs_rating") or 0),
                row.get("ticker") or "",
            )
        )
        selected.extend(setup_records[: max(1, max_per_setup)])
    selected.sort(
        key=lambda row: (
            _ACTIONABILITY_ORDER.get(str(row.get("actionability")), 9),
            -(row.get("review_rank") or 0),
            row.get("setup") or "",
            row.get("ticker") or "",
        )
    )
    return selected


def filter_review_records(
    records: Iterable[dict],
    *,
    setup: str | None = None,
    actionability: str | Iterable[str] | None = None,
    min_rs: float | None = None,
    min_score: float | None = None,
    max_width: float | None = None,
    min_rvol: float | None = None,
    min_close_location: float | None = None,
    max_breakout_age: int | None = None,
    require_30w_up: bool = False,
    max_stop_pct: float | None = None,
    include_excluded: bool = False,
    limit: int = 20,
) -> list[dict]:
    if isinstance(actionability, str):
        allowed = {part.strip() for part in actionability.split(",") if part.strip()}
    elif actionability is None:
        allowed = set()
    else:
        allowed = {str(v) for v in actionability}

    out: list[dict] = []
    for record in records:
        if setup and record.get("setup") != setup:
            continue
        if allowed and record.get("actionability") not in allowed:
            continue
        if not include_excluded and record.get("source") == "excluded":
            continue
        if min_rs is not None and (_float(record.get("rs_rating")) or -math.inf) < min_rs:
            continue
        if min_score is not None and (_float(record.get("setup_score")) or -math.inf) < min_score:
            continue
        width = _float(record.get("width_pct"))
        if max_width is not None and (width is None or width > max_width):
            continue
        rvol = _float(record.get("breakout_rvol"))
        if min_rvol is not None and (rvol is None or rvol < min_rvol):
            continue
        close_location = _float(record.get("close_location"))
        if min_close_location is not None and (
            close_location is None or close_location < min_close_location
        ):
            continue
        age = record.get("breakout_age_bars")
        if max_breakout_age is not None and (age is None or int(age) > max_breakout_age):
            continue
        slope = _float(record.get("weekly_30w_slope_pct"))
        if require_30w_up and (slope is None or slope <= 0):
            continue
        stop = _float(record.get("stop_distance_pct"))
        if max_stop_pct is not None and (stop is None or stop > max_stop_pct):
            continue
        out.append(record)

    out.sort(
        key=lambda row: (
            _ACTIONABILITY_ORDER.get(str(row.get("actionability")), 9),
            -(row.get("review_rank") or 0),
            -(row.get("setup_score") or 0),
            -(row.get("rs_rating") or 0),
        )
    )
    return out[: max(1, min(int(limit), 200))]


def explain_review_record(records: Iterable[dict], ticker: str, setup: str | None = None) -> dict | None:
    ticker_up = ticker.upper()
    matches = [
        row
        for row in records
        if str(row.get("ticker") or "").upper() == ticker_up
        and (setup is None or row.get("setup") == setup)
    ]
    if not matches:
        return None
    matches.sort(key=lambda row: row.get("review_rank") or 0, reverse=True)
    return matches[0]


def _bucket_records(records: list[dict]) -> dict[str, list[dict]]:
    buckets = {
        "actionable_now": [],
        "near_actionable": [],
        "forming": [],
        "watch": [],
        "extended_too_late": [],
        "excluded": [],
    }
    for record in records:
        bucket = str(record.get("actionability") or "watch")
        if record.get("source") == "excluded" and bucket not in buckets:
            bucket = "excluded"
        buckets.setdefault(bucket, []).append(record)
    return buckets


def write_review_artifacts(
    output_dir: str | Path,
    candidates: Iterable[Any],
    excluded: Iterable[Any] | None,
    metadata: dict,
) -> dict[str, Path]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    records = build_review_records(candidates, excluded)
    generated_at = datetime.now(timezone.utc).isoformat()
    run_summary = {
        key: metadata.get(key)
        for key in (
            "run_id",
            "base_date",
            "scan_date",
            "market_data_date",
            "market_regime",
            "candidate_count",
            "valid_count",
            "coverage_pct",
            "data_status",
            "partial",
            "partial_reason",
            "ai_ranking",
            "ai_skip_reason",
            "release_eligible",
        )
    }
    payload = {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "generated_at": generated_at,
        "run": run_summary,
        "count": len(records),
        "candidates": records,
    }
    review_path = out / "review_candidates.json"
    review_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    setup_dir = out / "setup_candidates"
    setup_dir.mkdir(parents=True, exist_ok=True)
    paths = {"review_candidates": review_path}
    setup_names = sorted({str(row.get("setup")) for row in records if row.get("setup")})
    for setup_name in setup_names:
        setup_records = [row for row in records if row.get("setup") == setup_name]
        setup_payload = {
            "schema_version": REVIEW_SCHEMA_VERSION,
            "generated_at": generated_at,
            "run": run_summary,
            "setup": setup_name,
            "count": len(setup_records),
            "buckets": _bucket_records(setup_records),
        }
        setup_path = setup_dir / f"{setup_name}.json"
        setup_path.write_text(json.dumps(setup_payload, indent=2), encoding="utf-8")
        paths[setup_name] = setup_path
    return paths
