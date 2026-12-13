/**
 * Field registry for the visual screener (filter builder + column chooser).
 *
 * A curated, grouped subset of `CandidateRow` — the fields that are actually
 * useful to screen/sort on, with display metadata. Kept pure (no React) so the
 * builder, column chooser and CSV export can all share it.
 */

import type { CandidateRow } from "@/lib/types";

export type FieldType = "number" | "enum" | "bool";

export type FieldDef = {
  key: keyof CandidateRow & string;
  label: string;
  type: FieldType;
  group: string;
  /** Display hint for number formatting in the column chooser / CSV. */
  format?: "price" | "pct" | "score" | "dollarVol" | "int" | "ratio" | "raw";
  /** Static options for enum fields; dynamic ones (sector/industry/setup) are
   *  merged from the live data at render time. */
  options?: string[];
  /** Short help shown as a tooltip. */
  hint?: string;
};

export const FIELD_GROUPS = [
  "Core",
  "Trade readiness",
  "Relative strength",
  "Setup & base quality",
  "Volume & demand",
  "Momentum & volatility",
  "Stage analysis",
  "Float & ownership",
  "Classification",
] as const;

export const FIELDS: FieldDef[] = [
  // ---- Core ---------------------------------------------------------------
  { key: "score", label: "Score", type: "number", group: "Core", format: "score", hint: "Composite setup score" },
  { key: "price", label: "Price", type: "number", group: "Core", format: "price" },
  { key: "distance_to_52w_high_pct", label: "Δ 52w high %", type: "number", group: "Core", format: "pct", hint: "Distance from the 52-week high" },
  { key: "avg_dollar_volume_50d", label: "$ Volume (50d)", type: "number", group: "Core", format: "dollarVol" },
  { key: "focus_score", label: "Focus score", type: "number", group: "Core", format: "score" },

  // ---- Trade readiness ---------------------------------------------------
  // Every value below is a flat, read-only projection of the nested
  // `trade_plan`.  They make the plan filterable without letting a screen
  // recreate readiness from legacy trigger/invalidation fields.
  { key: "trade_status", label: "Trade status", type: "enum", group: "Trade readiness", options: ["entry_ready", "trigger_pending", "wait_for_retest", "not_tradeable", "insufficient_data"] },
  { key: "trigger_state", label: "Trigger state", type: "enum", group: "Trade readiness", options: ["pending", "fresh", "extended", "unavailable"] },
  { key: "entry_risk_pct", label: "Structural risk %", type: "number", group: "Trade readiness", format: "pct", hint: "Risk from the entry reference to the detector's structural invalidation; it is not a substituted stop." },
  { key: "extension_atr", label: "Extension (ATR)", type: "number", group: "Trade readiness", format: "ratio", hint: "Distance above the trigger in ATR once price has crossed it." },
  { key: "distance_to_trigger_pct", label: "Distance to trigger %", type: "number", group: "Trade readiness", format: "pct", hint: "Negative means price remains below trigger; positive means it is above." },
  { key: "distance_to_trigger_atr", label: "Distance to trigger (ATR)", type: "number", group: "Trade readiness", format: "ratio", hint: "Signed price-to-trigger distance in ATR; available before and after the trigger." },

  // ---- Relative strength --------------------------------------------------
  { key: "rs_rating", label: "RS rating (1-99)", type: "number", group: "Relative strength", format: "int", hint: "IBD-style universe percentile" },
  { key: "rs_score_weighted", label: "RS weighted", type: "number", group: "Relative strength", format: "pct", hint: "Weighted multi-timeframe RS vs benchmark" },
  { key: "rs_score_6m", label: "RS 6m", type: "number", group: "Relative strength", format: "pct" },
  { key: "rs_score_3m", label: "RS 3m", type: "number", group: "Relative strength", format: "pct" },
  { key: "mansfield_rs", label: "Mansfield RS", type: "number", group: "Relative strength", format: "ratio" },
  { key: "rs_line_52w_distance_pct", label: "RS-line Δ 52w %", type: "number", group: "Relative strength", format: "pct" },
  { key: "rs_line_at_52w_high", label: "RS-line at 52w high", type: "bool", group: "Relative strength" },
  { key: "rs_new_high_before_price", label: "RS new high before price", type: "bool", group: "Relative strength", hint: "RS line at new high while price isn't (blue dot)" },
  { key: "rs_turning_up", label: "RS turning up", type: "bool", group: "Relative strength" },

  // ---- Setup & base quality ----------------------------------------------
  { key: "base_quality_score", label: "Base quality", type: "number", group: "Setup & base quality", format: "score" },
  { key: "base_length_bars", label: "Base length (bars)", type: "number", group: "Setup & base quality", format: "int" },
  { key: "base_depth_pct", label: "Base depth %", type: "number", group: "Setup & base quality", format: "pct" },
  { key: "sma_compression_pct", label: "SMA compression %", type: "number", group: "Setup & base quality", format: "pct" },
  { key: "accumulation_score", label: "Accumulation score", type: "number", group: "Setup & base quality", format: "score" },
  { key: "institutional_footprint_score", label: "Inst. footprint", type: "number", group: "Setup & base quality", format: "score" },
  { key: "base_age_weeks", label: "Base age (weeks)", type: "number", group: "Setup & base quality", format: "int" },
  { key: "weekly_base_length_bars", label: "Weekly base (bars)", type: "number", group: "Setup & base quality", format: "int", hint: "Detected weekly base length; not the age of the whole trend." },
  { key: "weekly_30w_slope_pct", label: "30W slope %", type: "number", group: "Setup & base quality", format: "pct" },
  { key: "launch_30w_slope_state", label: "30W direction", type: "enum", group: "Setup & base quality", options: ["flat", "upward", "downward", "unknown"] },
  { key: "crash_base_score", label: "Crash-base score", type: "number", group: "Setup & base quality", format: "score" },
  { key: "ema_stack_phase", label: "EMA stack phase", type: "enum", group: "Setup & base quality", hint: "EMA Stack Launch phase (Oliver Kell-style)" },
  { key: "rwb_squeeze_phase", label: "RWB squeeze phase", type: "enum", group: "Setup & base quality" },
  { key: "long_base_phase", label: "Long-base phase", type: "enum", group: "Setup & base quality" },
  { key: "special_alert_level", label: "Special alert", type: "enum", group: "Setup & base quality" },
  { key: "trendline_breakout_5y", label: "5y trendline breakout", type: "bool", group: "Setup & base quality" },

  // ---- Volume & demand ----------------------------------------------------
  { key: "up_down_vol_ratio_50d", label: "Up/Down vol (50d)", type: "number", group: "Volume & demand", format: "ratio" },
  { key: "demand_supply_ratio", label: "Demand/Supply", type: "number", group: "Volume & demand", format: "ratio" },
  { key: "support_volume_events", label: "Support vol events", type: "number", group: "Volume & demand", format: "int" },
  { key: "volume_ratio_50d", label: "Volume ratio 50d", type: "number", group: "Volume & demand", format: "ratio" },
  { key: "pocket_pivot", label: "Pocket pivot", type: "bool", group: "Volume & demand" },
  { key: "dryup_after_accumulation", label: "Dry-up after accum.", type: "bool", group: "Volume & demand" },
  { key: "weekly_breakout_rvol", label: "Weekly breakout RVOL", type: "number", group: "Volume & demand", format: "ratio", hint: "Weekly breakout volume vs average" },
  { key: "daily_rvol_headsup", label: "Daily RVOL heads-up", type: "bool", group: "Volume & demand" },

  // ---- Momentum & volatility ---------------------------------------------
  { key: "adr_pct", label: "ADR % (20d)", type: "number", group: "Momentum & volatility", format: "pct", hint: "Average daily range % — volatility (Qullamaggie/Minervini)" },
  { key: "ret_1d_pct", label: "Return 1d %", type: "number", group: "Momentum & volatility", format: "pct", hint: "1-day price return (episodic pivot / gap)" },
  { key: "ret_1m_pct", label: "Return 1m %", type: "number", group: "Momentum & volatility", format: "pct", hint: "Raw price return over ~1 month" },
  { key: "ret_3m_pct", label: "Return 3m %", type: "number", group: "Momentum & volatility", format: "pct", hint: "Raw price return over ~3 months" },
  { key: "ret_6m_pct", label: "Return 6m %", type: "number", group: "Momentum & volatility", format: "pct", hint: "Raw price return over ~6 months" },
  { key: "rvol_today", label: "RVOL (today)", type: "number", group: "Momentum & volatility", format: "ratio", hint: "Latest volume / 50d average volume" },

  // ---- Stage analysis -----------------------------------------------------
  { key: "weinstein_stage", label: "Weinstein stage", type: "number", group: "Stage analysis", format: "int" },
  { key: "weinstein_substage", label: "Weinstein substage", type: "enum", group: "Stage analysis", options: ["1A_early_base", "1B_mature_base", "1C_pre_breakout", "2A_fresh_breakout", "2B_healthy_advance", "2C_extended_advance", "3A_early_distribution", "3B_confirmed_distribution", "4A_fresh_breakdown", "4B_decline", "4C_weak_rally"] },
  { key: "weinstein_stage_quality_score", label: "Stage fit (not a ranking)", type: "number", group: "Stage analysis", format: "score", hint: "Confidence in the stage classification, not desirability — anti-correlated with the outcome in five of seven substages on 2016+ held-out dates" },
  { key: "weinstein_stage_origin", label: "Stage origin", type: "enum", group: "Stage analysis", options: ["from_decline", "from_advance", "ambiguous"] },
  { key: "weinstein_ext_pct", label: "vs 30w SMA %", type: "number", group: "Stage analysis", format: "pct" },
  { key: "weinstein_range_104w_pos", label: "104w range pos", type: "number", group: "Stage analysis", format: "ratio" },
  { key: "weinstein_range_156w_pos", label: "156w range pos", type: "number", group: "Stage analysis", format: "ratio" },
  { key: "weinstein_range_260w_pos", label: "260w range pos", type: "number", group: "Stage analysis", format: "ratio" },
  { key: "weinstein_resistance_zone_high", label: "Stage resistance", type: "number", group: "Stage analysis", format: "price" },
  { key: "weinstein_support_zone_low", label: "Stage support", type: "number", group: "Stage analysis", format: "price" },
  { key: "long_term_context", label: "Long-term context", type: "enum", group: "Stage analysis", options: ["secular_recovery", "mature_advance", "ambiguous"] },
  { key: "secular_recovery_score", label: "Recovery score", type: "number", group: "Stage analysis", format: "score" },
  { key: "near_secular_resistance", label: "Near secular resistance", type: "bool", group: "Stage analysis" },
  { key: "long_term_drawdown_pct", label: "Long-term drawdown %", type: "number", group: "Stage analysis", format: "pct" },

  // ---- Float & ownership --------------------------------------------------
  { key: "float_shares", label: "Float (shares)", type: "number", group: "Float & ownership", format: "int" },
  { key: "short_pct_float", label: "Short % float", type: "number", group: "Float & ownership", format: "pct" },
  { key: "insider_buying", label: "Insider buying", type: "bool", group: "Float & ownership" },

  // ---- Classification -----------------------------------------------------
  { key: "actionability", label: "Actionability", type: "enum", group: "Classification", options: ["actionable_now", "near_actionable", "forming", "watch", "extended_too_late", "excluded", "not_valid", "stage_only"] },
  { key: "primary_setup", label: "Setup", type: "enum", group: "Classification" },
  { key: "sector", label: "Sector", type: "enum", group: "Classification" },
  { key: "industry", label: "Industry", type: "enum", group: "Classification" },
  { key: "data_status", label: "Data status", type: "enum", group: "Classification", options: ["OK", "STALE", "PARTIAL", "REPAIRED"] },
];

export const FIELD_BY_KEY: Record<string, FieldDef> = Object.fromEntries(
  FIELDS.map((f) => [f.key, f])
);

/** Operators offered per field type in the builder UI. */
export const OPS_BY_TYPE: Record<FieldType, { op: string; label: string }[]> = {
  number: [
    { op: "between", label: "between" },
    { op: "gte", label: "≥" },
    { op: "lte", label: "≤" },
    { op: "gt", label: ">" },
    { op: "lt", label: "<" },
    { op: "eq", label: "=" },
    { op: "neq", label: "≠" },
    { op: "is_set", label: "is set" },
    { op: "is_unset", label: "is empty" },
  ],
  enum: [
    { op: "in", label: "is any of" },
    { op: "not_in", label: "is none of" },
    { op: "is_set", label: "is set" },
    { op: "is_unset", label: "is empty" },
  ],
  bool: [
    { op: "is_true", label: "is true" },
    { op: "is_false", label: "is false" },
  ],
};

/** Collect distinct string values for an enum field from the live rows so
 *  sector/industry/setup dropdowns reflect what's actually in the run. */
export function dynamicOptions(rows: CandidateRow[], key: string): string[] {
  const set = new Set<string>();
  for (const r of rows) {
    const v = (r as Record<string, unknown>)[key];
    if (typeof v === "string" && v) set.add(v);
  }
  return Array.from(set).sort();
}
