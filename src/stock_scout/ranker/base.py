from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

if TYPE_CHECKING:
    from stock_scout.ranker.cache import RankerCache

from stock_scout.config.schema import AIRankerConfig, Settings
from stock_scout.ranker.io_schema import RankedCandidate, RankerInput, RankerOutput
from stock_scout.scoring.models import Candidate
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)

_COMPACT_RAW_FEATURES: dict[str, set[str]] = {
    "accumulation_base": {
        "accumulation_score",
        "accumulation_phase",
        "institutional_footprint_score",
        "base_quality_score",
        "sma_compression_pct",
        "support_volume_events",
        "dryup_after_accumulation",
        "base_length_bars",
        "base_depth_pct",
        "distance_to_pivot_pct",
        "up_down_vol_ratio_50d",
        "volume_dryup_score",
        "higher_lows",
        "rs_turning_up",
        "weekly_30w_slope_pct",
        "above_30w_sma",
        "near_30w_sma",
    },
    "long_base_launch": {
        "long_base_score",
        "long_base_phase",
        "demand_spike_count",
        "demand_breakout_count",
        "low_volume_pullback_count",
        "demand_supply_ratio",
        "dryup_near_pivot",
        "dryup_rel_volume_near_pivot",
        "weekly_base_length_bars",
        "monthly_base_length_bars",
        "monthly_secular_base",
        "support_hold_after_demand",
        "guppy_compression_state",
        "weekly_guppy_state",
        "weekly_guppy_rlc",
        "weekly_guppy_spread_pct",
        "rs_turning_up",
        "distance_to_pivot_pct",
        "launch_volume_expansion",
        "weekly_30w_slope_pct",
        "extension_above_30w_pct",
    },
    "crash_base_stage1": {
        "crash_base_score",
        "crash_base_phase",
        "drawdown_5y_pct",
        "current_below_5y_peak_pct",
        "base_age_weeks",
        "base_depth_pct",
        "range_position",
        "resistance_level",
        "resistance_attempt_count",
        "trendline_attempt_count",
        "trendline_breakout_5y",
        "weekly_breakout_rvol",
        "high_rvol_accumulation",
        "low_volume_pullback",
        "daily_rvol_headsup",
        "daily_rvol",
        "special_alert_level",
        "weekly_30w_slope_pct",
        "above_30w_sma",
    },
    "rwb_squeeze_thrust": {
        "rwb_squeeze_score",
        "rwb_squeeze_phase",
        "weekly_rwb_state",
        "weekly_rwb_band_width_pct",
        "weekly_short_group_width_pct",
        "weekly_long_group_width_pct",
        "weekly_rwb_spread_pct",
        "weekly_30w_slope_pct",
        "price_above_rwb_band",
        "rwb_thrust_rel_volume",
        "rwb_thrust_close_location",
        "prior_rwb_thrust_attempts",
        "weekly_trendline_breakout",
        "rwb_extension_above_band_pct",
        "rs_turning_up",
    },
    "ema_stack_launch": {
        "ema_stack_launch_score",
        "ema_stack_phase",
        "recent_coil_date",
        "recent_coil_bars_ago",
        "recent_coil_score",
        "long_ema_compression_score",
        "short_ema_compression_score",
        "ema_stack_relationship_score",
        "ema_stack_thrust_score",
        "prior_pressure_score",
        "weekly_stack_width_pct",
        "weekly_short_ema_width_pct",
        "weekly_long_ema_width_pct",
        "current_thrust_rel_volume",
        "current_thrust_close_location",
        "price_above_stack_top",
        "prior_stack_thrust_attempts",
        "extension_above_stack_pct",
        "weekly_30w_slope_pct",
        "rs_turning_up",
        "ema_stack_ignition",
    },
    "guppy": {
        "guppy_state",
        "guppy_weekly_state",
        "guppy_rlc",
        "guppy_spread_pct",
        "guppy_short_group_width_pct",
        "guppy_long_group_width_pct",
        "bars_since_guppy_rwb_cross",
        "guppy_tight",
        "short_group_rising",
        "long_group_rising",
        "extension_above_long_group_pct",
    },
    "weinstein": {
        "stage_1_to_2_transition",
        "weeks_since_breakout",
        "weekly_vol_ratio",
        "distance_to_30w_sma_pct",
        "sma_30w_rising",
        "sma_30w_inflecting_up",
        "sma_30w_slope_pct_over_lookback",
        "sma_30w_prior_slope_pct",
        "rs_trend",
        "pre_base_ok",
    },
    "minervini": {
        "trend_template_pass",
        "vcp_tightening",
        "pivot_price",
        "extension_pct",
        "distance_to_52w_high_pct",
        "distance_to_52w_low_pct",
        "rs_score_6m",
    },
    "tight_breakout": {
        "pivot_price",
        "distance_to_pivot_pct",
        "atr_contraction_ratio",
        "volume_dryup_ratio",
        "tight_range_days",
        "range_pct",
    },
    "glb": {
        "glb_level",
        "distance_to_glb_pct",
        "glb_days_held",
        "resistance_touches",
        "bars_since_cross",
        "volume_ratio_50d",
        "atr_extension_multiples",
    },
    "ema_cross": {
        "daily_bars_since_ema_cross_up",
        "weekly_bars_since_ema_cross_up",
        "ema10",
        "ema20",
    },
    "high_rs": {
        "distance_to_52w_high_pct",
        "extension_above_sma50_pct",
        "rs_line_at_52w_high",
        "rs_score_3m",
        "rs_score_6m",
        "vcp_score",
    },
}


@dataclass
class RankerCallResult:
    ranked: list[RankedCandidate]
    raw_response: str
    parsed_ok: bool
    error: str | None = None
    cost_usd_estimate: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_used: str = ""


def _clean_compact_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [_clean_compact_value(v) for v in value if v is not None]
    if isinstance(value, dict):
        cleaned = {k: _clean_compact_value(v) for k, v in value.items() if v is not None}
        return {k: v for k, v in cleaned.items() if v not in ({}, [])}
    return value


_COMPACT_SETUP_LIMIT = 4
_COMPACT_SETUP_PRIORITY = {
    "ema_stack_launch": 95,
    "rwb_squeeze_thrust": 92,
    "crash_base_stage1": 90,
    "long_base_launch": 88,
    "accumulation_base": 84,
    "weinstein": 74,
    "minervini": 72,
    "guppy": 68,
    "ema_cross": 64,
    "glb": 58,
    "tight_breakout": 54,
    "high_rs": 45,
}


def _score_value(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _compact_setup_priority(candidate: Candidate, name: str, setup) -> tuple[float, float]:
    base = float(_COMPACT_SETUP_PRIORITY.get(name, 25))
    if candidate.primary_setup == name:
        base += 50.0
    if name in {"ema_stack_launch", "rwb_squeeze_thrust", "crash_base_stage1", "long_base_launch", "accumulation_base"}:
        base += 10.0
    return (base, _score_value(setup.score))


def _compact_setup_items(candidate: Candidate) -> dict[str, Any]:
    triggered = [(name, setup) for name, setup in candidate.setups.items() if setup.triggered]
    triggered.sort(key=lambda item: _compact_setup_priority(candidate, item[0], item[1]), reverse=True)
    return dict(triggered[:_COMPACT_SETUP_LIMIT])


def _compact_accumulation_active(candidate: Candidate) -> bool:
    phase = str(candidate.accumulation_phase or "")
    return (
        candidate.primary_setup == "accumulation_base"
        or _score_value(candidate.accumulation_score) >= 65.0
        or phase in {"tightening", "transitioning", "breakout_ready"}
    )


def _compact_long_base_active(candidate: Candidate) -> bool:
    phase = str(candidate.long_base_phase or "")
    return (
        candidate.primary_setup == "long_base_launch"
        or _score_value(candidate.long_base_score) >= 50.0
        or phase in {"accumulating", "drying_up", "compression", "launching"}
    )


def _compact_crash_base_active(candidate: Candidate) -> bool:
    alert = str(candidate.special_alert_level or "")
    return (
        candidate.primary_setup == "crash_base_stage1"
        or _score_value(candidate.crash_base_score) >= 50.0
        or alert.startswith("tier")
    )


def _compact_rwb_active(candidate: Candidate) -> bool:
    return candidate.rwb_squeeze_phase is not None or _score_value(candidate.rwb_squeeze_score) > 0.0


def _compact_ema_stack_active(candidate: Candidate) -> bool:
    phase = str(candidate.ema_stack_phase or "")
    return (
        candidate.primary_setup == "ema_stack_launch"
        or _score_value(candidate.ema_stack_launch_score) >= 58.0
        or phase in {"early_ignition", "stack_thrust", "watch_squeeze", "follow_through"}
    )


def _setup_payload(name: str, setup, *, compact: bool, include_raw: bool) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sub_state": setup.sub_state,
        "score": setup.score,
        "trigger_level": setup.trigger_level,
        "invalidation_level": setup.invalidation_level,
        "reasons": setup.reasons[:1] if compact else setup.reasons,
        "warnings": setup.warning_flags[:2] if compact else setup.warning_flags,
    }
    if not compact:
        base["triggered"] = setup.triggered
    if compact:
        if setup.failed_conditions:
            base["failed_conditions"] = setup.failed_conditions[:1]
        keys = _COMPACT_RAW_FEATURES.get(name, set())
        features = {k: v for k, v in setup.raw_features.items() if k in keys}
        if features:
            base["features"] = features
    else:
        base["failed_conditions"] = setup.failed_conditions
        if include_raw:
            base["raw_features"] = setup.raw_features
    return _clean_compact_value(base)


def candidates_to_ranker_input(
    candidates: list[Candidate],
    cfg: AIRankerConfig,
    as_of: str,
    primary_provider: str,
    secondary_provider: str | None,
    universe_size: int,
    top_n: int | None = None,
) -> RankerInput:
    from stock_scout.ranker.io_schema import RankerCandidateInput

    max_candidates = top_n if top_n is not None else getattr(cfg, "max_candidates", len(candidates))
    compact = bool(getattr(cfg, "compact_input", False))
    include_raw = bool(getattr(cfg, "include_raw_features", not compact))
    value = _clean_compact_value if compact else (lambda x: x)
    items = []
    for c in candidates[:max_candidates]:
        acc_active = not compact or _compact_accumulation_active(c)
        long_active = not compact or _compact_long_base_active(c)
        crash_active = not compact or _compact_crash_base_active(c)
        rwb_active = not compact or _compact_rwb_active(c)
        ema_stack_active = not compact or _compact_ema_stack_active(c)
        setup_items = _compact_setup_items(c) if compact else {name: s for name, s in c.setups.items() if s.triggered}
        items.append(
            RankerCandidateInput(
                ticker=c.ticker,
                as_of=c.as_of,
                sector=c.sector,
                industry=c.industry,
                close=value(c.price),
                avg_dollar_volume_50d=value(c.avg_dollar_volume_50d),
                distance_to_52w_high_pct=value(c.distance_to_52w_high_pct),
                sma50=None if compact else c.sma50,
                sma150=None if compact else c.sma150,
                sma200=None if compact else c.sma200,
                sma200_rising=None,
                rs_score_3m=value(c.rs_score_3m),
                rs_score_6m=value(c.rs_score_6m),
                atr20=value(c.atr20),
                volume_ratio_50d=value(c.volume_ratio_50d),
                rs_rating=value(c.rs_rating),
                actionability=c.actionability,
                actionability_reason=c.actionability_reason,
                focus_score=value(c.focus_score),
                pocket_pivot=c.pocket_pivot,
                up_down_vol_ratio_50d=value(c.up_down_vol_ratio_50d),
                accumulation_score=value(c.accumulation_score) if acc_active else None,
                accumulation_phase=c.accumulation_phase if acc_active else None,
                institutional_footprint_score=value(c.institutional_footprint_score) if acc_active else None,
                base_quality_score=value(c.base_quality_score) if acc_active else None,
                sma_compression_pct=value(c.sma_compression_pct) if acc_active else None,
                support_volume_events=c.support_volume_events if acc_active else None,
                dryup_after_accumulation=c.dryup_after_accumulation if acc_active else None,
                base_length_bars=c.base_length_bars if acc_active else None,
                base_depth_pct=value(c.base_depth_pct) if acc_active else None,
                long_base_score=value(c.long_base_score) if long_active else None,
                long_base_phase=c.long_base_phase if long_active else None,
                demand_spike_count=c.demand_spike_count if long_active else None,
                low_volume_pullback_count=c.low_volume_pullback_count if long_active else None,
                demand_supply_ratio=value(c.demand_supply_ratio) if long_active else None,
                dryup_near_pivot=c.dryup_near_pivot if long_active else None,
                weekly_base_length_bars=c.weekly_base_length_bars if long_active else None,
                monthly_base_length_bars=c.monthly_base_length_bars if long_active else None,
                support_hold_after_demand=c.support_hold_after_demand if long_active else None,
                guppy_compression_state=c.guppy_compression_state if long_active else None,
                rs_turning_up=c.rs_turning_up if (acc_active or long_active or crash_active or rwb_active or ema_stack_active) else None,
                crash_base_score=value(c.crash_base_score) if crash_active else None,
                crash_base_phase=c.crash_base_phase if crash_active else None,
                drawdown_5y_pct=value(c.drawdown_5y_pct) if crash_active else None,
                base_age_weeks=c.base_age_weeks if crash_active else None,
                resistance_attempt_count=c.resistance_attempt_count if crash_active else None,
                trendline_attempt_count=c.trendline_attempt_count if crash_active else None,
                trendline_breakout_5y=c.trendline_breakout_5y if crash_active else None,
                weekly_breakout_rvol=value(c.weekly_breakout_rvol) if crash_active else None,
                daily_rvol_headsup=c.daily_rvol_headsup if crash_active else None,
                special_alert_level=c.special_alert_level if crash_active else None,
                weinstein_stage=c.weinstein_stage,
                weinstein_substage=c.weinstein_substage,
                weinstein_stage_quality_score=value(c.weinstein_stage_quality_score),
                weinstein_stage_origin=c.weinstein_stage_origin,
                weinstein_ext_pct=value(c.weinstein_ext_pct),
                weinstein_resistance_zone_high=value(c.weinstein_resistance_zone_high),
                weinstein_support_zone_low=value(c.weinstein_support_zone_low),
                long_term_context=c.long_term_context,
                secular_recovery_score=value(c.secular_recovery_score),
                near_secular_resistance=c.near_secular_resistance,
                long_term_drawdown_pct=value(c.long_term_drawdown_pct),
                rwb_squeeze_score=value(c.rwb_squeeze_score) if rwb_active else None,
                rwb_squeeze_phase=c.rwb_squeeze_phase if rwb_active else None,
                weekly_rwb_state=c.weekly_rwb_state if rwb_active else None,
                weekly_rwb_band_width_pct=value(c.weekly_rwb_band_width_pct) if rwb_active else None,
                weekly_short_group_width_pct=value(c.weekly_short_group_width_pct) if rwb_active else None,
                weekly_long_group_width_pct=value(c.weekly_long_group_width_pct) if rwb_active else None,
                weekly_rwb_spread_pct=value(c.weekly_rwb_spread_pct) if rwb_active else None,
                weekly_30w_slope_pct=value(c.weekly_30w_slope_pct) if rwb_active else None,
                price_above_rwb_band=c.price_above_rwb_band if rwb_active else None,
                rwb_thrust_rel_volume=value(c.rwb_thrust_rel_volume) if rwb_active else None,
                rwb_thrust_close_location=value(c.rwb_thrust_close_location) if rwb_active else None,
                prior_rwb_thrust_attempts=c.prior_rwb_thrust_attempts if rwb_active else None,
                weekly_trendline_breakout=c.weekly_trendline_breakout if rwb_active else None,
                rwb_extension_above_band_pct=value(c.rwb_extension_above_band_pct) if rwb_active else None,
                launch_30w_slope_pct=value(c.launch_30w_slope_pct) if (long_active or rwb_active or ema_stack_active) else None,
                launch_30w_slope_state=c.launch_30w_slope_state if (long_active or rwb_active or ema_stack_active) else None,
                ema_stack_launch_score=value(c.ema_stack_launch_score) if ema_stack_active else None,
                ema_stack_phase=c.ema_stack_phase if ema_stack_active else None,
                recent_coil_date=c.recent_coil_date if ema_stack_active else None,
                recent_coil_bars_ago=c.recent_coil_bars_ago if ema_stack_active else None,
                recent_coil_score=value(c.recent_coil_score) if ema_stack_active else None,
                long_ema_compression_score=value(c.long_ema_compression_score) if ema_stack_active else None,
                short_ema_compression_score=value(c.short_ema_compression_score) if ema_stack_active else None,
                ema_stack_relationship_score=value(c.ema_stack_relationship_score) if ema_stack_active else None,
                ema_stack_thrust_score=value(c.ema_stack_thrust_score) if ema_stack_active else None,
                prior_pressure_score=value(c.prior_pressure_score) if ema_stack_active else None,
                weekly_stack_width_pct=value(c.weekly_stack_width_pct) if ema_stack_active else None,
                weekly_short_ema_width_pct=value(c.weekly_short_ema_width_pct) if ema_stack_active else None,
                weekly_long_ema_width_pct=value(c.weekly_long_ema_width_pct) if ema_stack_active else None,
                current_thrust_rel_volume=value(c.current_thrust_rel_volume) if ema_stack_active else None,
                current_thrust_close_location=value(c.current_thrust_close_location) if ema_stack_active else None,
                price_above_stack_top=c.price_above_stack_top if ema_stack_active else None,
                prior_stack_thrust_attempts=c.prior_stack_thrust_attempts if ema_stack_active else None,
                extension_above_stack_pct=value(c.extension_above_stack_pct) if ema_stack_active else None,
                deterministic_score=value(c.score),
                primary_setup=c.primary_setup,
                trigger_level=c.trigger_level,
                invalidation_level=c.invalidation_level,
                setups={
                    name: _setup_payload(name, s, compact=compact, include_raw=include_raw)
                    for name, s in setup_items.items()
                },
                flags=[f.code for f in c.flags],
                data_status=c.data_status,
                m_and_a_confidence=c.m_and_a_confidence,
                next_earnings_date=c.next_earnings_date,
                insider_buying=c.insider_buying,
                float_shares=value(c.float_shares),
                short_pct_float=value(c.short_pct_float),
                alert_suggestions=[] if compact else c.alert_suggestions,
            )
        )
    return RankerInput(
        as_of_date=as_of,
        primary_provider=primary_provider,
        secondary_provider=secondary_provider,
        universe_size=universe_size,
        candidates_count=len(items),
        candidates=items,
    )


def extract_json(text: str) -> str:
    """Strip code fences and locate the outermost JSON object in a model response."""
    text = text.strip()
    # Remove ```json ... ``` fences if present
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    # Find first JSON object or array. Some free models return the ranked array
    # directly even though the requested shape is {"ranked": [...]}.
    first_arr = text.find("[")
    first = text.find("{")
    if first_arr >= 0 and (first < 0 or first_arr < first):
        last_arr = text.rfind("]")
        if last_arr > first_arr:
            return text[first_arr : last_arr + 1]
    # Find first '{' to last '}'
    last = text.rfind("}")
    if first >= 0 and last > first:
        return text[first : last + 1]
    return text


def _load_loose_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Free models occasionally leave trailing commas before object/list ends.
        cleaned = re.sub(r",\s*([}\]])", r"\1", text)
        return json.loads(cleaned)


def _normalize_setup_type(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    cleaned = value.strip().lower().replace("_", " ").replace("-", " ")
    if cleaned in {"glb", "green line breakout"}:
        return "GLB"
    if "minervini" in cleaned or "vcp" in cleaned:
        return "Minervini"
    if "crash" in cleaned or ("stage" in cleaned and "base" in cleaned and "drawdown" in cleaned):
        return "CrashBase"
    if "weinstein" in cleaned or "stage" in cleaned:
        return "Weinstein"
    if "high" in cleaned and "rs" in cleaned:
        return "HighRS"
    if "rwb" in cleaned and ("squeeze" in cleaned or "thrust" in cleaned):
        return "RWBSqueeze"
    if "ema stack" in cleaned or "stack launch" in cleaned or "ignition" in cleaned:
        return "EMAStackLaunch"
    if "guppy" in cleaned or "gmma" in cleaned or "rwb" in cleaned:
        return "Guppy"
    if "long base" in cleaned or "longbase" in cleaned or "launch" in cleaned or "secular" in cleaned:
        return "LongBase"
    if "accum" in cleaned or "footprint" in cleaned or "base" in cleaned:
        return "Accumulation"
    if "tight" in cleaned or "ema" in cleaned:
        return "Tight"
    if "mixed" in cleaned:
        return "Mixed"
    return value


def _normalize_verdict(value: Any) -> Any:
    if not isinstance(value, str):
        return value or "watch"
    cleaned = value.strip().lower().replace("_", " ").replace("-", " ")
    if cleaned in {"buy", "action", "actionable now", "near actionable"}:
        return "actionable"
    if cleaned in {"extended too late", "too extended", "late"}:
        return "extended"
    if cleaned in {"reject", "reject false positive", "reject extended", "reject insufficient data"}:
        if "extended" in cleaned:
            return "extended"
        if "insufficient" in cleaned:
            return "insufficient_data"
        return "avoid"
    if cleaned in {"hold", "monitor", "forming", "watch only"}:
        return "watch"
    if cleaned in {"insufficient", "insufficient data", "not enough data"}:
        return "insufficient_data"
    if cleaned in {"avoid for now", "avoid", "skip"}:
        return "avoid"
    return value


def _normalize_entry_style(value: Any, verdict: Any) -> Any:
    if not isinstance(value, str):
        if verdict in {"avoid", "extended"}:
            return "avoid_for_now"
        if verdict == "insufficient_data":
            return "insufficient_data"
        return "wait_for_pullback"
    cleaned = value.strip().lower().replace("-", "_").replace(" ", "_")
    mapping = {
        "breakout_buy": "breakout",
        "buy_breakout": "breakout",
        "anticipate": "anticipation",
        "early": "anticipation",
        "pullback": "wait_for_pullback",
        "wait": "wait_for_pullback",
        "avoid": "avoid_for_now",
        "avoid_now": "avoid_for_now",
        "insufficient": "insufficient_data",
    }
    return mapping.get(cleaned, cleaned)


def _normalize_confidence(value: Any) -> Any:
    if not isinstance(value, str):
        return "medium"
    cleaned = value.strip().lower()
    if cleaned in {"very high", "strong"}:
        return "high"
    if cleaned in {"weak", "watch"}:
        return "low"
    if cleaned in {"low", "medium", "high"}:
        return cleaned
    return "medium"


def _normalize_pivot_clarity(value: Any) -> Any:
    if not isinstance(value, str):
        return "ambiguous"
    cleaned = value.strip().lower()
    if cleaned in {"clear", "ambiguous", "none"}:
        return cleaned
    if "no" in cleaned:
        return "none"
    if "clear" in cleaned:
        return "clear"
    return "ambiguous"


def _normalize_ranker_output(data: Any) -> Any:
    """Be forgiving with free-model JSON while preserving the public schema."""
    if isinstance(data, list):
        data = {"ranked": data}
    if not isinstance(data, dict):
        return data
    ranked = data.get("ranked")
    if not isinstance(ranked, list):
        return data
    for item in ranked:
        if not isinstance(item, dict):
            continue
        item["setup_type"] = _normalize_setup_type(item.get("setup_type"))
        item["verdict"] = _normalize_verdict(item.get("verdict"))
        item["ideal_entry_style"] = _normalize_entry_style(item.get("ideal_entry_style"), item.get("verdict"))
        item["confidence_level"] = _normalize_confidence(item.get("confidence_level"))
        item["pivot_clarity"] = _normalize_pivot_clarity(item.get("pivot_clarity"))
        if not item.get("setup_type"):
            item["setup_type"] = "Mixed"
        if item.get("score") is None:
            item["score"] = 50.0
        item.setdefault("overall_rank", None)
        item.setdefault("bullish_factors", [])
        item.setdefault("warning_factors", [])
        item.setdefault("short_comment", "")
        if not isinstance(item.get("risk_reward"), dict):
            item["risk_reward"] = {}
        fp = item.get("false_positive_check")
        if not isinstance(fp, dict):
            fp = {}
            item["false_positive_check"] = fp
        for key in (
            "m_and_a_clues",
            "stale_data_clues",
            "low_liquidity_tightness",
            "no_clear_pivot",
        ):
            if not isinstance(fp.get(key), bool):
                fp[key] = False
        if fp.get("notes") is None:
            fp["notes"] = ""
    return data


def parse_response(raw: str) -> tuple[list[RankedCandidate] | None, str | None]:
    """Try to parse the LLM response. Returns (ranked_list, error_str)."""
    try:
        body = extract_json(raw)
        data = _normalize_ranker_output(_load_loose_json(body))
        out = RankerOutput.model_validate(data)
        return out.ranked, None
    except (json.JSONDecodeError, ValidationError) as e:
        return None, str(e)


class BaseRanker(ABC):
    name: str = "base"

    def __init__(self, cfg: AIRankerConfig):
        self.cfg = cfg

    @abstractmethod
    def rank(self, ranker_input: RankerInput) -> RankerCallResult: ...


def build_ranker(settings: Settings) -> BaseRanker | None:
    cfg = settings.ai_ranker
    if not cfg.enabled or cfg.provider == "none":
        return None
    if cfg.provider == "claude":
        from stock_scout.ranker.claude_ranker import ClaudeRanker

        return ClaudeRanker(cfg)
    if cfg.provider == "openai":
        from stock_scout.ranker.openai_ranker import OpenAIRanker

        return OpenAIRanker(cfg)
    if cfg.provider == "mistral":
        from stock_scout.ranker.mistral_ranker import MistralRanker

        return MistralRanker(cfg)
    if cfg.provider == "groq":
        from stock_scout.ranker.groq_ranker import GroqRanker

        return GroqRanker(cfg)
    if cfg.provider == "ollama":
        from stock_scout.ranker.ollama_ranker import OllamaRanker

        return OllamaRanker(cfg)
    raise ValueError(f"Unknown AI provider: {cfg.provider}")


def _ranker_for(cfg: AIRankerConfig, provider: str) -> BaseRanker:
    """Build a ranker for an explicit provider, reusing `cfg`'s other fields."""
    if provider == "claude":
        from stock_scout.ranker.claude_ranker import ClaudeRanker

        return ClaudeRanker(cfg)
    if provider == "openai":
        from stock_scout.ranker.openai_ranker import OpenAIRanker

        return OpenAIRanker(cfg)
    if provider == "mistral":
        from stock_scout.ranker.mistral_ranker import MistralRanker

        return MistralRanker(cfg)
    if provider == "groq":
        from stock_scout.ranker.groq_ranker import GroqRanker

        return GroqRanker(cfg)
    if provider == "ollama":
        from stock_scout.ranker.ollama_ranker import OllamaRanker

        return OllamaRanker(cfg)
    raise ValueError(f"Unknown AI provider: {provider}")


def build_ranker_chain(settings: Settings) -> list[tuple[str, BaseRanker]]:
    """Build the ordered list of (label, ranker) to try: the primary provider
    first, then each entry in `ai_ranker.fallback_chain`. Each gets its own
    config clone so the right model name is sent."""
    cfg = settings.ai_ranker
    if not cfg.enabled or cfg.provider == "none":
        return []
    chain: list[tuple[str, BaseRanker]] = []
    seen: set[tuple[str, str]] = set()

    primary = build_ranker(settings)
    if primary is not None:
        chain.append((f"{cfg.provider}/{cfg.model}", primary))
        seen.add((cfg.provider, cfg.model))

    for entry in cfg.fallback_chain:
        key = (entry.provider, entry.model)
        if key in seen:
            continue
        sub_cfg = cfg.model_copy(update={"provider": entry.provider, "model": entry.model})
        try:
            chain.append((f"{entry.provider}/{entry.model}", _ranker_for(sub_cfg, entry.provider)))
            seen.add(key)
        except Exception as e:  # noqa: BLE001
            log.warning("ranker_chain.build_failed", provider=entry.provider, error=str(e))
    return chain


def rank_with_fallback(
    chain: list[tuple[str, BaseRanker]],
    ranker_input: RankerInput,
    cache: "RankerCache | None" = None,
) -> tuple[RankerCallResult | None, str]:
    """Run the chain in order. Returns (result, label_used). Advances to the
    next provider on exception, unparseable output, or empty ranking. Returns
    the LAST attempt's result if all fail (so the caller still has diagnostics).

    If a `cache` is supplied, a successful ranking is memoized by a hash of the
    chain + input; an exact re-run returns the cached verdicts without calling
    any provider.
    """
    chain_label = " → ".join(label for label, _ in chain)
    ckey = cache.key(chain_label, ranker_input) if (cache and cache.enabled) else None
    if ckey:
        hit = cache.get(ckey)
        if hit is not None:
            ranked, meta = hit
            log.info("ranker_cache.hit", provider=meta.get("model_used") or chain_label)
            return (
                RankerCallResult(
                    ranked=ranked,
                    raw_response=meta.get("raw_response", ""),
                    parsed_ok=True,
                    cost_usd_estimate=0.0,  # served from cache — no new spend
                    input_tokens=meta.get("input_tokens"),
                    output_tokens=meta.get("output_tokens"),
                    model_used=meta.get("model_used", ""),
                ),
                meta.get("label", chain[0][0] if chain else ""),
            )

    last: RankerCallResult | None = None
    for label, ranker in chain:
        try:
            result = ranker.rank(ranker_input)
        except Exception as e:  # noqa: BLE001
            log.warning("ranker_chain.provider_error", provider=label, error=str(e))
            continue
        last = result
        if result.parsed_ok and result.ranked:
            if label != chain[0][0]:
                log.info("ranker_chain.fellback", winner=label)
            if ckey:
                cache.put(
                    ckey,
                    result.ranked,
                    {
                        "label": label,
                        "model_used": result.model_used,
                        "raw_response": result.raw_response,
                        "input_tokens": result.input_tokens,
                        "output_tokens": result.output_tokens,
                    },
                )
            return result, label
        log.warning("ranker_chain.provider_unusable", provider=label, error=result.error)
    return last, (chain[-1][0] if chain else "")
