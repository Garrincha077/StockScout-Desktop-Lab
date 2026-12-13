import { test } from "node:test";
import assert from "node:assert/strict";
import { sourceDateStatus, uniquePhases, hasAnyPhase } from "../src/lib/viewDataQuality.ts";
import { WEEKLY_BASE_REVIEW_FILTER } from "../src/lib/weeklyBaseReview.ts";
import { matchRow, type Row } from "../src/lib/screener/filters.ts";
import { screenRuleFilter } from "../src/lib/screener/screenRule.ts";

const isWeeklyBaseReview = (row: Row) => matchRow(row, WEEKLY_BASE_REVIEW_FILTER);

test("a section's date cannot be mistaken for its selected run date", () => {
  assert.equal(sourceDateStatus("2026-07-23", "2026-10-08").state, "older");
  assert.equal(sourceDateStatus("2026-10-09", "2026-10-08").state, "newer");
  assert.equal(sourceDateStatus("2026-10-08", "2026-10-08 (1)").state, "current");
  assert.equal(sourceDateStatus(null, "2026-10-08").state, "unknown");
  assert.equal(sourceDateStatus("2026-02-31", "2026-10-08").state, "unknown");
});

test("overlapping detector phases count one stock rather than multiple setups", () => {
  assert.deepEqual(uniquePhases("compression", "compression", null, "launching"), ["compression", "launching"]);
  assert.equal(hasAnyPhase(["stack_thrust", "thrusting"], ["stack_thrust", "thrusting"]), true);
});

test("weekly-base review permits crash context but does not require a crash", () => {
  const base = { data_status: "OK", weinstein_substage: "1C_pre_breakout", actionability: "watch", weekly_base_length_bars: 48, launch_30w_slope_state: "flat", rs_score_3m: 2 };
  assert.equal(isWeeklyBaseReview(base), true);
  assert.equal(isWeeklyBaseReview({ ...base, weekly_base_length_bars: null, base_age_weeks: 104 }), true);
  assert.equal(isWeeklyBaseReview({ ...base, weekly_base_length_bars: null }), false);
  assert.equal(isWeeklyBaseReview({ ...base, weinstein_substage: "2B_healthy_advance" }), false);
  assert.equal(isWeeklyBaseReview({ ...base, actionability: "extended_too_late" }), false);
  assert.equal(isWeeklyBaseReview({ ...base, launch_30w_slope_state: null }), false);
  assert.equal(isWeeklyBaseReview({ ...base, rs_score_3m: null }), false);
});

test("saved local rules preserve setup/readiness and risky scope instead of only the advanced condition", () => {
  const filter = { id: "rs", logic: "ALL" as const, conditions: [{ id: "rs", field: "rs_rating", op: "gte" as const, value: 70 }], groups: [] };
  const rule = screenRuleFilter(filter, { bucket: "watch", setupFilter: "long_base_launch", readinessLane: "trigger_pending", riskMode: "hide" });
  const row = { rs_rating: 90, actionability: "watch", primary_setup: "long_base_launch", trade_status: "trigger_pending", risk_level: "none" };
  assert.equal(matchRow(row, rule), true);
  assert.equal(matchRow({ ...row, trade_status: "entry_ready" }, rule), false);
  assert.equal(matchRow({ ...row, risk_level: "elevated" }, rule), false);
  const risky = screenRuleFilter(filter, { bucket: "watch", setupFilter: "all", readinessLane: "all", riskMode: "only" });
  assert.equal(matchRow({ rs_rating: 90, actionability: "excluded", risk_level: "excluded" }, risky), true);
  const oldRun = screenRuleFilter(filter, { bucket: "watch", setupFilter: "all", readinessLane: "all", riskMode: "only", riskAvailable: false });
  assert.equal(matchRow({ rs_rating: 90, actionability: "watch" }, oldRun), true);
  assert.equal(matchRow({ rs_rating: 90, actionability: "forming" }, oldRun), false);
});
