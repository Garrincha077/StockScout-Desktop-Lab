import { test } from "node:test";
import assert from "node:assert/strict";

import { BUILTIN_SCREENS, parseSavedScreens } from "../src/lib/screener/savedScreens.ts";

test("parseSavedScreens migrates legacy saved screens without new fields", () => {
  const screens = parseSavedScreens(JSON.stringify([{ id: "old", name: "Legacy", filter: { id: "g", logic: "ALL", conditions: [], groups: [] }, columns: ["ticker", "score"] }]));
  assert.equal(screens.length, 1);
  assert.equal(screens[0].id, "old");
  assert.deepEqual(screens[0].sorting, []);
  assert.equal(screens[0].smartSort, undefined);
  assert.equal(screens[0].bucket, undefined);
});

test("saved screens retain readiness and risk scope, while corrupt filter trees cannot crash a view", () => {
  const screens = parseSavedScreens(JSON.stringify([{ id: "my_screen", name: "Review", filter: { id: "g", logic: "ALL", conditions: [], groups: [] }, columns: ["ticker"], readinessLane: "trigger_pending", riskMode: "all" }, { id: "broken", name: "Broken", filter: { groups: "bad" } }]));
  assert.equal(screens.length, 1);
  assert.equal(screens[0].readinessLane, "trigger_pending");
  assert.equal(screens[0].riskMode, "all");
});

test("built-in screens include workflow state and are read-only", () => {
  const names = BUILTIN_SCREENS.map((s) => s.name);
  for (const original of ["Actionable Tight Bases", "Early Trend / RWB — Strict", "Early Trend / RWB — Relaxed", "RS Leaders Near High", "Launch/Volume", "Accumulation Watch", "Stage 1 -> 2 Recovery"]) {
    assert.ok(names.includes(original), `built-in "${original}" present`);
  }
  for (const screen of BUILTIN_SCREENS) {
    assert.equal(screen.builtin, true);
    assert.ok(screen.columns.length > 0);
    assert.ok(screen.sorting.length > 0);
    assert.ok(screen.bucket);
  }
});

test("early trend / RWB screens use the trade-plan readiness projection", () => {
  const strict = BUILTIN_SCREENS.find((s) => s.id === "builtin_early_trend_rwb_strict");
  const relaxed = BUILTIN_SCREENS.find((s) => s.id === "builtin_early_trend_rwb_relaxed");
  assert.ok(strict);
  assert.ok(relaxed);

  for (const screen of [strict!, relaxed!]) {
    const fields = [
      ...screen.filter.conditions.map((c) => c.field),
      ...screen.filter.groups.flatMap((g) => g.conditions.map((c) => c.field)),
    ];
    assert.ok(fields.includes("trade_status"));
    assert.ok(fields.includes("entry_risk_pct"));
    assert.ok(fields.includes("distance_to_trigger_pct"));
    assert.ok(screen.columns.includes("extension_atr"));
  }
});

test("stage 1 recovery built-in screen filters secular 1C bases", () => {
  const screen = BUILTIN_SCREENS.find((s) => s.id === "builtin_stage1_recovery");
  assert.ok(screen);
  const fields = screen.filter.conditions.map((c) => c.field);
  assert.deepEqual(fields, ["weinstein_stage", "weinstein_substage", "weinstein_stage_origin", "long_term_context", "secular_recovery_score"]);
  assert.ok(screen.columns.includes("secular_recovery_score"));
  assert.ok(screen.columns.includes("weinstein_resistance_zone_high"));
});
