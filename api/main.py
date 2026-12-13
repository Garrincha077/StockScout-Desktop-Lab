"""FastAPI backend for the Stock Scout web frontend.

Serves data from `reports/<date>/` and `data/cache/yfinance/daily/`, plus
JSON-backed drawings, alerts, watchlists, automation, and scan launch state."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

log = logging.getLogger("stock_scout.api")
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if SRC_DIR.exists() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

REPORTS_DIR = PROJECT_ROOT / "reports"
CACHE_DIR = PROJECT_ROOT / "data" / "cache"
GROUP_HISTORY_PATH = PROJECT_ROOT / "data" / "group_history.parquet"
IPO_CACHE_PATH = PROJECT_ROOT / "data" / "ipo_cache.parquet"

app = FastAPI(title="Stock Scout API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3002",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)

CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"
ENV_PATH = PROJECT_ROOT / ".env"

from stock_scout.research.sidecar import merge_preferred_profiles
from stock_scout.reporting.review import (
    build_review_records,
    explain_review_record,
    filter_review_records,
)
from stock_scout.reporting.runs import (
    list_report_runs,
    normalize_run_metadata,
    report_dir_for_run_id,
    require_run_id,
    resolve_run_id,
)
from stock_scout.scoring.focus_blend import stage_note
from stock_scout.scoring.models import MAClusterResearchProfile, TradePlan
from stock_scout.scoring.trade_plan import derive_trade_readiness

# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class RunSummary(BaseModel):
    date: str
    run_id: str
    base_date: str
    version: int = 0
    is_original: bool = True
    display_label: str
    created_at: str
    candidates_count: int
    excluded_count: int
    has_ai: bool


class CandidateRow(BaseModel):
    ticker: str
    primary_setup: str | None = None
    score: float = 0.0
    price: float | None = None
    distance_to_52w_high_pct: float | None = None
    rs_score_6m: float | None = None
    rs_score_3m: float | None = None
    rs_score_weighted: float | None = None
    rs_rating: float | None = None
    rs_line_at_52w_high: bool | None = None
    rs_line_52w_distance_pct: float | None = None
    rs_new_high_before_price: bool | None = None
    mansfield_rs: float | None = None
    avg_dollar_volume_50d: float | None = None
    volume_ratio_50d: float | None = None
    # Momentum & volatility (Qullamaggie/Oliver Kell-style momentum screens)
    adr_pct: float | None = None
    ret_1d_pct: float | None = None
    ret_1m_pct: float | None = None
    ret_3m_pct: float | None = None
    ret_6m_pct: float | None = None
    rvol_today: float | None = None
    actionability: str = "watch"
    actionability_reason: str = ""
    sector: str | None = None
    industry: str | None = None
    data_status: str = "OK"
    m_and_a_confidence: str = "none"
    # Derived once in the backend (scoring/risk.py) so the list views, the
    # markdown report and Telegram cannot drift on what "risky" means.
    #
    # These have to be declared here or they do not exist as far as the app is
    # concerned: `response_model` filters every response down to the fields on
    # this model, silently. The scorer wrote `risk_level` from 2026-07-29 and
    # the frontend filter shipped on 2026-07-30, and in between the API dropped
    # the field from every row - so the control read "no risk data" on a run
    # that had 40 flagged names in it. Nothing errored anywhere.
    #
    # Optional, because runs promoted before 2026-07-29 genuinely have no such
    # field. Absent must read as "this run does not carry risk data", never as
    # "nothing here is risky".
    risk_level: str | None = None
    risk_reasons: list[dict[str, str]] | None = None
    trade_plan: TradePlan | None = None
    # Flat, read-only projections of `trade_plan`. They exist so every list,
    # visual filter, and query speaks the exact same readiness vocabulary
    # without duplicating nested-plan logic.
    trade_status: str = "insufficient_data"
    trigger_state: str = "unavailable"
    entry_risk_pct: float | None = None
    extension_atr: float | None = None
    distance_to_trigger_pct: float | None = None
    distance_to_trigger_atr: float | None = None
    # Legacy presentation values retained for older clients. Position sizing
    # must use `trade_plan.tactical_stop_level`, never these fields.
    trigger_level: float | None = None
    invalidation_level: float | None = None
    # Faza G conviction / risk context + early-signal flags
    insider_buying: bool | None = None
    float_shares: float | None = None
    short_pct_float: float | None = None
    next_earnings_date: str | None = None
    pocket_pivot: bool | None = None
    up_down_vol_ratio_50d: float | None = None
    accumulation_score: float | None = None
    accumulation_phase: str | None = None
    institutional_footprint_score: float | None = None
    base_quality_score: float | None = None
    sma_compression_pct: float | None = None
    support_volume_events: int | None = None
    dryup_after_accumulation: bool | None = None
    base_length_bars: int | None = None
    base_depth_pct: float | None = None
    long_base_score: float | None = None
    long_base_phase: str | None = None
    demand_spike_count: int | None = None
    low_volume_pullback_count: int | None = None
    demand_supply_ratio: float | None = None
    dryup_near_pivot: bool | None = None
    weekly_base_length_bars: int | None = None
    monthly_base_length_bars: int | None = None
    support_hold_after_demand: bool | None = None
    guppy_compression_state: str | None = None
    rs_turning_up: bool | None = None
    crash_base_score: float | None = None
    crash_base_phase: str | None = None
    drawdown_5y_pct: float | None = None
    base_age_weeks: int | None = None
    resistance_attempt_count: int | None = None
    trendline_attempt_count: int | None = None
    trendline_breakout_5y: bool | None = None
    weekly_breakout_rvol: float | None = None
    daily_rvol_headsup: bool | None = None
    special_alert_level: str | None = None
    weinstein_stage: int | None = None
    weinstein_substage: str | None = None
    # Declared here as well as mapped below - `response_model` silently drops
    # anything undeclared, which is how the risk filter shipped inert on
    # 2026-07-30 with both ends correct and only the seam wrong.
    stage_note: str | None = None
    weinstein_stage_quality_score: float | None = None
    weinstein_stage_trade_bias: str | None = None
    weinstein_stage_range_state: str | None = None
    weinstein_stage_origin: str | None = None
    weinstein_ext_pct: float | None = None
    weinstein_range_104w_pos: float | None = None
    weinstein_range_156w_pos: float | None = None
    weinstein_range_260w_pos: float | None = None
    weinstein_range_520w_pos: float | None = None
    weinstein_support_zone_low: float | None = None
    weinstein_resistance_zone_high: float | None = None
    long_term_context: str | None = None
    secular_recovery_score: float | None = None
    near_secular_resistance: bool | None = None
    long_term_drawdown_pct: float | None = None
    long_term_recovery_from_low_pct: float | None = None
    long_term_vs_prior_high_pct: float | None = None
    rwb_squeeze_score: float | None = None
    rwb_squeeze_phase: str | None = None
    weekly_rwb_state: str | None = None
    weekly_rwb_band_width_pct: float | None = None
    weekly_short_group_width_pct: float | None = None
    weekly_long_group_width_pct: float | None = None
    weekly_rwb_spread_pct: float | None = None
    weekly_30w_slope_pct: float | None = None
    price_above_rwb_band: bool | None = None
    rwb_thrust_rel_volume: float | None = None
    rwb_thrust_close_location: float | None = None
    prior_rwb_thrust_attempts: int | None = None
    weekly_trendline_breakout: bool | None = None
    rwb_extension_above_band_pct: float | None = None
    launch_30w_slope_pct: float | None = None
    launch_30w_slope_state: str | None = None
    ema_stack_launch_score: float | None = None
    ema_stack_phase: str | None = None
    recent_coil_date: str | None = None
    recent_coil_bars_ago: int | None = None
    recent_coil_score: float | None = None
    long_ema_compression_score: float | None = None
    short_ema_compression_score: float | None = None
    ema_stack_relationship_score: float | None = None
    ema_stack_thrust_score: float | None = None
    prior_pressure_score: float | None = None
    weekly_stack_width_pct: float | None = None
    weekly_short_ema_width_pct: float | None = None
    weekly_long_ema_width_pct: float | None = None
    current_thrust_rel_volume: float | None = None
    current_thrust_close_location: float | None = None
    price_above_stack_top: bool | None = None
    prior_stack_thrust_attempts: int | None = None
    extension_above_stack_pct: float | None = None
    ma_cluster_score: float | None = None
    ma_cluster_phase: str | None = None
    ma_cluster_width_pct: float | None = None
    ma_cluster_top: float | None = None
    ma_cluster_bottom: float | None = None
    ma_cluster_mas_crossed: int | None = None
    ma_cluster_breakout_rel_volume_20d: float | None = None
    ma_cluster_breakout_close_location: float | None = None
    ma_cluster_breakout_age_bars: int | None = None
    ma_cluster_distance_from_top_pct: float | None = None
    ma_cluster_structural_stop_distance_pct: float | None = None
    ma_cluster_sma200_slope_pct: float | None = None
    ma_cluster_weekly_30w_slope_pct: float | None = None
    ma_cluster_held_above: bool | None = None
    ma_cluster_research: MAClusterResearchProfile | None = None
    focus_score: float | None = None
    alert_suggestions: list[str] = Field(default_factory=list)


class AIVerdict(BaseModel):
    ticker: str
    setup_type: str | None = None
    overall_rank: int | None = None
    score: float | None = None
    verdict: str | None = None
    bullish_factors: list[str] = []
    warning_factors: list[str] = []
    ideal_entry_style: str | None = None
    confidence_level: str | None = None
    short_comment: str | None = None
    trigger_level: float | None = None
    invalidation_level: float | None = None
    pivot_clarity: str | None = None
    risk_reward: dict | None = None
    false_positive_check: dict | None = None
    institutional_read: str | None = None
    confirmation_signal: str | None = None
    thesis_breaker: str | None = None


class CandidateDetail(BaseModel):
    row: CandidateRow
    reasons: list[dict] = []
    flags: list[dict] = []
    setups: dict = {}
    ai: AIVerdict | None = None


class OhlcvBar(BaseModel):
    time: str  # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: float


class DiffEntry(BaseModel):
    ticker: str
    status: str  # new | dropped | promoted | demoted | unchanged
    today_actionability: str | None = None
    yesterday_actionability: str | None = None


class StageRow(BaseModel):
    ticker: str
    stage: int
    stage_name: str | None = None
    substage: str | None = None
    transition: bool = False
    price: float | None = None
    sma_30w: float | None = None
    ext_pct: float | None = None
    ma_direction: str | None = None
    slope_pct: float | None = None
    price_slope_pct: float | None = None
    range_pos: float | None = None
    range_52w_pos: float | None = None
    range_104w_pos: float | None = None
    range_156w_pos: float | None = None
    range_260w_pos: float | None = None
    range_520w_pos: float | None = None
    stage_quality_score: float | None = None
    stage_trade_bias: str | None = None
    stage_range_state: str | None = None
    support_zone_low: float | None = None
    support_zone_high: float | None = None
    resistance_zone_low: float | None = None
    resistance_zone_high: float | None = None
    support_touches: int | None = None
    resistance_touches: int | None = None
    range_age_weeks: int | None = None
    range_depth_pct: float | None = None
    range_position: float | None = None
    ma_whipsaw_count: int | None = None
    stage_origin: str | None = None
    stage_context_years: float | None = None
    long_term_context: str | None = None
    secular_recovery_score: float | None = None
    near_secular_resistance: bool | None = None
    long_term_prior_high: float | None = None
    long_term_low_after_high: float | None = None
    long_term_drawdown_pct: float | None = None
    long_term_recovery_from_low_pct: float | None = None
    long_term_vs_prior_high_pct: float | None = None
    breakout_volume_ratio: float | None = None
    breakdown_volume_ratio: float | None = None
    short_quality_score: float | None = None
    structure_notes: list[str] = Field(default_factory=list)
    mansfield_rs: float | None = None
    mansfield_sign: int | None = None
    mansfield_rising: bool | None = None
    weeks_since_breakout: int | None = None
    volume_ratio: float | None = None
    volume_confirms: bool | None = None
    broke_resistance: bool | None = None
    base_ceiling: float | None = None
    confidence: float | None = None
    rs_rating: float | None = None
    dist_52w_high: float | None = None
    dollar_vol: float | None = None
    sector: str | None = None
    crash_base_score: float | None = None
    crash_base_phase: str | None = None
    drawdown_5y_pct: float | None = None
    base_age_weeks: int | None = None
    resistance_attempt_count: int | None = None
    trendline_attempt_count: int | None = None
    trendline_breakout_5y: bool | None = None
    weekly_breakout_rvol: float | None = None
    daily_rvol_headsup: bool | None = None
    special_alert_level: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _list_run_dates() -> list[str]:
    return [str(row["run_id"]) for row in list_report_runs(REPORTS_DIR)]


def _resolve_run_id(run_id: str) -> str:
    try:
        return resolve_run_id(REPORTS_DIR, run_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=f"No candidates for {e}") from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def _run_dir(run_id: str) -> Path:
    try:
        path = report_dir_for_run_id(REPORTS_DIR, _resolve_run_id(run_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return path


@lru_cache(maxsize=64)
def _load_candidates(date: str) -> list[dict]:
    fp = _run_dir(date) / "candidates.json"
    if not fp.exists():
        raise HTTPException(status_code=404, detail=f"No candidates for {date}")
    rows = json.loads(fp.read_text(encoding="utf-8"))
    return merge_preferred_profiles(rows, fp.parent)


@lru_cache(maxsize=64)
def _load_excluded(date: str) -> list[dict]:
    fp = _run_dir(date) / "excluded.json"
    if not fp.exists():
        return []
    try:
        return json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return []


@lru_cache(maxsize=64)
def _load_stages(date: str) -> list[dict]:
    fp = _run_dir(date) / "stages.json"
    if not fp.exists():
        return []
    try:
        return json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return []


@lru_cache(maxsize=64)
def _load_ai(date: str) -> dict[str, dict]:
    fp = _run_dir(date) / "ranked.json"
    if not fp.exists():
        return {}
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {r["ticker"]: r for r in data if "ticker" in r}


def _load_review_payload(date: str) -> dict:
    """Load the compact review artifact, or build it for an older run."""
    fp = _run_dir(date) / "review_candidates.json"
    if fp.exists():
        try:
            payload = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
                return payload
            if isinstance(payload, list):
                return {"schema_version": 1, "run": {}, "count": len(payload), "candidates": payload}
        except Exception as e:  # noqa: BLE001
            log.warning("api.review_payload_unreadable date=%s error=%r", date, e)
    records = build_review_records(_load_candidates(date), _load_excluded(date))
    metadata_path = _run_dir(date) / "run_metadata.json"
    metadata = {}
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            metadata = {}
    return {
        "schema_version": 1,
        "run": metadata,
        "count": len(records),
        "candidates": records,
        "generated_on_demand": True,
    }


def _find_full_candidate(date: str, ticker: str) -> dict | None:
    ticker_up = ticker.upper()
    for row in [*_load_candidates(date), *_load_excluded(date)]:
        if str(row.get("ticker") or "").upper() == ticker_up:
            return row
    return None


def _trade_alert_suggestions(c: dict, trade_plan: TradePlan) -> list[str]:
    """Replace legacy headline alerts with the raw trade-plan levels."""
    suggestions = [
        str(code)
        for code in (c.get("alert_suggestions") or [])
        if not str(code).startswith(("price_crosses_", "close_below_"))
    ]
    trigger_level = trade_plan.trigger_reference_level
    if trade_plan.status == "trigger_pending" and trigger_level is not None:
        trigger_code = f"price_crosses_{trigger_level:.2f}"
        if trigger_code not in suggestions:
            suggestions.append(trigger_code)
    structural_level = trade_plan.structural_invalidation_level
    try:
        price = float(c.get("price"))
    except (TypeError, ValueError):
        price = math.nan
    if (
        structural_level is not None
        and math.isfinite(price)
        and price > 0
        and structural_level < price
    ):
        structural_code = f"close_below_{structural_level:.2f}"
        if structural_code not in suggestions:
            suggestions.append(structural_code)
    return suggestions


def _row_from_candidate(c: dict) -> CandidateRow:
    launch_30w_slope_pct, launch_30w_slope_state = _launch_slope_from_candidate(c)
    trade_plan, readiness = derive_trade_readiness(c)
    return CandidateRow(
        ticker=c.get("ticker", ""),
        primary_setup=c.get("primary_setup"),
        score=c.get("score", 0.0),
        price=c.get("price"),
        distance_to_52w_high_pct=c.get("distance_to_52w_high_pct"),
        rs_score_6m=c.get("rs_score_6m"),
        rs_score_3m=c.get("rs_score_3m"),
        rs_score_weighted=c.get("rs_score_weighted"),
        rs_rating=c.get("rs_rating"),
        rs_line_at_52w_high=c.get("rs_line_at_52w_high"),
        rs_line_52w_distance_pct=c.get("rs_line_52w_distance_pct"),
        rs_new_high_before_price=c.get("rs_new_high_before_price"),
        mansfield_rs=c.get("mansfield_rs"),
        avg_dollar_volume_50d=c.get("avg_dollar_volume_50d"),
        volume_ratio_50d=c.get("volume_ratio_50d"),
        adr_pct=c.get("adr_pct"),
        ret_1d_pct=c.get("ret_1d_pct"),
        ret_1m_pct=c.get("ret_1m_pct"),
        ret_3m_pct=c.get("ret_3m_pct"),
        ret_6m_pct=c.get("ret_6m_pct"),
        rvol_today=c.get("rvol_today"),
        actionability=c.get("actionability", "watch"),
        actionability_reason=c.get("actionability_reason", ""),
        sector=c.get("sector"),
        industry=c.get("industry"),
        data_status=c.get("data_status", "OK"),
        m_and_a_confidence=c.get("m_and_a_confidence", "none"),
        # No default: a run that predates the field must arrive as None so the
        # UI can say "this run carries no risk data" rather than "clean".
        risk_level=c.get("risk_level"),
        risk_reasons=c.get("risk_reasons"),
        trade_plan=trade_plan,
        trade_status=readiness["trade_status"],
        trigger_state=readiness["trigger_state"],
        entry_risk_pct=readiness["entry_risk_pct"],
        extension_atr=readiness["extension_atr"],
        distance_to_trigger_pct=readiness["distance_to_trigger_pct"],
        distance_to_trigger_atr=readiness["distance_to_trigger_atr"],
        trigger_level=c.get("trigger_level"),
        invalidation_level=c.get("invalidation_level"),
        insider_buying=c.get("insider_buying"),
        float_shares=c.get("float_shares"),
        short_pct_float=c.get("short_pct_float"),
        next_earnings_date=c.get("next_earnings_date"),
        pocket_pivot=c.get("pocket_pivot"),
        up_down_vol_ratio_50d=c.get("up_down_vol_ratio_50d"),
        accumulation_score=c.get("accumulation_score"),
        accumulation_phase=c.get("accumulation_phase"),
        institutional_footprint_score=c.get("institutional_footprint_score"),
        base_quality_score=c.get("base_quality_score"),
        sma_compression_pct=c.get("sma_compression_pct"),
        support_volume_events=c.get("support_volume_events"),
        dryup_after_accumulation=c.get("dryup_after_accumulation"),
        base_length_bars=c.get("base_length_bars"),
        base_depth_pct=c.get("base_depth_pct"),
        long_base_score=c.get("long_base_score"),
        long_base_phase=c.get("long_base_phase"),
        demand_spike_count=c.get("demand_spike_count"),
        low_volume_pullback_count=c.get("low_volume_pullback_count"),
        demand_supply_ratio=c.get("demand_supply_ratio"),
        dryup_near_pivot=c.get("dryup_near_pivot"),
        weekly_base_length_bars=c.get("weekly_base_length_bars"),
        monthly_base_length_bars=c.get("monthly_base_length_bars"),
        support_hold_after_demand=c.get("support_hold_after_demand"),
        guppy_compression_state=c.get("guppy_compression_state"),
        rs_turning_up=c.get("rs_turning_up"),
        crash_base_score=c.get("crash_base_score"),
        crash_base_phase=c.get("crash_base_phase"),
        drawdown_5y_pct=c.get("drawdown_5y_pct"),
        base_age_weeks=c.get("base_age_weeks"),
        resistance_attempt_count=c.get("resistance_attempt_count"),
        trendline_attempt_count=c.get("trendline_attempt_count"),
        trendline_breakout_5y=c.get("trendline_breakout_5y"),
        weekly_breakout_rvol=c.get("weekly_breakout_rvol"),
        daily_rvol_headsup=c.get("daily_rvol_headsup"),
        special_alert_level=c.get("special_alert_level"),
        weinstein_stage=c.get("weinstein_stage"),
        weinstein_substage=c.get("weinstein_substage"),
        # Unlike `risk_level`, absence here is not information: the note is a
        # pure function of a substage every run already carries, so a run
        # promoted before the field existed gets the same verdict rather than a
        # blank. Same function either way, so there is still one dictionary.
        stage_note=c.get("stage_note") or stage_note(c.get("weinstein_substage")) or None,
        weinstein_stage_quality_score=c.get("weinstein_stage_quality_score"),
        weinstein_stage_trade_bias=c.get("weinstein_stage_trade_bias"),
        weinstein_stage_range_state=c.get("weinstein_stage_range_state"),
        weinstein_stage_origin=c.get("weinstein_stage_origin"),
        weinstein_ext_pct=c.get("weinstein_ext_pct"),
        weinstein_range_104w_pos=c.get("weinstein_range_104w_pos"),
        weinstein_range_156w_pos=c.get("weinstein_range_156w_pos"),
        weinstein_range_260w_pos=c.get("weinstein_range_260w_pos"),
        weinstein_range_520w_pos=c.get("weinstein_range_520w_pos"),
        weinstein_support_zone_low=c.get("weinstein_support_zone_low"),
        weinstein_resistance_zone_high=c.get("weinstein_resistance_zone_high"),
        long_term_context=c.get("long_term_context"),
        secular_recovery_score=c.get("secular_recovery_score"),
        near_secular_resistance=c.get("near_secular_resistance"),
        long_term_drawdown_pct=c.get("long_term_drawdown_pct"),
        long_term_recovery_from_low_pct=c.get("long_term_recovery_from_low_pct"),
        long_term_vs_prior_high_pct=c.get("long_term_vs_prior_high_pct"),
        rwb_squeeze_score=c.get("rwb_squeeze_score"),
        rwb_squeeze_phase=c.get("rwb_squeeze_phase"),
        weekly_rwb_state=c.get("weekly_rwb_state"),
        weekly_rwb_band_width_pct=c.get("weekly_rwb_band_width_pct"),
        weekly_short_group_width_pct=c.get("weekly_short_group_width_pct"),
        weekly_long_group_width_pct=c.get("weekly_long_group_width_pct"),
        weekly_rwb_spread_pct=c.get("weekly_rwb_spread_pct"),
        weekly_30w_slope_pct=c.get("weekly_30w_slope_pct"),
        price_above_rwb_band=c.get("price_above_rwb_band"),
        rwb_thrust_rel_volume=c.get("rwb_thrust_rel_volume"),
        rwb_thrust_close_location=c.get("rwb_thrust_close_location"),
        prior_rwb_thrust_attempts=c.get("prior_rwb_thrust_attempts"),
        weekly_trendline_breakout=c.get("weekly_trendline_breakout"),
        rwb_extension_above_band_pct=c.get("rwb_extension_above_band_pct"),
        launch_30w_slope_pct=launch_30w_slope_pct,
        launch_30w_slope_state=launch_30w_slope_state,
        ema_stack_launch_score=c.get("ema_stack_launch_score"),
        ema_stack_phase=c.get("ema_stack_phase"),
        recent_coil_date=c.get("recent_coil_date"),
        recent_coil_bars_ago=c.get("recent_coil_bars_ago"),
        recent_coil_score=c.get("recent_coil_score"),
        long_ema_compression_score=c.get("long_ema_compression_score"),
        short_ema_compression_score=c.get("short_ema_compression_score"),
        ema_stack_relationship_score=c.get("ema_stack_relationship_score"),
        ema_stack_thrust_score=c.get("ema_stack_thrust_score"),
        prior_pressure_score=c.get("prior_pressure_score"),
        weekly_stack_width_pct=c.get("weekly_stack_width_pct"),
        weekly_short_ema_width_pct=c.get("weekly_short_ema_width_pct"),
        weekly_long_ema_width_pct=c.get("weekly_long_ema_width_pct"),
        current_thrust_rel_volume=c.get("current_thrust_rel_volume"),
        current_thrust_close_location=c.get("current_thrust_close_location"),
        price_above_stack_top=c.get("price_above_stack_top"),
        prior_stack_thrust_attempts=c.get("prior_stack_thrust_attempts"),
        extension_above_stack_pct=c.get("extension_above_stack_pct"),
        ma_cluster_score=c.get("ma_cluster_score"),
        ma_cluster_phase=c.get("ma_cluster_phase"),
        ma_cluster_width_pct=c.get("ma_cluster_width_pct"),
        ma_cluster_top=c.get("ma_cluster_top"),
        ma_cluster_bottom=c.get("ma_cluster_bottom"),
        ma_cluster_mas_crossed=c.get("ma_cluster_mas_crossed"),
        ma_cluster_breakout_rel_volume_20d=c.get("ma_cluster_breakout_rel_volume_20d"),
        ma_cluster_breakout_close_location=c.get("ma_cluster_breakout_close_location"),
        ma_cluster_breakout_age_bars=c.get("ma_cluster_breakout_age_bars"),
        ma_cluster_distance_from_top_pct=c.get("ma_cluster_distance_from_top_pct"),
        ma_cluster_structural_stop_distance_pct=c.get("ma_cluster_structural_stop_distance_pct"),
        ma_cluster_sma200_slope_pct=c.get("ma_cluster_sma200_slope_pct"),
        ma_cluster_weekly_30w_slope_pct=c.get("ma_cluster_weekly_30w_slope_pct"),
        ma_cluster_held_above=c.get("ma_cluster_held_above"),
        ma_cluster_research=c.get("ma_cluster_research"),
        focus_score=c.get("focus_score"),
        alert_suggestions=_trade_alert_suggestions(c, trade_plan),
    )


def _slope_state(value: float | None, threshold_pct: float = 0.75) -> str:
    if value is None:
        return "unknown"
    value = float(value)
    if value >= threshold_pct:
        return "upward"
    if value <= -threshold_pct:
        return "downward"
    return "flat"


def _setup_raw(c: dict, setup_name: str) -> dict:
    setup = (c.get("setups") or {}).get(setup_name) or {}
    raw = setup.get("raw_features") or {}
    return raw if isinstance(raw, dict) else {}


def _launch_slope_from_candidate(c: dict) -> tuple[float | None, str]:
    explicit = c.get("launch_30w_slope_pct")
    if explicit is not None:
        value = float(explicit)
        return value, c.get("launch_30w_slope_state") or _slope_state(value)
    candidates = [
        (
            c.get("ema_stack_launch_score"),
            _setup_raw(c, "ema_stack_launch").get("weekly_30w_slope_pct"),
        ),
        (c.get("rwb_squeeze_score"), c.get("weekly_30w_slope_pct")),
        (
            c.get("long_base_score"),
            _setup_raw(c, "long_base_launch").get("weekly_30w_slope_pct"),
        ),
    ]
    scored = [
        (float(score), slope)
        for score, slope in candidates
        if score is not None and slope is not None
    ]
    if not scored:
        return None, "unknown"
    scored.sort(key=lambda x: x[0], reverse=True)
    slope = float(scored[0][1])
    return slope, _slope_state(slope)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/runs", response_model=list[RunSummary])
def list_runs() -> list[RunSummary]:
    out = []
    for row in list_report_runs(REPORTS_DIR):
        d = str(row["run_id"])
        try:
            cand = _load_candidates(d)
            excl = _load_excluded(d)
            has_ai = (REPORTS_DIR / d / "ranked.json").exists()
            out.append(
                RunSummary(
                    date=d,
                    run_id=d,
                    base_date=str(row["base_date"]),
                    version=int(row["version"]),
                    is_original=bool(row["is_original"]),
                    display_label=str(row["display_label"]),
                    created_at=str(row["created_at"]),
                    candidates_count=len(cand),
                    excluded_count=len(excl),
                    has_ai=has_ai,
                )
            )
        except Exception:
            continue
    return out


@app.get("/api/runs/latest")
def latest_run() -> dict:
    runs = list_report_runs(REPORTS_DIR)
    if not runs:
        raise HTTPException(status_code=404, detail="No runs yet")
    run_id = str(runs[0]["run_id"])
    return {
        "date": run_id,
        "run_id": run_id,
        "base_date": runs[0]["base_date"],
        "display_label": runs[0]["display_label"],
    }


@app.delete("/api/runs/{date}")
def delete_run(date: str) -> dict:
    run_id = _resolve_run_id(date)
    try:
        info = require_run_id(run_id)
        path = report_dir_for_run_id(REPORTS_DIR, run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if info.is_original:
        raise HTTPException(status_code=400, detail="Original reports cannot be deleted from the UI")
    if not path.exists() or not (path / "candidates.json").exists():
        raise HTTPException(status_code=404, detail=f"No report artifacts for {run_id}")
    root = REPORTS_DIR.resolve()
    resolved = path.resolve()
    if resolved.parent != root:
        raise HTTPException(status_code=400, detail="Invalid report path")
    shutil.rmtree(resolved)
    _clear_api_data_caches()
    latest = None
    runs = list_report_runs(REPORTS_DIR)
    if runs:
        latest = str(runs[0]["run_id"])
    return {"ok": True, "deleted": run_id, "latest_run": latest}


@app.get("/api/runs/{date}/candidates", response_model=list[CandidateRow])
def get_candidates(date: str) -> list[CandidateRow]:
    return [_row_from_candidate(c) for c in _load_candidates(date)]


@app.get("/api/runs/{date}/excluded", response_model=list[CandidateRow])
def get_excluded(date: str) -> list[CandidateRow]:
    return [_row_from_candidate(c) for c in _load_excluded(date)]


@app.get("/api/runs/{date}/focus", response_model=list[CandidateRow])
def get_focus(date: str, limit: int = 60) -> list[CandidateRow]:
    """High-conviction focus list: fresh entries plus strong accumulation bases."""
    rows = _load_candidates(date)
    focus = [
        c for c in rows
        if (
            c.get("actionability") in ("actionable_now", "near_actionable")
            or (c.get("focus_score") or c.get("score") or 0) >= 70
            or (c.get("accumulation_score") or 0) >= 70
            or (c.get("long_base_score") or 0) >= 70
            or (c.get("crash_base_score") or 0) >= 65
            or (c.get("secular_recovery_score") or 0) >= 70
            or str(c.get("special_alert_level") or "").startswith("tier")
            or ((c.get("rwb_squeeze_score") or 0) >= 70 and c.get("rwb_squeeze_phase") != "watch_squeeze")
            or ((c.get("ema_stack_launch_score") or 0) >= 70 and c.get("ema_stack_phase") != "coil_watch")
            or ((c.get("ma_cluster_score") or 0) >= 70 and c.get("ma_cluster_phase") not in {"pre_breakout", "weak_breakout", "extended"})
        )
    ]
    focus.sort(key=lambda c: (c.get("focus_score") or c.get("score") or 0), reverse=True)
    return [_row_from_candidate(c) for c in focus[: max(1, min(limit, 200))]]



@app.get("/api/runs/{date}/review/status")
def review_status(date: str) -> dict:
    payload = _load_review_payload(date)
    records = payload.get("candidates") or []
    setup_counts: dict[str, int] = {}
    actionability_counts: dict[str, int] = {}
    for row in records:
        setup = str(row.get("setup") or "unknown")
        bucket = str(row.get("actionability") or "watch")
        setup_counts[setup] = setup_counts.get(setup, 0) + 1
        actionability_counts[bucket] = actionability_counts.get(bucket, 0) + 1
    return {
        "schema_version": payload.get("schema_version", 1),
        "run": payload.get("run") or {},
        "count": len(records),
        "setup_counts": setup_counts,
        "actionability_counts": actionability_counts,
        "generated_on_demand": bool(payload.get("generated_on_demand")),
    }


@app.get("/api/runs/{date}/review/by-setup/{setup_name}")
def list_by_setup(
    date: str,
    setup_name: str,
    actionability: str | None = None,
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
) -> dict:
    payload = _load_review_payload(date)
    items = filter_review_records(
        payload.get("candidates") or [],
        setup=setup_name,
        actionability=actionability,
        min_rs=min_rs,
        min_score=min_score,
        max_width=max_width,
        min_rvol=min_rvol,
        min_close_location=min_close_location,
        max_breakout_age=max_breakout_age,
        require_30w_up=require_30w_up,
        max_stop_pct=max_stop_pct,
        include_excluded=include_excluded,
        limit=limit,
    )
    return {
        "run": payload.get("run") or {},
        "setup": setup_name,
        "count": len(items),
        "filters": {
            "actionability": actionability,
            "min_rs": min_rs,
            "min_score": min_score,
            "max_width": max_width,
            "min_rvol": min_rvol,
            "min_close_location": min_close_location,
            "max_breakout_age": max_breakout_age,
            "require_30w_up": require_30w_up,
            "max_stop_pct": max_stop_pct,
            "include_excluded": include_excluded,
            "limit": max(1, min(limit, 200)),
        },
        "items": items,
    }


@app.get("/api/runs/{date}/review/explain/{ticker}")
def explain_candidate_review(date: str, ticker: str, setup: str | None = None) -> dict:
    payload = _load_review_payload(date)
    review = explain_review_record(payload.get("candidates") or [], ticker, setup)
    if review is None:
        detail = f"{ticker.upper()} setup={setup}" if setup else ticker.upper()
        raise HTTPException(status_code=404, detail=f"No review candidate for {detail} in run {date}")
    candidate = _find_full_candidate(date, ticker)
    return {
        "run": payload.get("run") or {},
        "review": review,
        "candidate": candidate,
    }


def _stage_alert_suggestions(stage: dict) -> list[str]:
    if not (
        stage.get("stage") == 1
        and stage.get("substage") == "1C_pre_breakout"
        and stage.get("stage_origin") == "from_decline"
        and stage.get("long_term_context") == "secular_recovery"
    ):
        return []
    out: list[str] = []
    resistance = stage.get("resistance_zone_high")
    if isinstance(resistance, (int, float)) and math.isfinite(float(resistance)):
        out.append(f"stage2_breakout_above_{float(resistance):.2f}")
    support = stage.get("support_zone_low")
    if isinstance(support, (int, float)) and math.isfinite(float(support)):
        out.append(f"range_low_touch_{float(support):.2f}")
    out.extend(["secular_recovery_stage2_confirmation", "secular_recovery_rvol_thrust"])
    return out


def _etf_detail_row(ticker_up: str) -> dict | None:
    """Build a detail row for an ETF from the cohort artifact.

    `rs_rating` here is a percentile among ETFs, never among stocks — the two
    cohorts are ranked separately on purpose, so the label says so rather than
    letting a 90 read as if it meant the same thing on both tabs.
    """
    settings = _api_settings()
    path = settings.project_root / "data" / "etf_stages.json"
    if not path.exists():
        return None
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("rows") or []
    except Exception as e:  # noqa: BLE001 - a missing cohort is not an error here
        log.debug("api.etf_detail.unreadable error=%r", e)
        return None
    row = next((r for r in rows if str(r.get("ticker", "")).upper() == ticker_up), None)
    if row is None:
        return None
    stage = row.get("stage")
    sub = row.get("substage") or ""
    return {
        "ticker": ticker_up,
        "name": row.get("name"),
        "price": row.get("last_close"),
        "rs_rating": row.get("rs_rating"),
        "avg_dollar_volume_50d": row.get("avg_dollar_volume_50d"),
        "sector": "ETF",
        "weinstein_stage": stage,
        "weinstein_substage": row.get("substage"),
        "weinstein_stage_quality": row.get("stage_quality_score"),
        "weinstein_stage_origin": row.get("stage_origin"),
        "weinstein_range_state": row.get("stage_range_state"),
        "weinstein_trade_bias": row.get("stage_trade_bias"),
        "weinstein_mansfield_rs": row.get("mansfield_rs"),
        "weinstein_ma_direction": row.get("ma_direction"),
        "weinstein_range_52w_pos": row.get("range_52w_pos"),
        "weinstein_confidence": row.get("confidence"),
        "stage_context_years": row.get("stage_context_years"),
        "long_term_context": row.get("long_term_context"),
        "ext_pct": row.get("ext_pct"),
        "actionability": "stage_only",
        "actionability_reason": (
            f"ETF · Weinstein Stage {stage}{(' ' + sub) if sub else ''} "
            "— ranked within the ETF cohort, not the stock screener"
        ).strip(),
        "data_status": "OK",
    }


@app.get("/api/runs/{date}/candidate/{ticker}", response_model=CandidateDetail)
def get_candidate_detail(date: str, ticker: str) -> CandidateDetail:
    ticker_up = ticker.upper()
    found = None
    for c in _load_candidates(date):
        if c.get("ticker", "").upper() == ticker_up:
            found = c
            break
    if found is None:
        for c in _load_excluded(date):
            if c.get("ticker", "").upper() == ticker_up:
                found = c
                break
    if found is None:
        # Stage-only fallback: the ticker is in the full-universe stage table
        # (stages.json) but isn't a scored candidate this run. Build a minimal
        # detail from the stage row so clicking ANY Stages-tab row works
        # (chart + stage stats) instead of 404-ing.
        for s in _load_stages(date):
            if s.get("ticker", "").upper() == ticker_up:
                stage = s.get("stage")
                sub = s.get("substage") or ""
                found = {
                    "ticker": ticker_up,
                    "price": s.get("price"),
                    "distance_to_52w_high_pct": s.get("dist_52w_high"),
                    "rs_rating": s.get("rs_rating"),
                    "avg_dollar_volume_50d": s.get("dollar_vol"),
                    "sector": s.get("sector"),
                    "crash_base_score": s.get("crash_base_score"),
                    "crash_base_phase": s.get("crash_base_phase"),
                    "drawdown_5y_pct": s.get("drawdown_5y_pct"),
                    "base_age_weeks": s.get("base_age_weeks"),
                    "resistance_attempt_count": s.get("resistance_attempt_count"),
                    "trendline_attempt_count": s.get("trendline_attempt_count"),
                    "trendline_breakout_5y": s.get("trendline_breakout_5y"),
                    "weekly_breakout_rvol": s.get("weekly_breakout_rvol"),
                    "daily_rvol_headsup": s.get("daily_rvol_headsup"),
                    "special_alert_level": s.get("special_alert_level"),
                    "weinstein_stage": s.get("stage"),
                    "weinstein_substage": s.get("substage"),
                    "weinstein_stage_quality_score": s.get("stage_quality_score"),
                    "weinstein_stage_trade_bias": s.get("stage_trade_bias"),
                    "weinstein_stage_range_state": s.get("stage_range_state"),
                    "weinstein_stage_origin": s.get("stage_origin"),
                    "weinstein_ext_pct": s.get("ext_pct"),
                    "weinstein_range_104w_pos": s.get("range_104w_pos"),
                    "weinstein_range_156w_pos": s.get("range_156w_pos"),
                    "weinstein_range_260w_pos": s.get("range_260w_pos"),
                    "weinstein_range_520w_pos": s.get("range_520w_pos"),
                    "weinstein_support_zone_low": s.get("support_zone_low"),
                    "weinstein_resistance_zone_high": s.get("resistance_zone_high"),
                    "long_term_context": s.get("long_term_context"),
                    "secular_recovery_score": s.get("secular_recovery_score"),
                    "near_secular_resistance": s.get("near_secular_resistance"),
                    "long_term_drawdown_pct": s.get("long_term_drawdown_pct"),
                    "long_term_recovery_from_low_pct": s.get("long_term_recovery_from_low_pct"),
                    "long_term_vs_prior_high_pct": s.get("long_term_vs_prior_high_pct"),
                    "alert_suggestions": _stage_alert_suggestions(s),
                    "actionability": "stage_only",
                    "actionability_reason": (
                        f"Weinstein Stage {stage}{(' ' + sub) if sub else ''} "
                        "— classified, not a candidate this run"
                    ).strip(),
                    "data_status": "OK",
                }
                break
    if found is None:
        # ETF fallback. ETFs are deliberately excluded from the scan universe,
        # so they appear in neither candidates nor stages.json — which meant
        # every row in the ETFs tab linked to a 404. Their cohort artifact
        # carries the same stage fields, so the detail page works from it.
        found = _etf_detail_row(ticker_up)
    if found is None:
        raise HTTPException(status_code=404, detail=f"{ticker_up} not in run {date}")

    ai = None
    ai_map = _load_ai(date)
    if ticker_up in ai_map:
        ai_data = ai_map[ticker_up]
        ai = AIVerdict(**{k: v for k, v in ai_data.items() if k in AIVerdict.model_fields})

    return CandidateDetail(
        row=_row_from_candidate(found),
        reasons=found.get("reasons", []),
        flags=found.get("flags", []),
        setups=found.get("setups", {}),
        ai=ai,
    )


def _resolve_ohlcv_path(ticker: str, provider: str | None) -> Path | None:
    """Find a cached daily parquet for `ticker` across providers.

    The run's primary provider varies (alpaca / yfinance / …), so a fixed
    default would miss charts cached under a different provider. Try the
    requested provider first, then any other provider subdir under CACHE_DIR.
    """
    tu = _normalize_ticker(ticker)
    tried: list[str] = []
    if provider:
        tried.append(provider)
    # Prefer the configured primary, then the rest, after the explicit request.
    # yfinance first: it carries the CORRECT consolidated volume + official
    # close (Alpaca IEX volume is ~3% of real, so its volume bars are wrong).
    for name in ("yfinance", "alpaca", "tiingo", "twelvedata", "fmp", "stooq", "ibkr", "csv"):
        if name not in tried:
            tried.append(name)
    for name in tried:
        fp = CACHE_DIR / name / "daily" / f"{tu}.parquet"
        if fp.exists():
            return fp
    # Last resort: glob any provider dir.
    for fp in CACHE_DIR.glob(f"*/daily/{tu}.parquet"):
        return fp
    return None


@lru_cache(maxsize=1)
def _api_settings():
    """Load Settings once for on-demand history backfill (best-effort)."""
    from stock_scout.config.loader import load_config

    return load_config(CONFIG_PATH if CONFIG_PATH.exists() else None)


@lru_cache(maxsize=1)
def _api_cache():
    from stock_scout.data.cache import ParquetCache

    return ParquetCache(CACHE_DIR)


def _api_market_store():
    from stock_scout.data.market_store import MarketDataStore

    # The API only reads market data.  Opening a writable connection runs
    # schema DDL and contends with the nightly scanner's writer lock.
    return MarketDataStore.from_settings(
        _api_settings(), read_only=True, lock_timeout_seconds=5.0
    )


@lru_cache(maxsize=1)
def _api_yf_provider():
    """yfinance provider — preferred for charts: correct consolidated volume
    and the longest available history."""
    from stock_scout.data.factory import build_provider

    return build_provider("yfinance", _api_settings())


# How far back the chart's requested trading-day count maps to in calendar
# days, with headroom for weekends/holidays so we comfortably clear the target.
def _calendar_floor_for_days(days: int) -> "date":
    return date.today() - timedelta(days=int(days * 1.5) + 45)


def _ensure_min_history(ticker: str, days: int) -> None:
    """Best-effort guarantee that the yfinance daily cache covers ~`days`
    trading bars so the chart can render the requested range (esp. ≥5Y).

    One fetch per call, and the attempt is *stamped* (cache metadata
    `requested_start`) so post-IPO names (whose provider simply lacks more
    history) aren't refetched on every ticker open. Mirrors the orchestrator's
    backfill guard so behaviour is identical on both paths.
    """
    if days <= 260:
        return  # ~1Y is always satisfied by the daily scan
    tu = _normalize_ticker(ticker)
    desired_start = _calendar_floor_for_days(days)
    try:
        from stock_scout.pipeline.orchestrator import _needs_backfill_refetch

        cache = _api_cache()
        meta = cache.read_metadata("yfinance", tu, "daily")
        cached_start: date | None = None
        if meta is not None and meta.start_date:
            try:
                cached_start = date.fromisoformat(meta.start_date)
            except ValueError:
                cached_start = None
        requested_start = (meta.requested_start if meta is not None else "") or ""

        if not _needs_backfill_refetch(cached_start or date.today(), desired_start, requested_start):
            return

        provider = _api_yf_provider()
        df = provider.get_daily_ohlcv(tu, desired_start, date.today(), adjusted=True)
        if df is None or df.empty:
            # Stamp the attempt so we don't refetch this name on every open.
            existing = cache.read("yfinance", tu, "daily")
            cache.write(existing, "yfinance", tu, "daily", requested_start=str(desired_start))
            log.info("api.ohlcv.backfill_empty ticker=%s desired_start=%s", tu, desired_start)
            return
        cache.merge_append(df, "yfinance", tu, "daily")
        merged = cache.read("yfinance", tu, "daily")
        cache.write(merged, "yfinance", tu, "daily", requested_start=str(desired_start))
        log.info(
            "api.ohlcv.backfill_ok ticker=%s desired_start=%s rows=%d", tu, desired_start, len(merged)
        )
    except Exception as e:  # never break a chart request on a backfill miss
        log.warning("api.ohlcv.backfill_failed ticker=%s error=%r", tu, e)


def clean_ohlcv_for_serving(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize + sanity-clean a cached OHLCV frame before it is served to the
    chart, so the UI never receives 1970 placeholders or broken candles.

    - lowercases columns; promotes the index to a "date" column if needed
    - coerces "date" to datetime, drops NaT and epoch-corruption rows (detected
      by their signature, not by a year cutoff, so real deep history survives)
    - coerces OHLC to numeric, drops rows with non-finite or non-positive prices
    - clamps high ≥ max(open, close) and low ≤ min(open, close)

    Returned frame is sorted ascending by date. Pure (no I/O) so it is unit-
    testable independently of the endpoint.
    """
    if df.empty:
        return df
    df = df.copy()
    df.columns = [str(c).lower() for c in df.columns]
    if "date" not in df.columns:
        df = df.reset_index().rename(columns={df.index.name or "index": "date"})
        df.columns = [str(c).lower() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    df = df[df["date"] >= pd.Timestamp("1900-01-01")]
    # Epoch corruption leaves bars on 1970-01-01 (New Year's Day, never an EOD
    # bar) or nanosecond components. A year cutoff would also throw away the
    # genuine deep history the store now carries.
    dt = df["date"].dt
    df = df[(dt.nanosecond == 0) & (dt.normalize() != pd.Timestamp("1970-01-01"))]
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df.get(col), errors="coerce")
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[(df[["open", "high", "low", "close"]] > 0).all(axis=1)]
    hi = df[["open", "close", "high"]].max(axis=1)
    lo = df[["open", "close", "low"]].min(axis=1)
    df = df.assign(high=hi, low=lo)
    return df.sort_values("date")


# The chart can now ask for 20+ years. Cap what any single response may carry so
# a "Max" range on a 16k-bar ticker cannot blow up the payload.
_MAX_CHART_BARS = 3000


@app.get("/api/runs/{date}/ohlcv/{ticker}", response_model=list[OhlcvBar])
def get_ohlcv(
    date: str,
    ticker: str,
    days: int = 300,
    provider: str | None = None,
    interval: str = "d",
) -> list[OhlcvBar]:
    """Daily bars, or weekly/monthly aggregates via `interval` (d|w|m).

    `days` counts trading days of history to cover; with a non-daily interval
    the returned bar count is that window divided by the bucket size, so the
    limit is applied to aggregated bars rather than the raw rows behind them.
    """
    interval_key = (interval or "d").strip().lower()
    if interval_key not in ("d", "w", "m"):
        raise HTTPException(status_code=400, detail=f"Unsupported interval: {interval}")
    # days <= 0 means "everything available".
    unbounded = days is not None and days <= 0
    per_bucket = {"d": 1, "w": 5, "m": 21}[interval_key]
    bar_limit = None if unbounded else max(1, int(days) // per_bucket)
    if bar_limit is None or bar_limit > _MAX_CHART_BARS:
        bar_limit = _MAX_CHART_BARS

    settings = _api_settings()
    if settings.marketdata.enabled:
        store = None
        try:
            store = _api_market_store()
            df_store = store.read_ohlcv_resampled(ticker, interval_key, limit=bar_limit)
        except Exception as e:  # noqa: BLE001
            log.warning("api.ohlcv.market_store_failed ticker=%s error=%r", ticker, e)
            df_store = pd.DataFrame()
        finally:
            close = getattr(store, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as e:  # noqa: BLE001
                    log.debug("api.ohlcv.market_store_close_failed ticker=%s error=%r", ticker, e)
        if not df_store.empty:
            # tail on bar_limit, not days: with a weekly/monthly interval those
            # are different units, and days=0 ("Max") would truncate to nothing.
            df = clean_ohlcv_for_serving(df_store).tail(bar_limit)
            return [
                OhlcvBar(
                    time=row["date"].date().isoformat(),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=int(row["volume"]) if pd.notna(row.get("volume")) else 0,
                )
                for _, row in df.iterrows()
            ]
    if settings.marketdata.chart_provider_backfill:
        _ensure_min_history(ticker, max(days, 0) or _MAX_CHART_BARS)
    fp = _resolve_ohlcv_path(ticker, provider)
    if fp is None:
        detail = (
            f"No local OHLCV for {ticker}. Run `stock_scout.cli marketdata update --after-close` "
            "or import legacy cache."
        )
        raise HTTPException(status_code=404, detail=detail)
    df = pd.read_parquet(fp)
    if df.empty:
        return []
    # Legacy parquet fallback serves daily only; aggregation lives in the store.
    df = clean_ohlcv_for_serving(df).tail(bar_limit if interval_key == "d" else _MAX_CHART_BARS)
    return [
        OhlcvBar(
            time=row["date"].date().isoformat(),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row.get("volume", 0)),
        )
        for _, row in df.iterrows()
    ]


@app.get("/api/runs/{date}/diff", response_model=list[DiffEntry])
def get_diff(date: str, vs: str | None = None) -> list[DiffEntry]:
    """Diff vs `vs` (prior date). If `vs` is omitted, picks the most recent
    earlier run date that has candidates."""
    today_rows = _load_candidates(date)
    today_map = {c.get("ticker", "").upper(): c.get("actionability", "watch") for c in today_rows}

    if vs is None:
        dates = _list_run_dates()
        current = _resolve_run_id(date)
        try:
            idx = dates.index(current)
        except ValueError:
            idx = -1
        if idx < 0 or idx + 1 >= len(dates):
            return [DiffEntry(ticker=t, status="new", today_actionability=a) for t, a in today_map.items()]
        vs = dates[idx + 1]

    try:
        prev_rows = _load_candidates(vs)
    except HTTPException:
        prev_rows = []
    prev_map = {c.get("ticker", "").upper(): c.get("actionability", "watch") for c in prev_rows}

    bucket_rank = {"actionable_now": 3, "near_actionable": 2, "watch": 1}
    out: list[DiffEntry] = []
    for t, today_a in today_map.items():
        if t not in prev_map:
            out.append(DiffEntry(ticker=t, status="new", today_actionability=today_a))
            continue
        prev_a = prev_map[t]
        tr, pr = bucket_rank.get(today_a, 0), bucket_rank.get(prev_a, 0)
        if tr > pr:
            status = "promoted"
        elif tr < pr:
            status = "demoted"
        else:
            status = "unchanged"
        out.append(
            DiffEntry(
                ticker=t,
                status=status,
                today_actionability=today_a,
                yesterday_actionability=prev_a,
            )
        )
    for t, prev_a in prev_map.items():
        if t not in today_map:
            out.append(DiffEntry(ticker=t, status="dropped", yesterday_actionability=prev_a))
    return out


@app.get("/api/runs/{date}/stages", response_model=list[StageRow])
def get_stages(date: str) -> list[StageRow]:
    """Full-universe Weinstein stage classification (Stage 1/2/3/4) for the run."""
    return [StageRow(**s) for s in _load_stages(date)]


@lru_cache(maxsize=64)
def _load_groups(date: str) -> dict:
    fp = _run_dir(date) / "groups.json"
    if not fp.exists():
        return {"sectors": [], "industries": []}
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return {"sectors": [], "industries": []}
    return {
        "sectors": data.get("sectors", []),
        "industries": data.get("industries", []),
    }


def _enrich_groups_with_deltas(date: str, groups: dict) -> dict:
    """Merge cross-scan derived metrics (z-score, Δrank, Δmedian, sparkline) onto
    each group row, so the Groups table can show rotation without a second call.
    Best-effort: if history is unavailable the leaderboard is returned unchanged."""
    try:
        from stock_scout.reporting.group_history import compute_group_deltas, load_group_history

        hist = load_group_history(GROUP_HISTORY_PATH)
        if hist.empty:
            return groups
        for level_plural, level_key in (("sectors", "sector"), ("industries", "industry")):
            deltas = compute_group_deltas(hist, level_key, date)
            for row in groups.get(level_plural, []):
                d = deltas.get(row.get("group"))
                if d:
                    row.update(d)
    except Exception as e:  # noqa: BLE001 — enrichment must never break the base view
        log.warning("groups.delta_enrich_failed", error=repr(e))
    return groups


@app.get("/api/runs/{date}/groups")
def get_groups(date: str) -> dict:
    """GICS sector/industry relative-strength leaderboard for the run, enriched
    with cross-scan rotation metrics when history is available."""
    base_date = str(normalize_run_metadata(_run_dir(date)).get("base_date", date))
    return _enrich_groups_with_deltas(base_date, _load_groups(date))


@lru_cache(maxsize=64)
def _load_returns(date: str) -> dict:
    fp = _run_dir(date) / "returns.json"
    if not fp.exists():
        return {"as_of": date, "windows": {}}
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return {"as_of": date, "windows": {}}
    return {
        "as_of": data.get("as_of", date),
        "windows": data.get("windows", {}),
    }


@app.get("/api/runs/{date}/returns")
def get_returns(date: str) -> dict:
    """Cross-asset Returns Leaderboard for the run (all windows: 1W/1M/3M/YTD/1Y)."""
    return _load_returns(date)


# Stooq's US Treasury constant-maturity yields, shortest to longest.
_CURVE_TENORS: list[tuple[str, str]] = [
    ("1M", "1MUSY.B"), ("2M", "2MUSY.B"), ("3M", "3MUSY.B"), ("6M", "6MUSY.B"),
    ("1Y", "1YUSY.B"), ("2Y", "2YUSY.B"), ("3Y", "3YUSY.B"), ("5Y", "5YUSY.B"),
    ("7Y", "7YUSY.B"), ("10Y", "10YUSY.B"), ("20Y", "20YUSY.B"), ("30Y", "30YUSY.B"),
]


@app.get("/api/macro/yield-curve")
def get_yield_curve(days: int = 1260) -> dict:
    """US Treasury curve, plus the 2s10s spread over time.

    New capability from the Stooq archive: the app had no yield data at all
    before. An inverted 2s10s is the classic recession lead, and the 10-year
    series reaches back to 1871, so the spread covers every cycle since 1990
    (when the 2-year begins).
    """
    settings = _api_settings()
    store = None
    try:
        store = _api_market_store()
        latest: list[dict] = []
        for label, symbol in _CURVE_TENORS:
            df = store.read_reference(symbol, limit=1)
            if df.empty:
                continue
            latest.append(
                {
                    "tenor": label,
                    "symbol": symbol,
                    "yield_pct": float(df["close"].iloc[-1]),
                    "as_of": df.index[-1].date().isoformat(),
                }
            )
        two = store.read_reference("2YUSY.B")
        ten = store.read_reference("10YUSY.B")
    except Exception as e:  # noqa: BLE001
        log.warning("api.yield_curve_failed error=%r", e)
        raise HTTPException(status_code=500, detail=f"Yield curve unavailable: {e}") from e
    finally:
        close = getattr(store, "close", None)
        if callable(close):
            try:
                close()
            except Exception as e:  # noqa: BLE001
                log.debug("api.yield_curve.close_failed error=%r", e)

    spread: list[dict] = []
    inverted = None
    if not two.empty and not ten.empty:
        joined = pd.concat(
            [two["close"].rename("two"), ten["close"].rename("ten")], axis=1, join="inner"
        ).dropna()
        if days and days > 0:
            joined = joined.tail(int(days))
        diff = (joined["ten"] - joined["two"]).round(4)
        spread = [
            {"time": idx.date().isoformat(), "value": float(v)} for idx, v in diff.items()
        ]
        if spread:
            inverted = bool(spread[-1]["value"] < 0)
    return {
        "curve": latest,
        "spread_2s10s": spread,
        "inverted": inverted,
        "settings_project": str(settings.project_root.name),
    }


@app.get("/api/etfs")
def get_etfs(kind: str = "plain", limit: int = 0) -> dict:
    """ETF cohort with Weinstein stages, ranked within the ETF universe.

    Served from the artifact written by `marketdata etf-stages`; classifying
    ~3.5k ETFs takes about two minutes, which is a nightly job rather than a
    request. rs_rating here is a percentile among ETFs — never comparable to
    the screener's, which ranks stocks against stocks.
    """
    settings = _api_settings()
    path = settings.project_root / "data" / "etf_stages.json"
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="No ETF cohort yet. Run `stock_scout.cli marketdata etf-stages`.",
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Unreadable ETF cohort: {e}") from e
    rows = payload.get("rows") or []
    wanted = {k.strip() for k in str(kind or "").split(",") if k.strip()}
    if wanted and "all" not in wanted:
        rows = [r for r in rows if str(r.get("etf_kind")) in wanted]
    if limit and limit > 0:
        rows = rows[:limit]
    return {
        "as_of": payload.get("as_of"),
        "count": len(rows),
        "total": payload.get("count"),
        "rows": rows,
    }


@app.get("/api/groups/history")
def get_group_history(level: str = "sector", range: str = "scan", top: int | None = None) -> dict:
    """Time-series of group median RS across scans for the multi-line rotation
    chart. `level` is 'sector' or 'industry'; `range` is scan|1m|3m|6m|ytd|1y;
    `top` caps the number of groups (used to keep the industries chart readable)."""
    from stock_scout.reporting.group_history import build_history_series, load_group_history

    lvl = "industry" if str(level).lower().startswith("ind") else "sector"
    hist = load_group_history(GROUP_HISTORY_PATH)
    return build_history_series(hist, lvl, range_key=range, top=top)


def _ipo_enrich_map(date: str) -> dict[str, dict]:
    """Per-ticker current snapshot (price/RS/sector/actionability) for IPO rows,
    merged from the run's stage rows and candidates."""
    m: dict[str, dict] = {}
    for s in _load_stages(date):
        t = str(s.get("ticker") or "").upper()
        if not t:
            continue
        m[t] = {
            "price": s.get("price"),
            "rs_rating": s.get("rs_rating"),
            "sector": s.get("sector"),
            "stage": s.get("stage"),
            "in_candidates": False,
        }
    try:
        cands = _load_candidates(date)
    except HTTPException:
        cands = []
    for c in cands:
        t = str(c.get("ticker") or "").upper()
        if not t:
            continue
        e = m.setdefault(t, {})
        e["price"] = c.get("price", e.get("price"))
        e["rs_rating"] = c.get("rs_rating", e.get("rs_rating"))
        e["sector"] = c.get("sector", e.get("sector"))
        e["actionability"] = c.get("actionability")
        e["primary_setup"] = c.get("primary_setup")
        e["in_candidates"] = True
    return m


def _ipo_index_for_run(date: str):
    """(year -> [tickers], ticker -> enrich) limited to this run's universe."""
    from stock_scout.data.ipo_cache import build_ipo_index

    enrich = _ipo_enrich_map(date)
    index = build_ipo_index(IPO_CACHE_PATH, universe=list(enrich.keys()) or None)
    return index, enrich


@app.get("/api/runs/{date}/ipos")
def get_ipos(date: str) -> dict:
    """Per-year counts of IPO tickers present in this run's universe."""
    index, _ = _ipo_index_for_run(date)
    years = [{"year": y, "count": len(t)} for y, t in sorted(index.items(), reverse=True)]
    return {"years": years, "total": sum(len(t) for t in index.values())}


@app.get("/api/runs/{date}/ipos/{year}")
def get_ipos_for_year(date: str, year: str) -> list[dict]:
    """IPO tickers that listed in `year` and are in this run's universe, enriched
    with current price / RS / sector / actionability and sorted by RS desc."""
    index, enrich = _ipo_index_for_run(date)
    out: list[dict] = []
    for t in index.get(str(year), []):
        e = enrich.get(t, {})
        out.append(
            {
                "ticker": t,
                "ipo_year": int(year) if str(year).isdigit() else None,
                "price": e.get("price"),
                "rs_rating": e.get("rs_rating"),
                "sector": e.get("sector"),
                "stage": e.get("stage"),
                "actionability": e.get("actionability"),
                "primary_setup": e.get("primary_setup"),
                "in_candidates": bool(e.get("in_candidates")),
            }
        )
    out.sort(key=lambda r: (r["rs_rating"] is None, -(r["rs_rating"] or 0.0), r["ticker"]))
    return out


# --------------------------------------------------------------------------- #
# Alerts — the one writable store. Persisted to data/alerts.json; evaluated
# post-scan by the CLI (screen-filter matches + trendline touches → Telegram).
# --------------------------------------------------------------------------- #
DATA_DIR = PROJECT_ROOT / "data"
DRAWINGS_PATH = DATA_DIR / "drawings.json"
ALERTS_PATH = DATA_DIR / "alerts.json"
ALERT_EVENTS_PATH = DATA_DIR / "alert_events.json"
WATCHLISTS_PATH = DATA_DIR / "watchlists.json"

ALERT_KINDS = {"screen", "price", "drawing", "watchlist"}
DRAWING_TYPES = {"trendline", "ray", "horizontal", "vertical", "rectangle", "channel", "fib", "text", "measure"}
ALERT_OPERATORS = {
    "crossing",
    "crossing_up",
    "crossing_down",
    "greater_than",
    "less_than",
    "touch",
    "entering",
    "exiting",
    "inside",
    "outside",
}
BOX_OPERATORS = {"entering", "exiting", "inside", "outside"}
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,15}$")


class DrawingPoint(BaseModel):
    time: str | None = None
    price: float | None = None


class ChartDrawingIn(BaseModel):
    id: str | None = None
    ticker: str
    type: str = "trendline"
    points: list[DrawingPoint] = Field(default_factory=list)
    style: dict = Field(default_factory=dict)
    extend: str | None = "none"
    text: str | None = None
    fibLevels: list[float] | None = None
    locked: bool = False
    hidden: bool = False


class ScreenAlertIn(BaseModel):
    id: str | None = None
    name: str = "Screen alert"
    filter: dict = Field(default_factory=dict)
    enabled: bool = True


class PriceAlertIn(BaseModel):
    id: str | None = None
    name: str | None = None
    ticker: str
    price: float
    operator: str = "crossing_up"
    enabled: bool = True


class DrawingAlertIn(BaseModel):
    id: str | None = None
    name: str | None = None
    ticker: str
    drawing_id: str | None = None
    operator: str = "touch"
    enabled: bool = True
    level: float | None = None
    points: list[DrawingPoint] | None = None


class WatchlistAlertIn(BaseModel):
    id: str | None = None
    name: str | None = None
    watchlist_id: str | None = None
    filter: dict = Field(default_factory=dict)
    enabled: bool = True


class AlertPreviewIn(BaseModel):
    kind: str
    alert: dict
    date: str | None = None


class WatchlistIn(BaseModel):
    id: str | None = None
    name: str = "Watchlist"


class WatchlistTickerIn(BaseModel):
    ticker: str | None = None
    tickers: list[str] | None = None
    section_id: str | None = None


class WatchlistItemPatch(BaseModel):
    note: str | None = None
    tags: list[str] | None = None
    section_id: str | None = None
    order: int | None = None


class WatchlistsImportIn(BaseModel):
    lists: list[dict] = Field(default_factory=list)
    active_id: str | None = None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _normalize_ticker(value: str | None, *, required: bool = True) -> str | None:
    ticker = str(value or "").strip().upper()
    if not ticker:
        if required:
            raise HTTPException(status_code=400, detail="ticker is required")
        return None
    if not TICKER_RE.match(ticker):
        raise HTTPException(status_code=400, detail=f"invalid ticker: {ticker}")
    return ticker


def _safe_ticker(value: str | None) -> str | None:
    try:
        return _normalize_ticker(value, required=False)
    except HTTPException:
        return None


def _finite_number(value, field: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"{field} must be a number") from e
    if not math.isfinite(out):
        raise HTTPException(status_code=400, detail=f"{field} must be finite")
    return out


def _clean_points(points: list[dict] | None, *, min_points: int = 2) -> list[dict]:
    out: list[dict] = []
    for p in points or []:
        if not isinstance(p, dict):
            continue
        if not p.get("time") or p.get("price") is None:
            continue
        out.append({"time": str(p.get("time"))[:10], "price": _finite_number(p.get("price"), "point.price")})
    if len(out) < min_points:
        raise HTTPException(status_code=400, detail=f"at least {min_points} valid point(s) required")
    return out


def _validate_drawing_item(item: dict) -> dict:
    item["ticker"] = _normalize_ticker(item.get("ticker"))
    dtype = str(item.get("type") or "trendline")
    if dtype not in DRAWING_TYPES:
        raise HTTPException(status_code=400, detail=f"drawing type must be one of {sorted(DRAWING_TYPES)}")
    item["type"] = dtype
    min_points = 1 if dtype == "text" else 2
    item["points"] = _clean_points(item.get("points"), min_points=min_points)
    if item.get("fibLevels") is not None:
        item["fibLevels"] = [_finite_number(x, "fibLevels") for x in item.get("fibLevels") or []]
    if item.get("extend") not in {None, "none", "left", "right", "both"}:
        raise HTTPException(status_code=400, detail="extend must be none, left, right, or both")
    return item


def _validate_alert_operator(operator: str, *, kind: str) -> str:
    op = str(operator or "").strip()
    if op not in ALERT_OPERATORS:
        raise HTTPException(status_code=400, detail=f"operator must be one of {sorted(ALERT_OPERATORS)}")
    if kind in {"price", "line"} and op in BOX_OPERATORS:
        raise HTTPException(status_code=400, detail=f"{op} is only valid for box-like drawings")
    return op


def _upsert(items: list[dict], item: dict, prefix: str = "id") -> dict:
    if not item.get("id"):
        item["id"] = _new_id(prefix)
        item["created_at"] = item.get("created_at") or _now()
    else:
        existing = next((x for x in items if x.get("id") == item["id"]), None)
        if existing and existing.get("created_at") and not item.get("created_at"):
            item["created_at"] = existing.get("created_at")
    item["updated_at"] = _now()
    items[:] = [x for x in items if x.get("id") != item["id"]]
    items.append(item)
    return item


def _line_type_from_points(points: list[dict]) -> str:
    if len(points) >= 2 and points[0].get("price") == points[1].get("price"):
        return "horizontal"
    return "trendline"


def _legacy_trendline_drawings() -> list[dict]:
    raw = _read_json(ALERTS_PATH, {})
    if not isinstance(raw, dict):
        return []
    out: list[dict] = []
    for t in raw.get("trendline", []) or []:
        points = t.get("points") or []
        if not t.get("ticker") or len(points) < 2:
            continue
        out.append(
            {
                "id": t.get("drawing_id") or t.get("id") or _new_id("legacy_dwg"),
                "ticker": str(t.get("ticker")).upper(),
                "type": _line_type_from_points(points),
                "points": points,
                "style": {},
                "extend": "both",
                "text": None,
                "fibLevels": None,
                "locked": False,
                "hidden": False,
                "created_at": t.get("updated_at"),
                "updated_at": t.get("updated_at"),
                "legacy": True,
            }
        )
    return out


def _load_drawings_store() -> dict:
    data = _read_json(DRAWINGS_PATH, {"version": 1, "drawings": []})
    drawings = data.get("drawings", []) if isinstance(data, dict) else []
    seen = {d.get("id") for d in drawings}
    for d in _legacy_trendline_drawings():
        if d.get("id") not in seen:
            drawings.append(d)
    return {"version": 1, "drawings": drawings}


def _save_drawings_store(store: dict) -> None:
    clean = [d for d in store.get("drawings", []) if not d.get("legacy")]
    _write_json(DRAWINGS_PATH, {"version": 1, "drawings": clean})


def _legacy_alert_to_drawing_alert(t: dict) -> dict | None:
    if not t.get("enabled", True):
        return None
    operator = {"break_up": "crossing_up", "break_down": "crossing_down", "touch": "touch"}.get(t.get("mode"), "touch")
    ticker = str(t.get("ticker") or "").upper()
    if not ticker:
        return None
    return {
        "id": t.get("id") or _new_id("al"),
        "name": f"{ticker} {operator.replace('_', ' ')}",
        "ticker": ticker,
        "drawing_id": t.get("drawing_id") or t.get("id"),
        "operator": operator,
        "enabled": bool(t.get("enabled", True)),
        "points": t.get("points") or [],
        "created_at": t.get("updated_at"),
        "updated_at": t.get("updated_at"),
        "legacy": True,
    }


def _normalize_alerts_store(data: dict | None) -> dict:
    data = data if isinstance(data, dict) else {}
    store = {
        "version": 2,
        "screen": list(data.get("screen", []) or []),
        "price": list(data.get("price", []) or []),
        "drawing": list(data.get("drawing", []) or []),
        "watchlist": list(data.get("watchlist", []) or []),
    }
    seen = {a.get("id") for a in store["drawing"]}
    for legacy in data.get("trendline", []) or []:
        converted = _legacy_alert_to_drawing_alert(legacy)
        if converted and converted.get("id") not in seen:
            store["drawing"].append(converted)
    store["trendline"] = list(data.get("trendline", []) or [])
    return store


def _load_alerts_store() -> dict:
    return _normalize_alerts_store(_read_json(ALERTS_PATH, {}))


def _save_alerts_store(store: dict) -> None:
    out = {
        "version": 2,
        "screen": store.get("screen", []),
        "price": store.get("price", []),
        "drawing": [a for a in store.get("drawing", []) if not a.get("legacy")],
        "watchlist": store.get("watchlist", []),
    }
    _write_json(ALERTS_PATH, out)


def _alert_item_from_kind(kind: str, payload: dict) -> dict:
    if kind == "screen":
        item = ScreenAlertIn(**payload).model_dump()
        if not isinstance(item.get("filter"), dict):
            raise HTTPException(status_code=400, detail="filter must be an object")
    elif kind == "price":
        item = PriceAlertIn(**payload).model_dump()
        item["ticker"] = _normalize_ticker(item.get("ticker"))
        item["price"] = _finite_number(item.get("price"), "price")
        item["operator"] = _validate_alert_operator(item.get("operator", "crossing_up"), kind="price")
    elif kind == "drawing":
        item = DrawingAlertIn(**payload).model_dump()
        item["ticker"] = _normalize_ticker(item.get("ticker"))
        item["operator"] = _validate_alert_operator(item.get("operator", "touch"), kind="drawing")
        if item.get("level") is not None:
            item["level"] = _finite_number(item.get("level"), "level")
        if not item.get("drawing_id"):
            item["points"] = _clean_points(item.get("points"), min_points=2)
    elif kind == "watchlist":
        item = WatchlistAlertIn(**payload).model_dump()
        if not isinstance(item.get("filter"), dict):
            raise HTTPException(status_code=400, detail="filter must be an object")
    else:
        raise HTTPException(status_code=400, detail=f"kind must be one of {sorted(ALERT_KINDS)}")
    return item


def _load_alert_events(limit: int = 200) -> list[dict]:
    data = _read_json(ALERT_EVENTS_PATH, [])
    if not isinstance(data, list):
        return []
    return list(reversed(data[-limit:]))


def _load_watchlists_store() -> dict:
    data = _read_json(WATCHLISTS_PATH, {"version": 1, "lists": [], "active_id": None})
    if not isinstance(data, dict):
        data = {"version": 1, "lists": [], "active_id": None}
    lists = data.get("lists", []) if isinstance(data.get("lists"), list) else []
    for wl in lists:
        wl.setdefault("sections", [{"id": "default", "name": "Main", "order": 0}])
        items = wl.get("items")
        if not isinstance(items, list):
            tickers = wl.get("tickers", []) if isinstance(wl.get("tickers"), list) else []
            items = [{"ticker": str(t).upper(), "section_id": "default", "note": "", "tags": [], "order": i} for i, t in enumerate(tickers)]
            wl["items"] = items
        clean_items: list[dict] = []
        seen_tickers: set[str] = set()
        for i, item in enumerate(wl["items"]):
            tu = _safe_ticker(str(item.get("ticker") or ""))
            if not tu or tu in seen_tickers:
                continue
            item["ticker"] = tu
            item.setdefault("section_id", "default")
            item["note"] = str(item.get("note") or "")[:2000]
            tags = item.get("tags") if isinstance(item.get("tags"), list) else []
            item["tags"] = [str(tag).strip() for tag in tags if str(tag).strip()]
            item.setdefault("order", i)
            item.setdefault("added_at", wl.get("created_at") or _now())
            seen_tickers.add(tu)
            clean_items.append(item)
        wl["items"] = clean_items
        wl["tickers"] = [item["ticker"] for item in sorted(wl["items"], key=lambda x: x.get("order", 0)) if item.get("ticker")]
    active = data.get("active_id")
    if active and not any(w.get("id") == active for w in lists):
        active = None
    return {"version": 1, "lists": lists, "active_id": active or (lists[0].get("id") if lists else None)}


def _save_watchlists_store(store: dict) -> None:
    _write_json(WATCHLISTS_PATH, {"version": 1, "lists": store.get("lists", []), "active_id": store.get("active_id")})


def _find_watchlist(store: dict, watchlist_id: str) -> dict:
    for wl in store.get("lists", []):
        if wl.get("id") == watchlist_id:
            return wl
    raise HTTPException(status_code=404, detail="watchlist not found")


def _refresh_watchlist_tickers(wl: dict) -> None:
    wl["items"] = sorted(wl.get("items", []), key=lambda x: (x.get("section_id") or "", x.get("order", 0), x.get("ticker") or ""))
    wl["tickers"] = [item["ticker"] for item in wl["items"] if item.get("ticker")]
    wl["updated_at"] = _now()


def _rows_for_latest_or(date_value: str | None) -> list[dict]:
    d = date_value or (_list_run_dates()[0] if _list_run_dates() else None)
    if not d:
        return []
    try:
        return _load_candidates(d)
    except Exception:  # noqa: BLE001
        return []


@app.get("/api/alerts")
def get_alerts() -> dict:
    return _load_alerts_store()


@app.get("/api/drawings")
def get_drawings(ticker: str | None = None) -> list[dict]:
    drawings = _load_drawings_store().get("drawings", [])
    if ticker:
        tu = ticker.upper()
        drawings = [d for d in drawings if str(d.get("ticker", "")).upper() == tu]
    return drawings


@app.post("/api/drawings")
def upsert_drawing(drawing: ChartDrawingIn) -> dict:
    store = _load_drawings_store()
    item = drawing.model_dump()
    item = _validate_drawing_item(item)
    _upsert(store["drawings"], item, "dwg")
    _save_drawings_store(store)
    return item


@app.patch("/api/drawings/{drawing_id}")
def patch_drawing(drawing_id: str, patch: dict) -> dict:
    store = _load_drawings_store()
    existing = next((d for d in store["drawings"] if d.get("id") == drawing_id), None)
    if not existing:
        raise HTTPException(status_code=404, detail="drawing not found")
    item = {**existing, **patch, "id": drawing_id}
    item = _validate_drawing_item(item)
    _upsert(store["drawings"], item, "dwg")
    _save_drawings_store(store)
    return item


@app.delete("/api/drawings/{drawing_id}")
def delete_drawing(drawing_id: str) -> dict:
    store = _load_drawings_store()
    before = len(store["drawings"])
    store["drawings"] = [d for d in store["drawings"] if d.get("id") != drawing_id]
    _save_drawings_store(store)
    alerts = _load_alerts_store()
    alerts["drawing"] = [a for a in alerts.get("drawing", []) if a.get("drawing_id") != drawing_id]
    _save_alerts_store(alerts)
    return {"ok": True, "removed": before - len(store["drawings"])}


@app.get("/api/alerts/events")
def get_alert_events(limit: int = 200) -> list[dict]:
    return _load_alert_events(limit)


@app.post("/api/alerts/preview")
def preview_alert(req: AlertPreviewIn) -> dict:
    from stock_scout.pipeline import alerts as alerts_mod

    kind = req.kind
    alert = req.alert
    if kind == "screen":
        return {"matches": alerts_mod.evaluate_screen(_rows_for_latest_or(req.date), alert, cap=100)}
    if kind == "watchlist":
        return {"matches": alerts_mod.evaluate_watchlist(_rows_for_latest_or(req.date), alert, _load_watchlists_store(), cap=100)}
    if kind in {"price", "drawing"}:
        ticker = str(alert.get("ticker") or "").upper()
        if not ticker:
            return {"matches": []}
        try:
            bars = [b.model_dump() for b in get_ohlcv(req.date or latest_run()["date"], ticker, days=120)]
        except Exception:  # noqa: BLE001
            bars = []
        fire = alerts_mod.evaluate_price_alert(alert, bars) if kind == "price" else alerts_mod.evaluate_drawing_alert(alert, bars, _load_drawings_store().get("drawings", []))
        return {"matches": [fire] if fire else []}
    raise HTTPException(status_code=400, detail=f"kind must be one of {sorted(ALERT_KINDS)}")


@app.post("/api/alerts/screen")
def upsert_screen_alert(alert: ScreenAlertIn) -> dict:
    return upsert_alert("screen", alert.model_dump())


@app.post("/api/alerts/trendline")
def upsert_trendline_alert(alert: dict) -> dict:
    return upsert_alert("trendline", alert)


@app.post("/api/alerts/{kind}")
def upsert_alert(kind: str, payload: dict) -> dict:
    if kind == "trendline":
        payload = {
            "id": payload.get("id"),
            "ticker": payload.get("ticker"),
            "drawing_id": payload.get("id"),
            "operator": {"break_up": "crossing_up", "break_down": "crossing_down", "touch": "touch"}.get(payload.get("mode"), "touch"),
            "enabled": payload.get("enabled", True),
            "points": payload.get("points") or [],
        }
        kind = "drawing"
    store = _load_alerts_store()
    item = _alert_item_from_kind(kind, payload)
    _upsert(store[kind], item, "al")
    _save_alerts_store(store)
    return item


@app.patch("/api/alerts/{kind}/{alert_id}")
def patch_alert(kind: str, alert_id: str, patch: dict) -> dict:
    if kind not in ALERT_KINDS:
        raise HTTPException(status_code=400, detail=f"kind must be one of {sorted(ALERT_KINDS)}")
    store = _load_alerts_store()
    existing = next((a for a in store[kind] if a.get("id") == alert_id), None)
    if not existing:
        raise HTTPException(status_code=404, detail="alert not found")
    item = _alert_item_from_kind(kind, {**existing, **patch, "id": alert_id})
    _upsert(store[kind], item, "al")
    _save_alerts_store(store)
    return item


@app.delete("/api/alerts/{kind}/{alert_id}")
def delete_alert(kind: str, alert_id: str) -> dict:
    if kind == "trendline":
        kind = "drawing"
    if kind not in ALERT_KINDS:
        raise HTTPException(status_code=400, detail=f"kind must be one of {sorted(ALERT_KINDS)}")
    store = _load_alerts_store()
    before = len(store[kind])
    store[kind] = [x for x in store[kind] if x.get("id") != alert_id]
    _save_alerts_store(store)
    return {"ok": True, "removed": before - len(store[kind])}


@app.get("/api/watchlists")
def get_watchlists() -> dict:
    return _load_watchlists_store()


@app.post("/api/watchlists")
def create_watchlist(watchlist: WatchlistIn) -> dict:
    store = _load_watchlists_store()
    item = {
        "id": watchlist.id or _new_id("wl"),
        "name": watchlist.name.strip() or "Untitled",
        "sections": [{"id": "default", "name": "Main", "order": 0}],
        "items": [],
        "tickers": [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    store["lists"].append(item)
    store["active_id"] = item["id"]
    _save_watchlists_store(store)
    return item


@app.patch("/api/watchlists/{watchlist_id}")
def patch_watchlist(watchlist_id: str, patch: dict) -> dict:
    store = _load_watchlists_store()
    wl = _find_watchlist(store, watchlist_id)
    if "name" in patch:
        wl["name"] = str(patch["name"]).strip() or wl.get("name", "Untitled")
    if patch.get("active"):
        store["active_id"] = watchlist_id
    if isinstance(patch.get("sections"), list):
        wl["sections"] = patch["sections"]
    _refresh_watchlist_tickers(wl)
    _save_watchlists_store(store)
    return wl


@app.delete("/api/watchlists/{watchlist_id}")
def delete_watchlist(watchlist_id: str) -> dict:
    store = _load_watchlists_store()
    before = len(store["lists"])
    store["lists"] = [w for w in store["lists"] if w.get("id") != watchlist_id]
    if store.get("active_id") == watchlist_id:
        store["active_id"] = store["lists"][0].get("id") if store["lists"] else None
    _save_watchlists_store(store)
    return {"ok": True, "removed": before - len(store["lists"])}


@app.post("/api/watchlists/{watchlist_id}/tickers")
def add_watchlist_tickers(watchlist_id: str, payload: WatchlistTickerIn) -> dict:
    store = _load_watchlists_store()
    wl = _find_watchlist(store, watchlist_id)
    raw = payload.tickers if payload.tickers is not None else ([payload.ticker] if payload.ticker else [])
    existing = {str(item.get("ticker") or "").upper() for item in wl.get("items", [])}
    next_order = max([int(item.get("order", 0)) for item in wl.get("items", [])] + [-1]) + 1
    for t in raw:
        tu = _safe_ticker(str(t or ""))
        if not tu or tu in existing:
            continue
        wl.setdefault("items", []).append({"ticker": tu, "section_id": payload.section_id or "default", "note": "", "tags": [], "order": next_order, "added_at": _now()})
        existing.add(tu)
        next_order += 1
    _refresh_watchlist_tickers(wl)
    _save_watchlists_store(store)
    return wl


@app.patch("/api/watchlists/{watchlist_id}/items/{ticker}")
def patch_watchlist_item(watchlist_id: str, ticker: str, patch: WatchlistItemPatch) -> dict:
    store = _load_watchlists_store()
    wl = _find_watchlist(store, watchlist_id)
    tu = _normalize_ticker(ticker)
    item = next((x for x in wl.get("items", []) if x.get("ticker") == tu), None)
    if not item:
        raise HTTPException(status_code=404, detail="watchlist item not found")
    update = patch.model_dump(exclude_unset=True)
    if "tags" in update and update["tags"] is not None:
        update["tags"] = [str(tag).strip() for tag in update["tags"] if str(tag).strip()]
    if "note" in update and update["note"] is not None:
        update["note"] = str(update["note"])[:2000]
    item.update(update)
    _refresh_watchlist_tickers(wl)
    _save_watchlists_store(store)
    return item


@app.delete("/api/watchlists/{watchlist_id}/tickers/{ticker}")
def delete_watchlist_ticker(watchlist_id: str, ticker: str) -> dict:
    store = _load_watchlists_store()
    wl = _find_watchlist(store, watchlist_id)
    before = len(wl.get("items", []))
    tu = _normalize_ticker(ticker)
    wl["items"] = [item for item in wl.get("items", []) if item.get("ticker") != tu]
    _refresh_watchlist_tickers(wl)
    _save_watchlists_store(store)
    return {"ok": True, "removed": before - len(wl.get("items", []))}


@app.post("/api/watchlists/import")
def import_watchlists(payload: WatchlistsImportIn) -> dict:
    store = _load_watchlists_store()
    if store.get("lists"):
        return store
    now = _now()
    for src in payload.lists:
        tickers = src.get("tickers") or [item.get("ticker") for item in src.get("items", []) or []]
        wl = {
            "id": src.get("id") or _new_id("wl"),
            "name": src.get("name") or "Imported",
            "sections": src.get("sections") or [{"id": "default", "name": "Main", "order": 0}],
            "items": [],
            "created_at": src.get("createdAt") or src.get("created_at") or now,
            "updated_at": now,
        }
        seen: set[str] = set()
        for i, t in enumerate(tickers):
            tu = _safe_ticker(str(t or ""))
            if not tu or tu in seen:
                continue
            wl["items"].append({"ticker": tu, "section_id": "default", "note": "", "tags": [], "order": i, "added_at": now})
            seen.add(tu)
        _refresh_watchlist_tickers(wl)
        store["lists"].append(wl)
    store["active_id"] = payload.active_id if any(w.get("id") == payload.active_id for w in store["lists"]) else (store["lists"][0].get("id") if store["lists"] else None)
    _save_watchlists_store(store)
    return store


@app.get("/api/watchlists/export")
def export_watchlists() -> dict:
    return _load_watchlists_store()


@app.get("/api/health")
def health() -> dict:
    dates = _list_run_dates()
    return {"ok": True, "status": "ok", "runs": len(dates), "latest": dates[0] if dates else None}


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


@app.get("/api/system/status")
def system_status() -> dict:
    import_ok = True
    import_error = ""
    try:
        import stock_scout  # noqa: F401
    except Exception as e:  # noqa: BLE001
        import_ok = False
        import_error = str(e)
    web_build = PROJECT_ROOT / "web" / ".next" / "BUILD_ID"
    python_exe = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    return {
        "ok": import_ok and CONFIG_PATH.exists(),
        "project_root": str(PROJECT_ROOT),
        "config_exists": CONFIG_PATH.exists(),
        "env_exists": ENV_PATH.exists(),
        "src_exists": SRC_DIR.exists(),
        "stock_scout_importable": import_ok,
        "stock_scout_import_error": import_error,
        "venv_python_exists": python_exe.exists(),
        "web_build_exists": web_build.exists(),
        "ports": {
            "api": {"port": 8765, "listening": _port_open(8765)},
            "web": {"port": 3000, "listening": _port_open(3000)},
        },
    }


@app.get("/api/runs/{date}/stats")
def get_run_stats(date: str) -> dict:
    """Return run_metadata.json for the given date (universe size, prefilter
    pass count, setup trigger counts, timings, AI cost, validation)."""
    meta_path = _run_dir(date) / "run_metadata.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail=f"No metadata for {date}")
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return {**data, **normalize_run_metadata(meta_path.parent)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Bad metadata file: {e}")


@app.post("/api/runs/{date}/rescore")
def rescore_run(date: str) -> None:
    raise HTTPException(
        status_code=409,
        detail="Re-scoring existing reports is disabled while ranking changes are frozen.",
    )


# ---------------------------------------------------------------------------
# Settings — config.yaml + .env editing
# ---------------------------------------------------------------------------

from datetime import datetime as _dt

import yaml


_ENV_KEYS = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "TIINGO_API_KEY",
    "FMP_API_KEY",
    "FRED_API_KEY",
    "ALPACA_API_KEY",
    "ALPACA_SECRET_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
]


def _read_env_file() -> dict[str, str]:
    if not ENV_PATH.exists():
        return {}
    out: dict[str, str] = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _write_env_file(values: dict[str, str]) -> None:
    """Preserve unknown keys + comments; only update keys we know."""
    existing_lines: list[str] = []
    if ENV_PATH.exists():
        existing_lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    updated_keys: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in values:
            new_lines.append(f"{key}={values[key]}")
            updated_keys.add(key)
        else:
            new_lines.append(line)
    for k, v in values.items():
        if k not in updated_keys:
            new_lines.append(f"{k}={v}")
    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


@app.get("/api/settings/config")
def get_config() -> dict:
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config.yaml missing")
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}


class ConfigPatch(BaseModel):
    # Free-form dict: top-level keys from config.yaml. Server merges in.
    patch: dict


@app.put("/api/settings/config")
def update_config(body: ConfigPatch) -> dict:
    current = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}

    def deep_merge(a: dict, b: dict) -> dict:
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict):
                deep_merge(a[k], v)
            else:
                a[k] = v
        return a

    deep_merge(current, body.patch)
    try:
        from stock_scout.config.schema import Settings

        Settings(**current)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=e.errors()) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    CONFIG_PATH.write_text(yaml.safe_dump(current, sort_keys=False), encoding="utf-8")
    return {"ok": True, "config": current}


@app.get("/api/settings/env-status")
def env_status() -> dict:
    """Return which env keys are set (True/False). Never return the value."""
    values = _read_env_file()
    return {k: bool(values.get(k)) for k in _ENV_KEYS}


class EnvUpdate(BaseModel):
    keys: dict[str, str]  # key -> value; empty string clears


@app.put("/api/settings/env-keys")
def update_env(body: EnvUpdate) -> dict:
    safe = {k: v for k, v in body.keys.items() if k in _ENV_KEYS}
    if not safe:
        raise HTTPException(status_code=400, detail="No known keys in payload")
    current = _read_env_file()
    current.update(safe)
    _write_env_file(current)
    return {"ok": True, "updated": list(safe.keys())}


# ---------------------------------------------------------------------------
# Automation — Windows Task Scheduler + Telegram daily workflow
# ---------------------------------------------------------------------------


AUTOMATION_TASK_NAME = "Stock Scout Daily Scan"
DAILY_SCRIPT = PROJECT_ROOT / "scripts" / "daily_scan_telegram.ps1"
INSTALL_TASK_SCRIPT = PROJECT_ROOT / "scripts" / "install_daily_scan_task.ps1"
REMOVE_TASK_SCRIPT = PROJECT_ROOT / "scripts" / "remove_daily_scan_task.ps1"
TELEGRAM_MARKER_PATH = REPORTS_DIR / ".telegram_sent.json"


def _automation_config() -> dict:
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return cfg.get("automation") or {}


def _powershell() -> str:
    return "powershell.exe" if sys.platform == "win32" else "pwsh"


def _run_powershell_script(script: Path, args: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    if not script.exists():
        raise HTTPException(status_code=500, detail=f"Missing script: {script}")
    cmd = [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args]
    try:
        return subprocess.run(
            cmd,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise HTTPException(status_code=504, detail=f"Command timed out: {e}") from e


def _scout_env() -> dict[str, str]:
    env = os.environ.copy()
    src = str(SRC_DIR)
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src if not current else f"{src}{os.pathsep}{current}"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["NEXT_PUBLIC_API_BASE"] = "http://127.0.0.1:8765"
    return env


def _scout_cli_cmd(args: list[str]) -> list[str]:
    python_exe = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(sys.executable)
    return [str(python_exe), "-m", "stock_scout.cli", *args]


def _scheduled_task_status() -> dict:
    if sys.platform != "win32":
        return {"available": False, "installed": False, "detail": "Task Scheduler requires Windows"}
    query = subprocess.run(
        ["schtasks", "/Query", "/TN", AUTOMATION_TASK_NAME, "/V", "/FO", "LIST"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if query.returncode != 0:
        return {"available": True, "installed": False, "detail": "not installed"}
    values: dict[str, str] = {}
    for line in query.stdout.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        values[k.strip()] = v.strip()
    return {
        "available": True,
        "installed": True,
        "task_name": AUTOMATION_TASK_NAME,
        "next_run_time": values.get("Next Run Time"),
        "last_run_time": values.get("Last Run Time"),
        "last_result": values.get("Last Result"),
        "status": values.get("Status"),
        "task_to_run": values.get("Task To Run"),
        "detail": "installed",
    }


def _telegram_marker_status() -> dict:
    if not TELEGRAM_MARKER_PATH.exists():
        return {
            "path": str(TELEGRAM_MARKER_PATH),
            "count": 0,
            "last_sent": None,
        }
    try:
        data = json.loads(TELEGRAM_MARKER_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {
            "path": str(TELEGRAM_MARKER_PATH),
            "count": 0,
            "last_sent": None,
            "error": "Could not read Telegram sent marker",
        }
    items = [v for v in data.values() if isinstance(v, dict)]
    items.sort(key=lambda x: str(x.get("sent_at") or ""), reverse=True)
    return {
        "path": str(TELEGRAM_MARKER_PATH),
        "count": len(items),
        "last_sent": items[0] if items else None,
    }


@app.get("/api/automation/status")
def automation_status() -> dict:
    env = _read_env_file()
    cfg = _automation_config()
    log_dir = PROJECT_ROOT / "logs"
    logs = sorted(log_dir.glob("daily_automation_*.log"), key=lambda p: p.stat().st_mtime, reverse=True) if log_dir.exists() else []
    latest_log = logs[0] if logs else None
    return {
        "config": cfg,
        "telegram": {
            "bot_token_set": bool(env.get("TELEGRAM_BOT_TOKEN")),
            "chat_id_set": bool(env.get("TELEGRAM_CHAT_ID")),
        },
        "task": _scheduled_task_status(),
        "telegram_marker": _telegram_marker_status(),
        "latest_log": str(latest_log) if latest_log else None,
        "latest_log_tail": _read_log_tail(latest_log, 40) if latest_log else [],
    }


class AutomationConfigPatch(BaseModel):
    enabled: bool = False
    schedule_time: str = "22:30"
    weekdays_only: bool = True
    run_ai: bool = True
    ai_provider: str = "groq"
    ai_top_n: int = 15
    telegram_top_focus: int = 8
    telegram_top_launch: int = 4
    telegram_top_accumulation: int = 4
    power_action: str = "Hibernate"


def _validate_automation_patch(patch: AutomationConfigPatch) -> dict:
    try:
        _dt.strptime(patch.schedule_time, "%H:%M")
    except ValueError as e:
        raise HTTPException(status_code=400, detail="schedule_time must be HH:MM") from e
    if patch.power_action not in {"Hibernate", "Sleep", "Shutdown", "None"}:
        raise HTTPException(status_code=400, detail="power_action must be Hibernate, Sleep, Shutdown, or None")
    if patch.ai_top_n < 1 or patch.ai_top_n > 100:
        raise HTTPException(status_code=400, detail="ai_top_n must be 1..100")
    return patch.model_dump()


@app.put("/api/automation/config")
def automation_config_update(body: AutomationConfigPatch) -> dict:
    patch = _validate_automation_patch(body)
    current = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    current["automation"] = patch
    CONFIG_PATH.write_text(yaml.safe_dump(current, sort_keys=False), encoding="utf-8")
    return {"ok": True, "config": patch}


@app.post("/api/automation/install")
def automation_install() -> dict:
    cfg = _automation_config()
    if not cfg:
        raise HTTPException(status_code=400, detail="automation config missing")
    args = [
        "-Time",
        str(cfg.get("schedule_time", "22:30")),
        "-PowerAction",
        str(cfg.get("power_action", "Hibernate")),
        "-Provider",
        str(cfg.get("ai_provider", "groq")),
        "-TopAI",
        str(cfg.get("ai_top_n", 15)),
        "-TopFocus",
        str(cfg.get("telegram_top_focus", 8)),
        "-TopLaunch",
        str(cfg.get("telegram_top_launch", 4)),
        "-TopAccumulation",
        str(cfg.get("telegram_top_accumulation", 4)),
    ]
    if not cfg.get("run_ai", True):
        args.append("-NoAI")
    if not cfg.get("weekdays_only", True):
        args.append("-EveryDay")
    proc = _run_powershell_script(INSTALL_TASK_SCRIPT, args, timeout=120)
    if proc.returncode != 0:
        raise HTTPException(status_code=500, detail=(proc.stderr or proc.stdout)[-1200:])
    return {"ok": True, "stdout": proc.stdout, "task": _scheduled_task_status()}


@app.post("/api/automation/remove")
def automation_remove() -> dict:
    proc = _run_powershell_script(REMOVE_TASK_SCRIPT, [], timeout=120)
    if proc.returncode != 0:
        raise HTTPException(status_code=500, detail=(proc.stderr or proc.stdout)[-1200:])
    return {"ok": True, "stdout": proc.stdout, "task": _scheduled_task_status()}


class AutomationDryRunRequest(BaseModel):
    force_telegram: bool = False


@app.post("/api/automation/dry-run")
def automation_dry_run(req: AutomationDryRunRequest) -> dict:
    cfg = _automation_config()
    args = [
        "-PowerAction",
        "None",
        "-DryRun",
        "-Limit",
        "20",
        "-TopAI",
        str(cfg.get("ai_top_n", 15)),
        "-TopFocus",
        str(cfg.get("telegram_top_focus", 8)),
        "-TopLaunch",
        str(cfg.get("telegram_top_launch", 4)),
        "-TopAccumulation",
        str(cfg.get("telegram_top_accumulation", 4)),
    ]
    if not cfg.get("run_ai", True):
        args += ["-RunAI", "$false"]
    else:
        args += ["-RunAI", "$false", "-Provider", str(cfg.get("ai_provider", "groq"))]
    if req.force_telegram:
        args.append("-ForceTelegram")
    proc = _run_powershell_script(DAILY_SCRIPT, args, timeout=600)
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


@app.post("/api/automation/send-test-digest")
def automation_send_test_digest() -> dict:
    cfg = _automation_config()
    args = [
        "notify",
        "telegram",
        "latest",
        "--digest",
        "daily",
        "--force",
        "--top-focus",
        str(cfg.get("telegram_top_focus", 8)),
        "--top-launch",
        str(cfg.get("telegram_top_launch", 4)),
        "--top-accumulation",
        str(cfg.get("telegram_top_accumulation", 4)),
    ]
    cmd = _scout_cli_cmd(args)
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=_scout_env(), capture_output=True, text=True, timeout=60)
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


@app.post("/api/automation/test-digest")
def automation_test_digest() -> dict:
    cfg = _automation_config()
    args = [
        "notify",
        "telegram",
        "latest",
        "--digest",
        "daily",
        "--dry-run",
        "--top-focus",
        str(cfg.get("telegram_top_focus", 8)),
        "--top-launch",
        str(cfg.get("telegram_top_launch", 4)),
        "--top-accumulation",
        str(cfg.get("telegram_top_accumulation", 4)),
    ]
    cmd = _scout_cli_cmd(args)
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=_scout_env(), capture_output=True, text=True, timeout=60)
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


# ---------------------------------------------------------------------------
# Provider health pings
# ---------------------------------------------------------------------------


@app.get("/api/providers/health")
def providers_health() -> dict:
    """Quick liveness check per provider. Returns {name: {healthy, detail}}."""
    from stock_scout.config.loader import load_config
    from stock_scout.data.factory import build_provider

    settings = load_config()
    out: dict[str, dict] = {}
    for name in ["yfinance", "alpaca", "tiingo", "fmp", "ibkr"]:
        try:
            p = build_provider(name, settings)
            h = p.health_check()
            out[name] = {"healthy": h.healthy, "detail": h.detail}
        except Exception as e:  # noqa: BLE001
            out[name] = {"healthy": False, "detail": str(e)[:200]}
    return out


@app.get("/api/ai/health")
def ai_health() -> dict:
    """Quick ping per AI provider that has an API key set."""
    env = _read_env_file()
    out: dict[str, dict] = {}
    if env.get("ANTHROPIC_API_KEY"):
        try:
            from anthropic import Anthropic

            c = Anthropic(api_key=env["ANTHROPIC_API_KEY"])
            c.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=5,
                messages=[{"role": "user", "content": "ok"}],
            )
            out["claude"] = {"healthy": True, "detail": "ping ok"}
        except Exception as e:  # noqa: BLE001
            out["claude"] = {"healthy": False, "detail": str(e)[:200]}
    else:
        out["claude"] = {"healthy": False, "detail": "no API key"}

    for name, base, model, timeout_s in [
        ("mistral", "https://api.mistral.ai/v1", "mistral-small-latest", 8.0),
        ("groq", "https://api.groq.com/openai/v1", "meta-llama/llama-4-scout-17b-16e-instruct", 8.0),
    ]:
        key_name = f"{name.upper()}_API_KEY"
        if not env.get(key_name):
            out[name] = {"healthy": False, "detail": "no API key"}
            continue
        try:
            from openai import OpenAI

            c = OpenAI(api_key=env[key_name], base_url=base, timeout=timeout_s)
            c.chat.completions.create(
                model=model,
                max_tokens=5,
                messages=[{"role": "user", "content": "ok"}],
            )
            out[name] = {"healthy": True, "detail": f"ping ok ({model})"}
        except Exception as e:  # noqa: BLE001
            out[name] = {"healthy": False, "detail": str(e)[:200]}

    # Ollama
    try:
        import requests as _r

        r = _r.get("http://localhost:11434/api/tags", timeout=2)
        models = [m["name"] for m in r.json().get("models", [])]
        out["ollama"] = {
            "healthy": bool(models),
            "detail": f"models={models[:3]}" if models else "no models pulled",
        }
    except Exception as e:  # noqa: BLE001
        out["ollama"] = {"healthy": False, "detail": f"not running: {str(e)[:120]}"}

    return out


# ---------------------------------------------------------------------------
# Scan launcher — background subprocess so UI can trigger scans
# ---------------------------------------------------------------------------

_scan_state: dict = {
    "running": False,
    "status": "idle",
    "mode": None,
    "pid": None,
    "started_at": None,
    "completed_at": None,
    "duration_s": None,
    "command": None,
    "exit_code": None,
    "last_error": None,
    "latest_run": None,
    "log_tail": [],
}
_scan_lock = threading.Lock()
_scan_process = None
_last_scan_request: dict | None = None
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SCAN_PROCESS_LOCK_PATH = PROJECT_ROOT / "logs" / "ui_scan.pid.json"


def _process_start_token(pid: int) -> str | None:
    """Return a process-instance token, not merely a reusable PID."""
    if pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259

        class FileTime(ctypes.Structure):
            _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
        )
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return None
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return None
            if exit_code.value != still_active:
                return None
            created = FileTime()
            exited = FileTime()
            kernel = FileTime()
            user = FileTime()
            if not kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                return None
            return f"win:{(created.high << 32) | created.low}"
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return None
    proc_stat = Path(f"/proc/{pid}/stat")
    try:
        # Linux field 22 is the process start time in clock ticks.
        return f"proc:{proc_stat.read_text(encoding='utf-8').split()[21]}"
    except (OSError, IndexError):
        return f"pid:{pid}"


def _read_scan_process_lock() -> dict | None:
    if not _SCAN_PROCESS_LOCK_PATH.exists():
        return None
    try:
        payload = json.loads(_SCAN_PROCESS_LOCK_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        try:
            _SCAN_PROCESS_LOCK_PATH.unlink()
        except OSError:
            pass
        return None
    if isinstance(payload, dict):
        return payload
    try:
        _SCAN_PROCESS_LOCK_PATH.unlink()
    except OSError:
        pass
    return None


def _remove_scan_process_lock(*, expected_pid: int | None = None) -> None:
    if expected_pid is not None:
        payload = _read_scan_process_lock()
        if payload is None or int(payload.get("pid") or 0) != expected_pid:
            return
    try:
        _SCAN_PROCESS_LOCK_PATH.unlink()
    except FileNotFoundError:
        pass


def _active_scan_process_lock() -> dict | None:
    payload = _read_scan_process_lock()
    if payload is None:
        return None
    try:
        pid = int(payload.get("pid") or 0)
    except (TypeError, ValueError):
        _remove_scan_process_lock()
        return None
    if pid <= 0:
        _remove_scan_process_lock()
        return None
    current_token = _process_start_token(pid)
    stored_token = str(payload.get("process_start_token") or "")
    if current_token is None or (stored_token and current_token != stored_token):
        _remove_scan_process_lock(expected_pid=pid)
        return None
    return payload


def _write_scan_process_lock(payload: dict) -> None:
    _SCAN_PROCESS_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = _SCAN_PROCESS_LOCK_PATH.with_name(
        f"{_SCAN_PROCESS_LOCK_PATH.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(temp, _SCAN_PROCESS_LOCK_PATH)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _reserve_scan_process_lock(args: list[str], mode: str) -> dict:
    payload = {
        "version": 1,
        "kind": "launcher",
        "pid": os.getpid(),
        "process_start_token": _process_start_token(os.getpid()),
        "mode": mode,
        "command": " ".join(args),
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }
    _SCAN_PROCESS_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    for _attempt in range(2):
        active = _active_scan_process_lock()
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail=f"A scan or AI review is already running (PID {active.get('pid')})",
            )
        temp = _SCAN_PROCESS_LOCK_PATH.with_name(
            f"{_SCAN_PROCESS_LOCK_PATH.name}.{os.getpid()}.{uuid.uuid4().hex}.reserve"
        )
        try:
            temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            try:
                # A hard link publishes the fully-written reservation atomically
                # and fails if another API process won the race.
                os.link(temp, _SCAN_PROCESS_LOCK_PATH)
                return payload
            except FileExistsError:
                continue
        finally:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
    active = _active_scan_process_lock()
    pid = active.get("pid") if active else "unknown"
    raise HTTPException(status_code=409, detail=f"A scan or AI review is already running (PID {pid})")


def _terminate_scan_pid(pid: int, process_start_token: str | None) -> None:
    current_token = _process_start_token(pid)
    if current_token is None or (process_start_token and current_token != process_start_token):
        raise ProcessLookupError(f"Scan process {pid} is no longer running")
    if os.name == "nt":
        import ctypes

        process_terminate = 0x0001
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        kernel32.TerminateProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(process_terminate, False, pid)
        if not handle:
            raise OSError(ctypes.get_last_error(), f"Could not open scan process {pid}")
        try:
            if not kernel32.TerminateProcess(handle, 1):
                raise OSError(ctypes.get_last_error(), f"Could not terminate scan process {pid}")
        finally:
            kernel32.CloseHandle(handle)
        return
    import signal

    os.kill(pid, signal.SIGTERM)


def _read_log_tail(path: Path, n: int = 50) -> list[str]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return [_ANSI_RE.sub("", line).replace("\x00", "") for line in lines[-n:]]
    except Exception:  # noqa: BLE001
        return []


def _latest_run_date() -> str | None:
    dates = _list_run_dates()
    return dates[0] if dates else None


def _clear_api_data_caches() -> None:
    for fn in (_load_candidates, _load_excluded, _load_stages, _load_ai, _load_groups, _load_returns):
        try:
            fn.cache_clear()
        except Exception:  # noqa: BLE001
            pass


def _validate_cli_import() -> None:
    cmd = _scout_cli_cmd(["--help"])
    # Avoid Typer's rich help path here; importing the module is enough to catch
    # missing package/dependency/bootstrap problems before a scan starts.
    python = cmd[0]
    proc = subprocess.run(
        [python, "-c", "import stock_scout.cli"],
        cwd=str(PROJECT_ROOT),
        env=_scout_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "stock_scout import failed")[-1200:]
        raise HTTPException(status_code=500, detail=detail)


def _preflight_scan(args: list[str], *, no_ai: bool, provider: str | None) -> None:
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=400, detail="config/config.yaml is missing. Copy config/config.example.yaml to config/config.yaml first.")
    if args and args[0] == "smoke":
        smoke_path = PROJECT_ROOT / "config" / "smoke_universe.json"
        if not smoke_path.exists():
            raise HTTPException(status_code=400, detail="config/smoke_universe.json is missing")
    if provider:
        valid = {"default", "none", "claude", "openai", "mistral", "groq", "ollama"}
        if provider not in valid:
            raise HTTPException(status_code=400, detail=f"provider must be one of {sorted(valid)}")
    if not no_ai:
        from stock_scout.config.loader import load_config, load_env

        settings = load_config(CONFIG_PATH)
        effective = provider if provider and provider not in {"default", "none"} else settings.ai_ranker.provider
        if provider == "none" or effective == "none":
            return
        key_for = {
            "claude": "ANTHROPIC_API_KEY",
            "openai": "OPENAI_API_KEY",
            "mistral": "MISTRAL_API_KEY",
            "groq": "GROQ_API_KEY",
        }
        key = key_for.get(str(effective))
        env = load_env()
        if key and not getattr(env, key, ""):
            raise HTTPException(status_code=400, detail=f"{key} is missing for AI provider '{effective}'. Turn AI off or set the key in Settings.")
    _validate_cli_import()


# ---------------------------------------------------------------------------
# Stooq archive re-import, driven from Settings
# ---------------------------------------------------------------------------

_archive_state: dict = {
    "running": False,
    "status": "idle",
    "step": None,
    "started_at": None,
    "completed_at": None,
    "duration_s": None,
    "exit_code": None,
    "last_error": None,
    "result": None,
    "log_tail": [],
}
_archive_lock = threading.Lock()
_ARCHIVE_LOG_PATH = PROJECT_ROOT / "logs" / "ui_archive_import.log"
_ARCHIVE_RESULT_PATH = PROJECT_ROOT / "logs" / "ui_archive_import.result.json"


def _run_archive_import_background(args: list[str]) -> None:
    """Run the rebuild as a subprocess so this process never holds the store.

    The rebuild replaces market.duckdb outright. Doing it in-process would mean
    swapping a file this API might open mid-request; a child process keeps the
    handle lifetime entirely outside us.
    """
    started = time.monotonic()
    with _archive_lock:
        _archive_state.update(
            running=True, status="running", step="Starting", exit_code=None,
            last_error=None, result=None, completed_at=None, duration_s=None,
            started_at=datetime.now().isoformat(timespec="seconds"), log_tail=[],
        )
    _ARCHIVE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    exit_code = -1
    try:
        with open(_ARCHIVE_LOG_PATH, "w", encoding="utf-8") as logfile:
            proc = subprocess.Popen(
                _scout_cli_cmd(args),
                stdout=logfile,
                stderr=subprocess.STDOUT,
                cwd=str(PROJECT_ROOT),
                env=_scout_env(),
            )
            while proc.poll() is None:
                time.sleep(1.0)
                tail = _tail_lines(_ARCHIVE_LOG_PATH, 40)
                with _archive_lock:
                    _archive_state["log_tail"] = tail
                    if tail:
                        _archive_state["step"] = _ANSI_RE.sub("", tail[-1]).strip()[:120]
            exit_code = int(proc.returncode or 0)
    except Exception as e:  # noqa: BLE001 - reported through state, never raised here
        with _archive_lock:
            _archive_state["last_error"] = repr(e)
    finally:
        tail = _tail_lines(_ARCHIVE_LOG_PATH, 60)
        result = None
        if exit_code == 0:
            # Read the summary the CLI wrote, rather than scraping stdout: rich
            # wraps long values at the terminal width, which splits a path
            # mid-string and leaves the printed JSON unparseable.
            try:
                result = json.loads(_ARCHIVE_RESULT_PATH.read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001 - summary is a nicety, not the outcome
                log.debug("api.archive_import.summary_unreadable error=%r", e)
        with _archive_lock:
            _archive_state.update(
                running=False,
                status="completed" if exit_code == 0 else "failed",
                step="Done" if exit_code == 0 else "Failed",
                exit_code=exit_code,
                completed_at=datetime.now().isoformat(timespec="seconds"),
                duration_s=round(time.monotonic() - started, 1),
                result=result,
                log_tail=tail,
            )
        _remove_scan_process_lock(expected_pid=os.getpid())


def _tail_lines(path: Path, count: int) -> list[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return [ln.rstrip("\n") for ln in fh.readlines()[-count:]]
    except OSError:
        return []


@app.get("/api/marketdata/archive")
def get_archive_status() -> dict:
    """Where the Stooq archive stands relative to the store."""
    from stock_scout.data.market_store import market_store_path
    from stock_scout.data.stooq_archive import archive_state

    settings = _api_settings()
    root = Path(settings.marketdata.stooq_archive_dir)
    if not root.is_absolute():
        root = settings.project_root / root
    probe = archive_state(root)
    archive_max = probe.get("archive_max_date")

    store_max = None
    imported = None
    try:
        from stock_scout.data.market_store import MarketDataStore

        # Read-only with a short timeout: this is a status poll, so it must not
        # queue behind a writer (a running rebuild holds the store) or block the
        # UI for the default 60s lock wait.
        store = MarketDataStore.from_settings(
            settings, read_only=True, lock_timeout_seconds=5.0
        )
        try:
            store_max = store.latest_bar_date_overall()
            imported = store.archive_import_state()
        finally:
            store.close()
    except Exception as e:  # noqa: BLE001 - status must never 500
        log.warning("api.archive_status_store_failed error=%r", e)

    free_gb = None
    try:
        free_gb = round(shutil.disk_usage(market_store_path(settings).parent).free / 1e9, 1)
    except Exception as e:  # noqa: BLE001
        log.debug("api.archive_status_disk_failed error=%r", e)

    with _archive_lock:
        job = dict(_archive_state)
    return {
        "archive_dir": str(root),
        "exists": probe.get("exists", False),
        "files": probe.get("us_files", 0),
        "archive_max_date": archive_max.isoformat() if archive_max else None,
        "store_max_date": store_max.isoformat() if store_max else None,
        "newer_than_store": bool(archive_max and (store_max is None or archive_max > store_max)),
        "last_import": imported,
        "free_disk_gb": free_gb,
        "job": job,
    }


@app.post("/api/marketdata/archive/import")
def start_archive_import() -> dict:
    """Re-import the archive and swap in a rebuilt store.

    Takes the same on-disk lock a scan does, so the two can never overlap — a
    scan writing to a store that is about to be replaced would lose its work.
    """
    settings = _api_settings()
    root = Path(settings.marketdata.stooq_archive_dir)
    if not root.is_absolute():
        root = settings.project_root / root
    if not root.exists():
        raise HTTPException(status_code=400, detail=f"Stooq archive not found at {root}")

    with _archive_lock:
        if _archive_state["running"]:
            raise HTTPException(status_code=409, detail="An archive import is already running")

    args = ["marketdata", "rebuild-from-archive"]
    # Drop any previous run's summary so a failure cannot report stale success.
    try:
        _ARCHIVE_RESULT_PATH.unlink(missing_ok=True)
    except OSError as e:
        log.debug("api.archive_import.stale_summary_unlink_failed error=%r", e)
    _reserve_scan_process_lock(args, "archive-import")
    try:
        threading.Thread(
            target=_run_archive_import_background, args=(args,), daemon=True
        ).start()
    except Exception:
        _remove_scan_process_lock(expected_pid=os.getpid())
        raise
    return {"ok": True, "command": " ".join(args)}


class BundleImportRequest(BaseModel):
    # Optional: a file or folder to read instead of the configured bundle dirs.
    # Typed rather than uploaded because the file is already on this machine —
    # the user downloads it from Stooq, which gates bulk files behind a CAPTCHA
    # and so cannot be automated.
    path: str | None = None
    skip_imported: bool = True


@app.post("/api/marketdata/bundle/import")
def import_bundle(req: BundleImportRequest | None = None) -> dict:
    """Import Stooq daily bundles — one day, every US symbol, one file.

    Synchronous on purpose: the measured import of two bundles was 3.96s, so a
    background job with polling would be more machinery than the work.

    Whether a file is a US daily bundle is decided by reading it, never by its
    name — Stooq's world and intraday bundles share the naming shape, and one
    file turned out to hold all three feeds at once.
    """
    from stock_scout.data.stooq_archive import import_daily_bundles

    settings = _api_settings()
    req = req or BundleImportRequest()

    paths: list[Path] = []
    if req.path and req.path.strip():
        candidate = Path(req.path.strip().strip('"'))
        if not candidate.is_absolute():
            candidate = settings.project_root / candidate
        if not candidate.exists():
            raise HTTPException(status_code=400, detail=f"Not found: {candidate}")
        paths = [candidate]
    else:
        for d in settings.marketdata.stooq_bundle_dirs or []:
            p = Path(d)
            paths.append(p if p.is_absolute() else settings.project_root / p)
        paths = [p for p in paths if p.exists()]
        if not paths:
            raise HTTPException(
                status_code=400,
                detail="No configured bundle folder exists. Give a path to the downloaded file.",
            )

    if _active_scan_process_lock() is not None:
        raise HTTPException(
            status_code=409,
            detail="A scan or import is running; the store is locked. Try again when it finishes.",
        )
    try:
        return import_daily_bundles(settings, paths, skip_imported=req.skip_imported)
    except Exception as e:  # noqa: BLE001 - surfaced to the UI, not swallowed
        log.warning("api.bundle_import_failed error=%r", e)
        raise HTTPException(status_code=500, detail=str(e)) from e


def _run_scan_background(args: list[str], mode: str) -> None:
    global _scan_process
    log_path = PROJECT_ROOT / "logs" / "ui_scan.log"
    log_path.parent.mkdir(exist_ok=True)
    started = time.monotonic()
    child_pid: int | None = None
    with _scan_lock:
        _scan_state["running"] = True
        _scan_state["status"] = "running"
        _scan_state["mode"] = mode
        _scan_state["pid"] = None
        _scan_state["started_at"] = datetime.now().isoformat(timespec="seconds")
        _scan_state["completed_at"] = None
        _scan_state["duration_s"] = None
        _scan_state["command"] = " ".join(args)
        _scan_state["exit_code"] = None
        _scan_state["last_error"] = None
        _scan_state["latest_run"] = _latest_run_date()
        _scan_state["log_tail"] = []

    cmd = _scout_cli_cmd(args)
    try:
        with open(log_path, "w", encoding="utf-8") as logfile:
            proc = subprocess.Popen(
                cmd,
                stdout=logfile,
                stderr=subprocess.STDOUT,
                cwd=str(PROJECT_ROOT),
                env=_scout_env(),
            )
            with _scan_lock:
                _scan_process = proc
                _scan_state["pid"] = proc.pid
            child_pid = proc.pid
            try:
                child_token = None
                for _attempt in range(20):
                    child_token = _process_start_token(proc.pid)
                    if child_token is not None:
                        break
                    if proc.poll() is not None:
                        break
                    time.sleep(0.01)
                if child_token is None:
                    raise RuntimeError(f"Could not identify scan process {proc.pid}")
                reservation = _read_scan_process_lock()
                if int((reservation or {}).get("pid") or 0) != os.getpid():
                    raise RuntimeError("Scan launcher reservation was lost before process start")
                _write_scan_process_lock(
                    {
                        "version": 1,
                        "kind": "scan",
                        "pid": proc.pid,
                        "process_start_token": child_token,
                        "mode": mode,
                        "command": " ".join(args),
                        "started_at": _scan_state["started_at"],
                    }
                )
            except Exception:
                proc.terminate()
                proc.wait(timeout=10)
                raise
            ret = proc.wait()
            with _scan_lock:
                _scan_state["exit_code"] = ret
                if _scan_state.get("status") == "cancelling":
                    _scan_state["status"] = "cancelled"
                else:
                    _scan_state["status"] = "completed" if ret == 0 else "failed"
                _scan_state["running"] = False
                _scan_state["completed_at"] = datetime.now().isoformat(timespec="seconds")
                _scan_state["duration_s"] = round(time.monotonic() - started, 2)
    except Exception as e:  # noqa: BLE001
        with _scan_lock:
            _scan_state["exit_code"] = -1
            _scan_state["status"] = "failed"
            _scan_state["running"] = False
            _scan_state["completed_at"] = datetime.now().isoformat(timespec="seconds")
            _scan_state["duration_s"] = round(time.monotonic() - started, 2)
            _scan_state["last_error"] = f"launcher error: {e}"
            _scan_state["log_tail"] = [f"launcher error: {e}"]
    finally:
        tail = _read_log_tail(log_path, 100)
        if _scan_state.get("exit_code") == 0:
            _clear_api_data_caches()
        with _scan_lock:
            _scan_state["running"] = False
            _scan_state["completed_at"] = datetime.now().isoformat(timespec="seconds")
            _scan_state["duration_s"] = round(time.monotonic() - started, 2)
            _scan_state["latest_run"] = _latest_run_date()
            _scan_state["log_tail"] = tail
            if _scan_state.get("status") == "failed" and not _scan_state.get("last_error"):
                _scan_state["last_error"] = next((line for line in reversed(tail) if line.strip()), "scan failed")
            _scan_process = None
        if child_pid is not None:
            _remove_scan_process_lock(expected_pid=child_pid)
        # Also clears the launcher reservation if Popen failed before ownership
        # could be transferred to the child process.
        _remove_scan_process_lock(expected_pid=os.getpid())


def _start_scan_job(args: list[str], mode: str, request_payload: dict) -> dict:
    global _last_scan_request
    with _scan_lock:
        if _scan_state["running"]:
            raise HTTPException(status_code=409, detail="A scan or AI review is already running")
        _reserve_scan_process_lock(args, mode)
        # Reserve the launcher synchronously. Previously the background thread
        # set this flag, leaving a short window where two start/retry requests
        # could both pass the guard and write to the same DuckDB store.
        _scan_state["running"] = True
        _scan_state["status"] = "starting"
        _scan_state["mode"] = mode
        _last_scan_request = request_payload
    try:
        threading.Thread(target=_run_scan_background, args=(args, mode), daemon=True).start()
    except Exception:
        with _scan_lock:
            _scan_state["running"] = False
            _scan_state["status"] = "failed"
        _remove_scan_process_lock(expected_pid=os.getpid())
        raise
    time.sleep(0.3)
    return {"ok": True, "command": " ".join(args)}


class ScanRequest(BaseModel):
    mode: str = "smoke"  # "smoke" | "run"
    no_ai: bool = True
    provider: str | None = None  # ai provider override


@app.post("/api/scan/start")
def scan_start(req: ScanRequest) -> dict:
    mode = (req.mode or "smoke").lower()
    if mode not in {"smoke", "run"}:
        raise HTTPException(status_code=400, detail="mode must be smoke or run")
    provider = (req.provider or "").strip() or None
    args = [mode]
    if req.no_ai:
        args.append("--no-ai")
    if provider:
        args += ["--provider", provider]
    _preflight_scan(args, no_ai=req.no_ai, provider=provider)
    return _start_scan_job(args, mode, {"type": "scan", "mode": mode, "no_ai": req.no_ai, "provider": provider})


class AIReviewRequest(BaseModel):
    date: str = "latest"
    provider: str | None = "groq"
    model: str | None = None
    top_n: int | None = 15
    ai_mode: str = "fast"


@app.post("/api/ai/review/start")
def ai_review_start(req: AIReviewRequest) -> dict:
    mode = (req.ai_mode or "fast").lower()
    if mode not in {"fast", "deep"}:
        raise HTTPException(status_code=400, detail="ai_mode must be fast or deep")
    args = ["report", "rerank", req.date or "latest", "--ai-mode", mode]
    provider = (req.provider or "").strip()
    if provider and provider not in {"default", "none"}:
        args += ["--provider", provider]
    if req.model:
        args += ["--model", req.model]
    if req.top_n is not None:
        args += ["--top-n", str(max(1, min(req.top_n, 200)))]
    _validate_cli_import()
    return _start_scan_job(
        args,
        "ai_review",
        {"type": "ai_review", "date": req.date, "provider": req.provider, "top_n": req.top_n, "ai_mode": mode, "model": req.model},
    )


@app.post("/api/scan/cancel")
def scan_cancel() -> dict:
    with _scan_lock:
        proc = _scan_process
        if proc is not None and _scan_state["running"]:
            _scan_state["status"] = "cancelling"
    if proc is not None:
        try:
            proc.terminate()
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"Could not cancel scan: {e}") from e

    active = _active_scan_process_lock()
    if active is None:
        return {"ok": False, "detail": "No scan is running"}
    if active.get("kind") != "scan":
        return {"ok": False, "detail": "Scan is still starting; try cancel again in a moment"}
    pid = int(active.get("pid") or 0)
    try:
        _terminate_scan_pid(pid, active.get("process_start_token"))
        return {"ok": True, "pid": pid, "inherited": True}
    except ProcessLookupError:
        _remove_scan_process_lock(expected_pid=pid)
        return {"ok": False, "detail": "Scan already stopped"}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Could not cancel scan: {e}") from e


@app.post("/api/scan/retry")
def scan_retry() -> dict:
    active = _active_scan_process_lock()
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A scan or AI review is already running (PID {active.get('pid')})",
        )
    with _scan_lock:
        if _scan_state["running"]:
            raise HTTPException(status_code=409, detail="A scan or AI review is already running")
        payload = dict(_last_scan_request or {})
    if payload.get("type") == "ai_review":
        return ai_review_start(
            AIReviewRequest(
                date=payload.get("date") or "latest",
                provider=payload.get("provider") or "groq",
                model=payload.get("model"),
                top_n=payload.get("top_n") or 15,
                ai_mode=payload.get("ai_mode") or "fast",
            )
        )
    if payload.get("type") == "scan":
        return scan_start(
            ScanRequest(
                mode=payload.get("mode") or "smoke",
                no_ai=bool(payload.get("no_ai", True)),
                provider=payload.get("provider"),
            )
        )
    raise HTTPException(status_code=400, detail="No previous scan request to retry")


@app.get("/api/scan/status")
def scan_status() -> dict:
    with _scan_lock:
        state = dict(_scan_state)
    active = _active_scan_process_lock()
    if active is not None and not state["running"]:
        state.update(
            {
                "running": True,
                "status": "starting" if active.get("kind") == "launcher" else "running",
                "mode": active.get("mode"),
                "pid": active.get("pid"),
                "started_at": active.get("started_at"),
                "command": active.get("command"),
                "completed_at": None,
                "duration_s": None,
                "exit_code": None,
                "last_error": None,
                "inherited": True,
            }
        )
    else:
        state["inherited"] = False
    state["latest_run"] = state.get("latest_run") or _latest_run_date()
    if not state["running"]:
        # Pull latest tail even after completion
        state["log_tail"] = _read_log_tail(PROJECT_ROOT / "logs" / "ui_scan.log", 80)
    else:
        state["log_tail"] = _read_log_tail(PROJECT_ROOT / "logs" / "ui_scan.log", 30)
    return state
