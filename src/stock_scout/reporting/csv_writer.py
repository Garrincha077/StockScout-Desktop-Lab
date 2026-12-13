from __future__ import annotations

from pathlib import Path

import pandas as pd

from stock_scout.scoring.models import Candidate
from stock_scout.scoring.trade_plan import derive_trade_plan
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


def _atomic_write_csv(df: pd.DataFrame, p: Path) -> Path:
    """Write to a sibling .tmp file then atomically replace `p`.

    Falls back to a date-suffixed sibling if `p` is locked (e.g. opened in
    Excel) so the run still produces output.
    """
    tmp = p.with_suffix(p.suffix + ".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8")
    try:
        tmp.replace(p)
        return p
    except PermissionError:
        from datetime import datetime as _dt

        suffix = _dt.now().strftime(".%H%M%S")
        alt = p.with_suffix(suffix + p.suffix)
        tmp.replace(alt)
        log.warning(
            "csv_writer.target_locked",
            path=str(p),
            wrote_to=str(alt),
        )
        return alt


def _row(c: Candidate) -> dict:
    trade_plan = derive_trade_plan(c.model_dump())
    return {
        "ticker": c.ticker,
        "as_of": c.as_of,
        "score": c.score,
        "actionability": c.actionability,
        "actionability_reason": c.actionability_reason,
        "excluded_reason": c.excluded_reason or "",
        "m_and_a_confidence": c.m_and_a_confidence,
        "primary_setup": c.primary_setup,
        "close": c.price,
        "trigger_level": c.trigger_level,
        "invalidation_level": c.invalidation_level,
        "trade_status": trade_plan.status,
        "trade_reason_codes": ",".join(trade_plan.reason_codes),
        "trigger_state": trade_plan.trigger_state,
        "trigger_reference_level": trade_plan.trigger_reference_level,
        "entry_reference_level": trade_plan.entry_reference_level,
        "structural_invalidation_level": trade_plan.structural_invalidation_level,
        "entry_risk_pct": trade_plan.entry_risk_pct,
        "extension_atr": trade_plan.extension_atr,
        "tactical_stop_level": trade_plan.tactical_stop_level,
        "tactical_risk_pct": trade_plan.tactical_risk_pct,
        "trade_plan_source": trade_plan.source,
        "trade_plan_version": trade_plan.version,
        "distance_to_52w_high_pct": c.distance_to_52w_high_pct,
        "rs_score_6m": c.rs_score_6m,
        "rs_score_3m": c.rs_score_3m,
        "avg_dollar_volume_50d": c.avg_dollar_volume_50d,
        "volume_ratio_50d": c.volume_ratio_50d,
        "accumulation_score": c.accumulation_score,
        "accumulation_phase": c.accumulation_phase,
        "long_base_score": c.long_base_score,
        "long_base_phase": c.long_base_phase,
        "demand_spike_count": c.demand_spike_count,
        "low_volume_pullback_count": c.low_volume_pullback_count,
        "demand_supply_ratio": c.demand_supply_ratio,
        "dryup_near_pivot": c.dryup_near_pivot,
        "weekly_base_length_bars": c.weekly_base_length_bars,
        "monthly_base_length_bars": c.monthly_base_length_bars,
        "support_hold_after_demand": c.support_hold_after_demand,
        "guppy_compression_state": c.guppy_compression_state,
        "rs_turning_up": c.rs_turning_up,
        "crash_base_score": c.crash_base_score,
        "crash_base_phase": c.crash_base_phase,
        "drawdown_5y_pct": c.drawdown_5y_pct,
        "base_age_weeks": c.base_age_weeks,
        "resistance_attempt_count": c.resistance_attempt_count,
        "trendline_attempt_count": c.trendline_attempt_count,
        "trendline_breakout_5y": c.trendline_breakout_5y,
        "weekly_breakout_rvol": c.weekly_breakout_rvol,
        "daily_rvol_headsup": c.daily_rvol_headsup,
        "special_alert_level": c.special_alert_level,
        "rwb_squeeze_score": c.rwb_squeeze_score,
        "rwb_squeeze_phase": c.rwb_squeeze_phase,
        "weekly_rwb_state": c.weekly_rwb_state,
        "weekly_rwb_band_width_pct": c.weekly_rwb_band_width_pct,
        "weekly_short_group_width_pct": c.weekly_short_group_width_pct,
        "weekly_long_group_width_pct": c.weekly_long_group_width_pct,
        "weekly_rwb_spread_pct": c.weekly_rwb_spread_pct,
        "weekly_30w_slope_pct": c.weekly_30w_slope_pct,
        "price_above_rwb_band": c.price_above_rwb_band,
        "rwb_thrust_rel_volume": c.rwb_thrust_rel_volume,
        "rwb_thrust_close_location": c.rwb_thrust_close_location,
        "prior_rwb_thrust_attempts": c.prior_rwb_thrust_attempts,
        "weekly_trendline_breakout": c.weekly_trendline_breakout,
        "rwb_extension_above_band_pct": c.rwb_extension_above_band_pct,
        "launch_30w_slope_pct": c.launch_30w_slope_pct,
        "launch_30w_slope_state": c.launch_30w_slope_state,
        "ema_stack_launch_score": c.ema_stack_launch_score,
        "ema_stack_phase": c.ema_stack_phase,
        "recent_coil_date": c.recent_coil_date,
        "recent_coil_bars_ago": c.recent_coil_bars_ago,
        "recent_coil_score": c.recent_coil_score,
        "long_ema_compression_score": c.long_ema_compression_score,
        "short_ema_compression_score": c.short_ema_compression_score,
        "ema_stack_relationship_score": c.ema_stack_relationship_score,
        "ema_stack_thrust_score": c.ema_stack_thrust_score,
        "prior_pressure_score": c.prior_pressure_score,
        "weekly_stack_width_pct": c.weekly_stack_width_pct,
        "weekly_short_ema_width_pct": c.weekly_short_ema_width_pct,
        "weekly_long_ema_width_pct": c.weekly_long_ema_width_pct,
        "current_thrust_rel_volume": c.current_thrust_rel_volume,
        "current_thrust_close_location": c.current_thrust_close_location,
        "price_above_stack_top": c.price_above_stack_top,
        "prior_stack_thrust_attempts": c.prior_stack_thrust_attempts,
        "extension_above_stack_pct": c.extension_above_stack_pct,
        "atr20": c.atr20,
        "sector": c.sector,
        "industry": c.industry,
        "data_status": c.data_status,
        "fallback_triggered": c.fallback_triggered,
        "provider_used": c.provider_used,
        "triggered_setups": ",".join(
            name for name, s in c.setups.items() if s.triggered
        ),
        "flags": "; ".join(f.code for f in c.flags),
    }


def write_candidates_csv(path: str | Path, candidates: list[Candidate]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame([_row(c) for c in candidates])
    return _atomic_write_csv(df, p)


def write_excluded_csv(path: str | Path, excluded: list[Candidate]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame([_row(c) for c in excluded])
    return _atomic_write_csv(df, p)
