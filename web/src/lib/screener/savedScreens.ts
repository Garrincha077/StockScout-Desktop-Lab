"use client";

import { useCallback, useSyncExternalStore } from "react";
import type { FilterGroup } from "@/lib/screener/filters";
import { WEEKLY_BASE_REVIEW_FILTER } from "../weeklyBaseReview.ts";
import { validFilterGroup } from "../localConditions.ts";

const KEY = "scout:screens:v1";
const EVENT = "scout:screens";

export type SortRule = { id: string; desc: boolean };

export type SavedScreenBucket = "actionable_now" | "near_actionable" | "forming" | "watch" | "all";

export type SavedScreen = {
  id: string;
  name: string;
  filter: FilterGroup;
  columns: string[]; // visible column keys (empty = default set)
  sorting: SortRule[];
  smartSort?: boolean;
  bucket?: SavedScreenBucket;
  setupFilter?: string;
  readinessLane?: "all" | "entry_ready" | "trigger_pending" | "wait_for_retest" | "not_tradeable" | "insufficient_data";
  riskMode?: "hide" | "all" | "only";
  builtin?: boolean;
  /** Chip-bar grouping for built-ins: "Strategy" (trader presets) vs "Screens". */
  group?: string;
};

const EMPTY: SavedScreen[] = [];
let cache: SavedScreen[] = EMPTY;
let cacheRaw: string | null = null;
let combinedCache: SavedScreen[] = [];

function c(id: string, field: string, op: string, extra: Record<string, unknown> = {}) {
  return { id, field, op, ...extra };
}

function g(id: string, logic: "ALL" | "ANY", conditions: Record<string, unknown>[] = [], groups: FilterGroup[] = []): FilterGroup {
  return { id, logic, conditions, groups } as FilterGroup;
}

function isSortRule(entry: unknown): entry is SortRule {
  const e = entry as { id?: unknown; desc?: unknown };
  return typeof e?.id === "string" && typeof e?.desc === "boolean";
}

const CORE_COLUMNS = [
  "ticker",
  "primary_setup",
  "score",
  "price",
  "distance_to_52w_high_pct",
  "rs_rating",
  "rs_score_6m",
  "avg_dollar_volume_50d",
  "signals",
  "spark",
  "status",
];

export const BUILTIN_SCREENS: SavedScreen[] = [
  {
    id: "builtin_weekly_base_review",
    name: "Weekly Base Review",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "weekly_base_length_bars", "base_age_weeks", "weekly_30w_slope_pct", "launch_30w_slope_state", "rs_turning_up", "rs_score_3m", "near_secular_resistance", "trade_status", "distance_to_trigger_pct"],
    sorting: [{ id: "focus_score", desc: true }, { id: "rs_rating", desc: true }],
    smartSort: false,
    filter: WEEKLY_BASE_REVIEW_FILTER,
  },
  {
    id: "builtin_tight_bases",
    name: "Actionable Tight Bases",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "base_quality_score", "base_depth_pct", "sma_compression_pct", "dryup_after_accumulation"],
    sorting: [{ id: "score", desc: true }, { id: "base_depth_pct", desc: false }],
    smartSort: true,
    filter: g("builtin_tight", "ALL", [
      c("tight_actionability", "actionability", "in", { values: ["actionable_now", "near_actionable", "forming"] }),
      c("tight_setup", "primary_setup", "in", { values: ["tight_breakout", "minervini", "glb", "long_base_launch"] }),
      c("tight_depth", "base_depth_pct", "lte", { value: 30 }),
    ]),
  },
  {
    id: "builtin_early_trend_rwb_strict",
    name: "Early Trend / RWB — Strict",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "trade_status", "entry_risk_pct", "distance_to_trigger_pct", "distance_to_trigger_atr", "extension_atr", "weekly_30w_slope_pct", "rwb_squeeze_phase", "ema_stack_phase"],
    sorting: [{ id: "score", desc: true }, { id: "distance_to_trigger_pct", desc: true }],
    smartSort: true,
    filter: g("early_trend_rwb_strict", "ALL", [
      c("strict_ready_state", "trade_status", "in", { values: ["entry_ready", "trigger_pending"] }),
      c("strict_risk", "entry_risk_pct", "lte", { value: 10 }),
      c("strict_trigger_distance", "distance_to_trigger_pct", "between", { min: -5, max: 1.5 }),
      c("strict_rs", "rs_rating", "gte", { value: 80 }),
      c("strict_30w", "weekly_30w_slope_pct", "gte", { value: 0 }),
    ], [
      g("strict_setup", "ANY", [
        c("strict_rwb_setup", "primary_setup", "in", { values: ["rwb_squeeze_thrust", "guppy"] }),
        c("strict_ema_setup", "primary_setup", "in", { values: ["ema_stack_launch", "ema_cross"] }),
        c("strict_long_base", "primary_setup", "in", { values: ["long_base_launch"] }),
        c("strict_rwb_phase", "rwb_squeeze_phase", "in", { values: ["thrusting", "trendline_breakout", "confirmed"] }),
        c("strict_ema_phase", "ema_stack_phase", "in", { values: ["early_ignition", "stack_thrust", "follow_through"] }),
      ]),
    ]),
  },
  {
    id: "builtin_early_trend_rwb_relaxed",
    name: "Early Trend / RWB — Relaxed",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "trade_status", "entry_risk_pct", "distance_to_trigger_pct", "distance_to_trigger_atr", "extension_atr", "rwb_squeeze_phase", "ema_stack_phase"],
    sorting: [{ id: "score", desc: true }, { id: "distance_to_trigger_pct", desc: true }],
    smartSort: true,
    filter: g("early_trend_rwb_relaxed", "ALL", [
      c("relaxed_ready_state", "trade_status", "in", { values: ["entry_ready", "trigger_pending"] }),
      c("relaxed_risk", "entry_risk_pct", "lte", { value: 10 }),
      c("relaxed_trigger_distance", "distance_to_trigger_pct", "between", { min: -10, max: 2.5 }),
      c("relaxed_rs", "rs_rating", "gte", { value: 70 }),
    ], [
      g("relaxed_setup", "ANY", [
        c("relaxed_rwb_setup", "primary_setup", "in", { values: ["rwb_squeeze_thrust", "guppy"] }),
        c("relaxed_ema_setup", "primary_setup", "in", { values: ["ema_stack_launch", "ema_cross"] }),
        c("relaxed_long_base", "primary_setup", "in", { values: ["long_base_launch"] }),
        c("relaxed_rwb_phase", "rwb_squeeze_phase", "in", { values: ["watch_squeeze", "thrusting", "trendline_breakout", "confirmed"] }),
        c("relaxed_ema_phase", "ema_stack_phase", "in", { values: ["coil_watch", "early_ignition", "stack_thrust", "follow_through"] }),
      ]),
    ]),
  },
  {
    id: "builtin_rs_leaders",
    name: "RS Leaders Near High",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_score_weighted", "rs_line_at_52w_high", "rs_new_high_before_price", "mansfield_rs"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "distance_to_52w_high_pct", desc: true }],
    smartSort: true,
    filter: g("builtin_rs", "ALL", [
      c("rs_rating", "rs_rating", "gte", { value: 90 }),
      c("rs_distance", "distance_to_52w_high_pct", "gte", { value: -12 }),
    ]),
  },
  {
    id: "builtin_launch_volume",
    name: "Launch/Volume",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "ema_stack_launch_score", "ema_stack_phase", "rwb_squeeze_score", "rwb_squeeze_phase", "demand_supply_ratio"],
    sorting: [{ id: "focus_score", desc: true }, { id: "avg_dollar_volume_50d", desc: true }],
    smartSort: true,
    filter: g("builtin_launch", "ALL", [], [
      g("launch_any", "ANY", [
        c("launch_setup", "primary_setup", "in", { values: ["ema_stack_launch", "rwb_squeeze_thrust", "long_base_launch"] }),
        c("launch_ema", "ema_stack_phase", "in", { values: ["early_ignition", "stack_thrust", "follow_through"] }),
        c("launch_rwb", "rwb_squeeze_phase", "in", { values: ["thrusting", "trendline_breakout", "confirmed"] }),
      ]),
    ]),
  },
  {
    id: "builtin_accumulation_watch",
    name: "Accumulation Watch",
    builtin: true,
    bucket: "watch",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "accumulation_score", "institutional_footprint_score", "base_quality_score", "support_volume_events", "up_down_vol_ratio_50d"],
    sorting: [{ id: "accumulation_score", desc: true }, { id: "rs_rating", desc: true }],
    smartSort: true,
    filter: g("builtin_accum", "ALL", [], [
      g("accum_any", "ANY", [
        c("accum_score", "accumulation_score", "gte", { value: 55 }),
        c("accum_footprint", "institutional_footprint_score", "gte", { value: 55 }),
        c("accum_long_base", "long_base_score", "gte", { value: 50 }),
      ]),
    ]),
  },
  {
    id: "builtin_stage1_recovery",
    name: "Stage 1 -> 2 Recovery",
    builtin: true,
    bucket: "watch",
    setupFilter: "all",
    columns: [
      ...CORE_COLUMNS,
      "secular_recovery_score",
      "weinstein_substage",
      "weinstein_ext_pct",
      "weinstein_resistance_zone_high",
      "weinstein_support_zone_low",
      "long_term_drawdown_pct",
      "mansfield_rs",
    ],
    sorting: [{ id: "secular_recovery_score", desc: true }, { id: "focus_score", desc: true }],
    smartSort: true,
    filter: g("builtin_stage1_recovery", "ALL", [
      c("recovery_stage", "weinstein_stage", "eq", { value: 1 }),
      c("recovery_substage", "weinstein_substage", "in", { values: ["1C_pre_breakout"] }),
      c("recovery_origin", "weinstein_stage_origin", "in", { values: ["from_decline"] }),
      c("recovery_context", "long_term_context", "in", { values: ["secular_recovery"] }),
      c("recovery_score", "secular_recovery_score", "gte", { value: 55 }),
    ]),
  },

  // ---- Strategy presets (named after well-known momentum traders) ---------
  // Criteria derived from each trader's published methodology and mapped onto
  // existing CandidateRow fields. The filter engine reads row[field] directly,
  // so presets may reference any row field (not only those in `fields.ts`).
  {
    id: "builtin_minervini_trend",
    name: "Minervini — Trend Template",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_score_weighted", "base_quality_score", "weinstein_stage", "weinstein_ext_pct"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "score", desc: true }],
    smartSort: true,
    filter: g("scr_minervini", "ALL", [
      c("mv_setup", "primary_setup", "in", { values: ["minervini"] }),
      c("mv_rs", "rs_rating", "gte", { value: 70 }),
      c("mv_dist", "distance_to_52w_high_pct", "gte", { value: -25 }),
    ]),
  },
  {
    id: "builtin_minervini_vcp",
    name: "Minervini — VCP",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "base_quality_score", "base_depth_pct", "sma_compression_pct", "dryup_after_accumulation"],
    sorting: [{ id: "base_quality_score", desc: true }, { id: "base_depth_pct", desc: false }],
    smartSort: true,
    filter: g("scr_vcp", "ALL", [
      c("vcp_rs", "rs_rating", "gte", { value: 80 }),
      c("vcp_dist", "distance_to_52w_high_pct", "gte", { value: -15 }),
      c("vcp_base", "base_quality_score", "gte", { value: 60 }),
    ]),
  },
  {
    id: "builtin_weinstein_stage2",
    name: "Weinstein — Stage 2 Breakout",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "weinstein_stage", "weinstein_substage", "weinstein_ext_pct", "mansfield_rs", "weinstein_stage_quality_score"],
    // Primary sort was `weinstein_stage_quality_score desc`. This screen keeps
    // 2A_fresh_breakout and 2B_healthy_advance, and inside 2B that field runs
    // −0.50 in sample and −0.18 held out against the outcome, so descending on
    // it was putting the worse names first. `rs_rating` leads instead: it is
    // the one factor in this project with held-out support, and it carries 0.30
    // of the ranking blend. Stage fit stays as a column, just not as an order.
    sorting: [{ id: "rs_rating", desc: true }, { id: "weinstein_ext_pct", desc: false }],
    smartSort: true,
    filter: g("scr_weinstein", "ALL", [
      c("ws_stage", "weinstein_stage", "eq", { value: 2 }),
      c("ws_sub", "weinstein_substage", "in", { values: ["2A_fresh_breakout", "2B_healthy_advance"] }),
      c("ws_mansfield", "mansfield_rs", "gt", { value: 0 }),
      c("ws_rvol", "weekly_breakout_rvol", "gte", { value: 1.4 }),
      c("ws_ext", "weinstein_ext_pct", "lte", { value: 15 }),
    ]),
  },
  {
    id: "builtin_stamatoudis_ema",
    name: "Stamatoudis — 10/20 EMA Momentum",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_score_3m", "base_depth_pct", "up_down_vol_ratio_50d"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "rs_score_3m", desc: true }],
    smartSort: true,
    filter: g("scr_stam", "ALL", [
      c("st_setup", "primary_setup", "in", { values: ["ema_cross", "tight_breakout"] }),
      c("st_rs3m", "rs_score_3m", "gt", { value: 0 }),
      c("st_liq", "avg_dollar_volume_50d", "gte", { value: 5000000 }),
    ]),
  },
  {
    id: "builtin_qullamaggie_momentum",
    name: "Qullamaggie — Momentum",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "adr_pct", "ret_3m_pct", "rs_score_weighted", "base_depth_pct"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "ret_3m_pct", desc: true }],
    smartSort: true,
    filter: g("scr_qm", "ALL", [
      c("qm_rs", "rs_rating", "gte", { value: 90 }),
      c("qm_dist", "distance_to_52w_high_pct", "gte", { value: -25 }),
      c("qm_liq", "avg_dollar_volume_50d", "gte", { value: 10000000 }),
      c("qm_adr", "adr_pct", "between", { min: 4, max: 20 }),
      c("qm_ret3m", "ret_3m_pct", "gte", { value: 30 }),
    ], [
      g("qm_any", "ANY", [
        c("qm_setup", "primary_setup", "in", { values: ["tight_breakout", "glb", "high_rs", "ema_cross"] }),
        c("qm_pp", "pocket_pivot", "is_true"),
      ]),
    ]),
  },
  {
    id: "builtin_kell_reclaim",
    name: "Oliver Kell — Reclaim / Launch",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_turning_up", "accumulation_score"],
    sorting: [{ id: "focus_score", desc: true }, { id: "rs_rating", desc: true }],
    smartSort: true,
    filter: g("scr_kell", "ALL", [
      c("kl_rs", "rs_rating", "gte", { value: 85 }),
    ], [
      g("kl_any", "ANY", [
        c("kl_emacross", "primary_setup", "in", { values: ["ema_cross"] }),
        c("kl_emastack", "ema_stack_phase", "in", { values: ["early_ignition", "stack_thrust", "follow_through"] }),
        c("kl_longbase", "long_base_phase", "in", { values: ["launching"] }),
        c("kl_rwb", "rwb_squeeze_phase", "in", { values: ["thrusting", "confirmed"] }),
      ]),
    ]),
  },
  {
    id: "builtin_kell_52w_highs",
    name: "Oliver Kell — 52w Highs",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_line_at_52w_high", "rs_new_high_before_price", "rs_score_weighted"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "distance_to_52w_high_pct", desc: true }],
    smartSort: true,
    filter: g("scr_kell52", "ALL", [
      c("k52_dist", "distance_to_52w_high_pct", "gte", { value: -5 }),
      c("k52_rsline", "rs_line_at_52w_high", "is_true"),
      c("k52_rs", "rs_rating", "gte", { value: 85 }),
    ]),
  },
  {
    id: "builtin_kell_bull_snort",
    name: "StockScout — Bull Snort / RS variant",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "up_down_vol_ratio_50d", "volume_ratio_50d", "pocket_pivot"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "volume_ratio_50d", desc: true }],
    smartSort: true,
    filter: g("scr_snort", "ALL", [
      c("bs_rs", "rs_rating", "gte", { value: 80 }),
    ], [
      g("bs_any", "ANY", [
        c("bs_wrvol", "weekly_breakout_rvol", "gte", { value: 2 }),
        c("bs_drvol", "daily_rvol_headsup", "is_true"),
        c("bs_pp", "pocket_pivot", "is_true"),
      ]),
    ]),
  },
  {
    id: "builtin_oneil_canslim",
    name: "O'Neil — CAN SLIM Leaders",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "rs_line_at_52w_high", "rs_score_weighted", "base_quality_score"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "score", desc: true }],
    smartSort: true,
    filter: g("scr_oneil", "ALL", [
      c("on_setup", "primary_setup", "in", { values: ["high_rs", "minervini"] }),
      c("on_rs", "rs_rating", "gte", { value: 85 }),
      c("on_rsline", "rs_line_at_52w_high", "is_true"),
      c("on_dist", "distance_to_52w_high_pct", "gte", { value: -15 }),
    ]),
  },
  {
    id: "builtin_pocket_pivot",
    name: "Pocket Pivot (Morales/Kacher)",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "pocket_pivot", "up_down_vol_ratio_50d", "volume_ratio_50d"],
    sorting: [{ id: "rs_rating", desc: true }, { id: "up_down_vol_ratio_50d", desc: true }],
    smartSort: true,
    filter: g("scr_pp", "ALL", [
      c("pp_pp", "pocket_pivot", "is_true"),
      c("pp_rs", "rs_rating", "gte", { value: 70 }),
      c("pp_ud", "up_down_vol_ratio_50d", "gte", { value: 1 }),
    ]),
  },
  {
    id: "builtin_qullamaggie_ep",
    name: "Qullamaggie — Episodic Pivot",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "ret_1d_pct", "rvol_today", "adr_pct"],
    sorting: [{ id: "ret_1d_pct", desc: true }, { id: "rvol_today", desc: true }],
    smartSort: true,
    filter: g("scr_ep", "ALL", [
      c("ep_ret", "ret_1d_pct", "gte", { value: 7.5 }),
      c("ep_rvol", "rvol_today", "gte", { value: 3 }),
      c("ep_liq", "avg_dollar_volume_50d", "gte", { value: 20000000 }),
    ]),
  },
  {
    id: "builtin_kell_doublers",
    name: "StockScout — Doublers 6M variant",
    builtin: true,
    bucket: "all",
    setupFilter: "all",
    columns: [...CORE_COLUMNS, "ret_6m_pct", "ret_3m_pct", "adr_pct"],
    sorting: [{ id: "ret_6m_pct", desc: true }, { id: "rs_rating", desc: true }],
    smartSort: true,
    filter: g("scr_doublers", "ALL", [
      c("db_ret", "ret_6m_pct", "gte", { value: 100 }),
      c("db_rs", "rs_rating", "gte", { value: 90 }),
    ]),
  },
];

// Tag trader-named presets as "Strategy" so the chip bar can group them apart
// from the original workflow "Screens".
const _STRATEGY_IDS = new Set([
  "builtin_minervini_trend", "builtin_minervini_vcp", "builtin_weinstein_stage2",
  "builtin_stamatoudis_ema", "builtin_qullamaggie_momentum", "builtin_qullamaggie_ep",
  "builtin_kell_reclaim", "builtin_kell_52w_highs", "builtin_kell_bull_snort",
  "builtin_kell_doublers", "builtin_oneil_canslim", "builtin_pocket_pivot",
]);
for (const s of BUILTIN_SCREENS) s.group = s.id === "builtin_weekly_base_review" ? "Personal" : _STRATEGY_IDS.has(s.id) ? "Strategy" : "Screens";

combinedCache = [...BUILTIN_SCREENS];

export function parseSavedScreens(raw: string | null): SavedScreen[] {
  if (!raw) return EMPTY;
  try {
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return EMPTY;
    return arr
      .filter((s) => s && typeof s.id === "string" && typeof s.name === "string" && (s.filter == null || validFilterGroup(s.filter)))
      .map((s) => ({
        id: s.id,
        name: s.name,
        filter: s.filter && typeof s.filter === "object" ? s.filter : { id: "legacy", logic: "ALL", conditions: [], groups: [] },
        columns: Array.isArray(s.columns) ? s.columns.filter((c: unknown) => typeof c === "string") : [],
        sorting: Array.isArray(s.sorting) ? s.sorting.filter(isSortRule) : [],
        smartSort: typeof s.smartSort === "boolean" ? s.smartSort : undefined,
        bucket: ["actionable_now", "near_actionable", "forming", "watch", "all"].includes(s.bucket) ? s.bucket : undefined,
        setupFilter: typeof s.setupFilter === "string" ? s.setupFilter : undefined,
        readinessLane: ["all", "entry_ready", "trigger_pending", "wait_for_retest", "not_tradeable", "insufficient_data"].includes(s.readinessLane) ? s.readinessLane : undefined,
        riskMode: ["hide", "all", "only"].includes(s.riskMode) ? s.riskMode : undefined,
        builtin: false,
      }));
  } catch {
    return EMPTY;
  }
}

function getSnapshot(): SavedScreen[] {
  if (typeof window === "undefined") return EMPTY;
  const raw = readStoredScreens();
  if (raw !== cacheRaw) {
    cacheRaw = raw;
    cache = parseSavedScreens(raw);
    combinedCache = [...BUILTIN_SCREENS, ...cache];
  }
  return combinedCache;
}

function getServerSnapshot(): SavedScreen[] {
  return BUILTIN_SCREENS;
}

function readStoredScreens(): string | null {
  try { return typeof window === "undefined" ? null : window.localStorage.getItem(KEY); }
  catch { return null; }
}

function subscribe(cb: () => void): () => void {
  window.addEventListener("storage", cb);
  window.addEventListener(EVENT, cb);
  return () => {
    window.removeEventListener("storage", cb);
    window.removeEventListener(EVENT, cb);
  };
}

function write(list: SavedScreen[]) {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(list.filter((s) => !s.builtin)));
    window.dispatchEvent(new Event(EVENT));
  } catch {
    throw new Error("Could not save screens. Browser storage is unavailable or full.");
  }
}

function newId(): string {
  return `scr_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

export function useSavedScreens() {
  const screens = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  const save = useCallback((screen: Omit<SavedScreen, "id"> & { id?: string }): string => {
    const list = parseSavedScreens(readStoredScreens());
    const id = screen.id ?? newId();
    const entry: SavedScreen = { ...screen, id };
    const idx = list.findIndex((s) => s.id === id || s.name === screen.name);
    if (idx >= 0) list[idx] = entry;
    else list.push(entry);
    write(list);
    return id;
  }, []);

  const remove = useCallback((id: string) => {
    write(parseSavedScreens(readStoredScreens()).filter((s) => s.id !== id));
  }, []);

  return { screens, save, remove };
}
