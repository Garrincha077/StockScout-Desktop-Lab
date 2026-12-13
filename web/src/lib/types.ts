import type { SwingRow } from "./swing";

export type TradeStatus =
  | "entry_ready"
  | "trigger_pending"
  | "wait_for_retest"
  | "not_tradeable"
  | "insufficient_data";

export type TriggerState = "pending" | "fresh" | "extended" | "unavailable";

export type TradePlan = {
  status: TradeStatus;
  reason_codes: string[];
  trigger_state: TriggerState;
  trigger_reference_level: number | null;
  entry_reference_level: number | null;
  structural_invalidation_level: number | null;
  entry_risk_pct: number | null;
  extension_atr: number | null;
  tactical_stop_level: number | null;
  tactical_risk_pct: number | null;
  source: string;
  version: number;
};

export type MAClusterResearchProfile = {
  version: number;
  timeframe: "daily" | "weekly";
  points: number | null;
  score: number | null;
  coverage: number;
  components: Record<string, boolean | null>;
  metrics: Record<string, number | null>;
  archetype: "recovery_reclaim" | "tight_efficient" | "fresh_momentum" | "balanced" | null;
  archetype_confidence: number | null;
  archetype_scores: Record<string, number>;
  warnings: string[];
  search_text: string;
  source: string;
};

export type CandidateRow = {
  ticker: string;
  primary_setup: string | null;
  score: number | null;
  price: number | null;
  distance_to_52w_high_pct: number | null;
  rs_score_6m: number | null;
  rs_score_3m: number | null;
  rs_score_weighted: number | null;
  rs_rating: number | null;
  rs_line_at_52w_high: boolean | null;
  rs_line_52w_distance_pct: number | null;
  rs_new_high_before_price: boolean | null;
  mansfield_rs: number | null;
  avg_dollar_volume_50d: number | null;
  volume_ratio_50d?: number | null;
  adr_pct?: number | null;
  ret_1d_pct?: number | null;
  ret_1m_pct?: number | null;
  ret_3m_pct?: number | null;
  ret_6m_pct?: number | null;
  rvol_today?: number | null;
  actionability: string;
  actionability_reason: string;
  sector: string | null;
  industry: string | null;
  data_status: string;
  m_and_a_confidence: string;
  // Derived once in the backend (scoring/risk.py) so the list views, the
  // markdown report and Telegram cannot drift on what "risky" means.
  //
  // Optional on purpose: runs promoted before 2026-07-29 have no such field,
  // and the app can browse them. Absent must therefore read as "this run does
  // not carry risk data", never as "nothing here is risky".
  risk_level?: "none" | "elevated" | "excluded";
  risk_reasons?: { code: string; label: string }[];
  trigger_level: number | null;
  invalidation_level: number | null;
  /**
   * Authoritative entry/readiness contract. `trigger_level` and
   * `invalidation_level` above remain only for old-run/API compatibility and
   * must not be used for position sizing.
   */
  trade_plan?: TradePlan | null;
  /**
   * Flat read-only projections of `trade_plan` for filtering, sorting and
   * exports. They are derived by the API for old scans too; UI decisions must
   * still read the nested plan rather than infer readiness from actionability.
   */
  trade_status: TradeStatus;
  trigger_state: TriggerState;
  entry_risk_pct: number | null;
  extension_atr: number | null;
  distance_to_trigger_pct: number | null;
  distance_to_trigger_atr: number | null;
  insider_buying: boolean | null;
  float_shares: number | null;
  short_pct_float: number | null;
  next_earnings_date: string | null;
  pocket_pivot: boolean | null;
  up_down_vol_ratio_50d: number | null;
  accumulation_score: number | null;
  accumulation_phase: string | null;
  institutional_footprint_score: number | null;
  base_quality_score: number | null;
  sma_compression_pct: number | null;
  support_volume_events: number | null;
  dryup_after_accumulation: boolean | null;
  base_length_bars: number | null;
  base_depth_pct: number | null;
  long_base_score: number | null;
  long_base_phase: string | null;
  demand_spike_count: number | null;
  low_volume_pullback_count: number | null;
  demand_supply_ratio: number | null;
  dryup_near_pivot: boolean | null;
  weekly_base_length_bars: number | null;
  monthly_base_length_bars: number | null;
  support_hold_after_demand: boolean | null;
  guppy_compression_state: string | null;
  rs_turning_up: boolean | null;
  crash_base_score: number | null;
  crash_base_phase: string | null;
  drawdown_5y_pct: number | null;
  base_age_weeks: number | null;
  resistance_attempt_count: number | null;
  trendline_attempt_count: number | null;
  trendline_breakout_5y: boolean | null;
  weekly_breakout_rvol: number | null;
  daily_rvol_headsup: boolean | null;
  special_alert_level: string | null;
  weinstein_stage?: number | null;
  weinstein_substage?: string | null;
  /** "favoured" | "avoid" — the backend's `stage_note`, so the verdict has one
   *  definition rather than a copy of the substage tuple living over here. */
  stage_note?: string | null;
  weinstein_stage_quality_score?: number | null;
  weinstein_stage_trade_bias?: string | null;
  weinstein_stage_range_state?: string | null;
  weinstein_stage_origin?: string | null;
  weinstein_ext_pct?: number | null;
  weinstein_range_104w_pos?: number | null;
  weinstein_range_156w_pos?: number | null;
  weinstein_range_260w_pos?: number | null;
  weinstein_range_520w_pos?: number | null;
  weinstein_support_zone_low?: number | null;
  weinstein_resistance_zone_high?: number | null;
  long_term_context?: string | null;
  secular_recovery_score?: number | null;
  near_secular_resistance?: boolean | null;
  long_term_drawdown_pct?: number | null;
  long_term_recovery_from_low_pct?: number | null;
  long_term_vs_prior_high_pct?: number | null;
  rwb_squeeze_score: number | null;
  rwb_squeeze_phase: string | null;
  weekly_rwb_state: string | null;
  weekly_rwb_band_width_pct: number | null;
  weekly_short_group_width_pct: number | null;
  weekly_long_group_width_pct: number | null;
  weekly_rwb_spread_pct: number | null;
  weekly_30w_slope_pct: number | null;
  price_above_rwb_band: boolean | null;
  rwb_thrust_rel_volume: number | null;
  rwb_thrust_close_location: number | null;
  prior_rwb_thrust_attempts: number | null;
  weekly_trendline_breakout: boolean | null;
  rwb_extension_above_band_pct: number | null;
  launch_30w_slope_pct: number | null;
  launch_30w_slope_state: string | null;
  ema_stack_launch_score: number | null;
  ema_stack_phase: string | null;
  recent_coil_date: string | null;
  recent_coil_bars_ago: number | null;
  recent_coil_score: number | null;
  long_ema_compression_score: number | null;
  short_ema_compression_score: number | null;
  ema_stack_relationship_score: number | null;
  ema_stack_thrust_score: number | null;
  prior_pressure_score: number | null;
  weekly_stack_width_pct: number | null;
  weekly_short_ema_width_pct: number | null;
  weekly_long_ema_width_pct: number | null;
  current_thrust_rel_volume: number | null;
  current_thrust_close_location: number | null;
  price_above_stack_top: boolean | null;
  prior_stack_thrust_attempts: number | null;
  extension_above_stack_pct: number | null;
  ma_cluster_score?: number | null;
  ma_cluster_phase?: string | null;
  ma_cluster_width_pct?: number | null;
  ma_cluster_top?: number | null;
  ma_cluster_bottom?: number | null;
  ma_cluster_mas_crossed?: number | null;
  ma_cluster_breakout_rel_volume_20d?: number | null;
  ma_cluster_breakout_close_location?: number | null;
  ma_cluster_breakout_age_bars?: number | null;
  ma_cluster_distance_from_top_pct?: number | null;
  ma_cluster_structural_stop_distance_pct?: number | null;
  ma_cluster_sma200_slope_pct?: number | null;
  ma_cluster_weekly_30w_slope_pct?: number | null;
  ma_cluster_held_above?: boolean | null;
  ma_cluster_research?: MAClusterResearchProfile | null;
  focus_score: number | null;
  alert_suggestions: string[];
};

export type AIVerdict = {
  ticker: string;
  setup_type: string | null;
  overall_rank: number | null;
  score: number | null;
  verdict: string | null;
  bullish_factors: string[];
  warning_factors: string[];
  ideal_entry_style: string | null;
  confidence_level: string | null;
  short_comment: string | null;
  trigger_level: number | null;
  invalidation_level: number | null;
  pivot_clarity: string | null;
  risk_reward: Record<string, unknown> | null;
  false_positive_check: Record<string, unknown> | null;
  institutional_read: string | null;
  confirmation_signal: string | null;
  thesis_breaker: string | null;
};

export type CandidateDetail = {
  /** Independent EOD research metrics; absent for older snapshots. */
  swing_context?: SwingRow | null;
  data_quality?: Record<string, { status: string; observed_at?: string | null; age_days?: number | null; event_date?: string | null }> | null;
  tracking?: { first_seen: string; last_seen: string; phase_started: string; status_started: string; consecutive_sessions: number; phase: string; status: string } | null;
  chart_history?: { daily_max_bars: number; weekly_max_bars: number; has_extended_weekly: boolean; as_of: string; first_date: string | null; last_date: string | null };
  row: CandidateRow;
  reasons: Array<{ text: string; weight?: number; category?: string }>;
  flags: Array<{ code: string; severity?: string; detail?: string }>;
  setups: Record<string, {
    setup_name: string;
    triggered: boolean;
    sub_state: string | null;
    score: number;
    trigger_level: number | null;
    invalidation_level: number | null;
    reasons: string[];
    failed_conditions: string[];
    raw_features?: Record<string, number | string | boolean | null>;
    warning_flags?: string[];
    actionability?: string;
    actionability_reason?: string;
  }>;
  ai: AIVerdict | null;
};

export type OhlcvBar = {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type DiffEntry = {
  ticker: string;
  status: "new" | "dropped" | "promoted" | "demoted" | "unchanged";
  today_actionability: string | null;
  yesterday_actionability: string | null;
};

export type DiffContext = {
  baseline_available: boolean;
  previous_run: string | null;
  current_run: string;
  items: DiffEntry[];
};

export type RunSummary = {
  date: string;
  run_id: string;
  base_date: string;
  version: number;
  is_original: boolean;
  display_label: string;
  created_at: string;
  candidates_count: number;
  excluded_count: number;
  has_ai: boolean;
};

export type EtfKind = "plain" | "leveraged" | "inverse" | "volatility" | "unknown";

export type EtfRow = {
  last_bar?: string | null;
  data_status?: string;
  ticker: string;
  name: string | null;
  etf_kind: EtfKind | string;
  last_close: number;
  bars: number;
  first_bar: string;
  avg_dollar_volume_50d: number;
  rs_score_weighted: number | null;
  /** Percentile WITHIN the ETF cohort — not comparable to the screener's. */
  rs_rating: number | null;
  stage: number;
  substage: string | null;
  stage_origin: string | null;
  stage_range_state: string | null;
  stage_quality_score: number | null;
  stage_trade_bias: string | null;
  confidence: number | null;
  mansfield_rs: number | null;
  ext_pct: number | null;
  ma_direction: string | null;
  long_term_context: string | null;
  stage_context_years: number | null;
  /** Which multi-year window actually backed the long-horizon read, or null. */
  upper_long_term_window_weeks: number | null;
  range_52w_pos: number | null;
};

export type EtfCohort = {
  target_session?: string;
  oldest_as_of?: string | null;
  latest_as_of?: string | null;
  fresh_count?: number;
  stale_count?: number;
  freshness_pct?: number;
  data_status?: string;
  as_of: string | null;
  count: number;
  total: number;
  rows: EtfRow[];
};

export type StageNumber = 1 | 2 | 3 | 4;
export type StageCounts = Record<StageNumber, number>;
export type StagePoint = {
  date: string; runId: string; counts: StageCounts; total: number;
  previousSession: string; weekComplete: boolean; replicaVersion?: number;
};
export type StageMethod = "stockscout" | "ma1040" | "blend";
export type ReplicaReason = "advance" | "after_advance" | "below_fast" | "failed_rally" | "after_decline" | "initial_range";
export type StageComparisonRow = { reason?: ReplicaReason; ticker: string; sector: string | null; stage: StageNumber; stockScoutStage: StageNumber; price: number; sma10: number; sma30?: number; sma40: number };
export type SectorBreadth = {
  sector: string | null; counts: StageCounts; total: number;
  health: "Strong" | "Healthy" | "Neutral" | "Weak" | null;
};
type PhaseFlow = { entered: number; exited: number; compared: number };
type WeeklyFlow = { market: PhaseFlow; sectors: Record<string, PhaseFlow> };
export type StageWeekChanges = { date: string; previous: string; methods: Partial<Record<string, WeeklyFlow>> };
export type StageBreadth = {
  weekly?: { previous: string; changes: WeeklyFlow | null };
  market: StagePoint; sectors: SectorBreadth[];
  coverage: { universe: number | null; scanned: number | null; illiquidExcluded: number | null; insufficientHistory: number | null; missingFreshChart?: number };
};
export type StageBreadthResponse =
  | { available: false }
  | ({ available: true; history: StagePoint[] } & StageBreadth);

export type StageRow = {
  ticker: string;
  stage: number;
  stage_name: string | null;
  substage: string | null;
  transition: boolean;
  price: number | null;
  sma_30w: number | null;
  ext_pct: number | null;
  ma_direction: string | null;
  slope_pct: number | null;
  price_slope_pct: number | null;
  range_pos: number | null;
  range_52w_pos: number | null;
  range_104w_pos: number | null;
  range_156w_pos: number | null;
  range_260w_pos?: number | null;
  range_520w_pos?: number | null;
  stage_quality_score: number | null;
  stage_trade_bias: "long" | "short" | "neutral" | "avoid" | string | null;
  stage_range_state: "inside_range" | "breaking_out" | "breaking_down" | "trend" | string | null;
  support_zone_low: number | null;
  support_zone_high: number | null;
  resistance_zone_low: number | null;
  resistance_zone_high: number | null;
  support_touches: number | null;
  resistance_touches: number | null;
  range_age_weeks: number | null;
  range_depth_pct: number | null;
  range_position: number | null;
  ma_whipsaw_count: number | null;
  stage_origin: "from_decline" | "from_advance" | "ambiguous" | string | null;
  stage_context_years: number | null;
  long_term_context?: string | null;
  secular_recovery_score?: number | null;
  near_secular_resistance?: boolean | null;
  long_term_prior_high?: number | null;
  long_term_low_after_high?: number | null;
  long_term_drawdown_pct?: number | null;
  long_term_recovery_from_low_pct?: number | null;
  long_term_vs_prior_high_pct?: number | null;
  volume_ratio: number | null;
  volume_confirms: boolean | null;
  breakout_volume_ratio: number | null;
  breakdown_volume_ratio: number | null;
  short_quality_score: number | null;
  structure_notes: string[];
  mansfield_rs: number | null;
  mansfield_sign: number | null;
  mansfield_rising: boolean | null;
  weeks_since_breakout: number | null;
  confidence: number | null;
  rs_rating: number | null;
  dist_52w_high: number | null;
  dollar_vol: number | null;
  sector: string | null;
  crash_base_score?: number | null;
  crash_base_phase?: string | null;
  drawdown_5y_pct?: number | null;
  base_age_weeks?: number | null;
  resistance_attempt_count?: number | null;
  trendline_attempt_count?: number | null;
  trendline_breakout_5y?: boolean | null;
  weekly_breakout_rvol?: number | null;
  daily_rvol_headsup?: boolean | null;
  special_alert_level?: string | null;
};

export type GroupRsMember = {
  ticker: string;
  rs_rating: number;
};

export type GroupRsRow = {
  group: string;
  level: "sector" | "industry";
  rank: number;
  count: number;
  median_rs: number;
  mean_rs: number;
  max_rs: number;
  top: GroupRsMember[];
  // Parent sector — set for industry rows so the UI can group them by sector.
  sector?: string | null;
  // Cross-scan rotation metrics (present once ≥1 prior scan exists).
  stdev_rs?: number;
  zscore?: number | null;
  delta_rank?: number | null;
  delta_median?: number | null;
  spark?: number[];
};

export type GroupLeaderboard = {
  sectors: GroupRsRow[];
  industries: GroupRsRow[];
};

export type IpoYearCount = { year: string; count: number };
export type IpoSummary = { years: IpoYearCount[]; total: number };
export type IpoRow = {
  ticker: string;
  ipo_year: number | null;
  price: number | null;
  rs_rating: number | null;
  sector: string | null;
  stage: number | null;
  actionability: string | null;
  primary_setup: string | null;
  in_candidates: boolean;
};

export type MacroReturnRow = {
  label: string;
  ticker: string;
  asset_class: string;
  return_pct: number;
  price?: number | null;
};

export type MacroReturns = {
  as_of: string;
  windows: Record<string, MacroReturnRow[]>;
};

export type GroupHistoryPoint = { date: string; median_rs: number | null; rank: number | null };
export type GroupHistorySeries = { group: string; points: GroupHistoryPoint[] };
export type GroupHistory = { dates: string[]; series: GroupHistorySeries[] };
export type GroupHistoryRange = "scan" | "1m" | "3m" | "6m" | "ytd" | "1y";
