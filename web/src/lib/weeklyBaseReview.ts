import type { FilterGroup } from "./screener/filters";

// Review filter only. Duration/slope boundaries come from the existing lab's
// long-base and crash-base configuration; scanner scoring remains untouched.
export const WEEKLY_BASE_REVIEW_FILTER: FilterGroup = {
  id: "weekly_base_review", logic: "ALL",
  conditions: [
    { id: "wbr_data", field: "data_status", op: "in", values: ["OK"] },
    { id: "wbr_early", field: "weinstein_substage", op: "in", values: ["1A_early_base", "1B_mature_base", "1C_pre_breakout", "2A_fresh_breakout", "2A_confirmed_breakout", "2A_unconfirmed_breakout"] },
    { id: "wbr_not_extended", field: "actionability", op: "not_in", values: ["extended_too_late", "excluded", "not_valid"] },
  ],
  groups: [
    { id: "wbr_duration", logic: "ANY", conditions: [
      { id: "wbr_weekly", field: "weekly_base_length_bars", op: "gte", value: 40 },
      { id: "wbr_crash", field: "base_age_weeks", op: "gte", value: 52 },
    ], groups: [] },
    { id: "wbr_ma", logic: "ANY", conditions: [
      { id: "wbr_ma_state", field: "launch_30w_slope_state", op: "in", values: ["flat", "upward"] },
      { id: "wbr_ma_slope", field: "weekly_30w_slope_pct", op: "gte", value: -1.5 },
    ], groups: [] },
    { id: "wbr_rs", logic: "ANY", conditions: [
      { id: "wbr_rs_turn", field: "rs_turning_up", op: "is_true" },
      { id: "wbr_rs_positive", field: "rs_score_3m", op: "gt", value: 0 },
    ], groups: [] },
  ],
};

export const WEEKLY_BASE_REVIEW_DESCRIPTION = "40+ weekly base bars or a 52+ week crash base; early Stage 1/2; flat/rising 30W context; RS turning up or positive 3M RS. Review overhead resistance on the chart, then use the daily trade plan for timing. This filter does not measure the age of the entire trend.";
