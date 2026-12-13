import test from "node:test";
import assert from "node:assert/strict";
import { defaultSwingRules, matchesSwing, selectSwingRows, swingBenchmarkReason, validSavedSwingPresets, validSwingSettings, type SwingRow, type SwingSnapshot } from "../src/lib/swing.ts";
const row: SwingRow = { ticker: "ABC", securityType: "common", asOf: "2026-10-09", close: 5, avgDollarVolume20: 5e6, avgVolume20: 1e6, rvol20: 2, return1dPct: 1, gapPct: 4, ytdReturnPct: 101, new52WeekHigh: true, beta252SPY: 1.1, quality: { status: "fresh" } };
const data: SwingSnapshot = { schemaVersion: "stockscout-swing/v1", sessionDate: row.asOf!, generatedAt: null, universe: {}, coverage: { requested: 1, fresh: 1, stale: 0, missing: 0, insufficientHistory: 0 }, benchmarks: { SPY: { asOf: row.asOf, return1dPct: -1 } }, rows: [row] };
test("liquidity inclusive, up-day strict and RVOL inclusive", () => {
  const rules = defaultSwingRules("rvol2_up");
  assert.equal(matchesSwing(row, "rvol2_up", rules, data.sessionDate), true);
  for (const changed of [{ close: 4.99 }, { avgDollarVolume20: 4999999 }, { return1dPct: 0 }, { rvol20: 1.999 }]) assert.equal(matchesSwing({ ...row, ...changed }, "rvol2_up", rules, data.sessionDate), false);
  assert.equal(matchesSwing({ ...row, return1dPct: -1 }, "rvol2_up", { ...rules, requireUpDay: false }, data.sessionDate), true);
});
test("YTD, gaps, beta strict boundaries and missing history", () => {
  for (const [id, changed] of [["doublers_ytd", { ytdReturnPct: 100 }], ["gappers", { gapPct: 3 }], ["highs52", { beta252SPY: 1 }], ["highs52", { beta252SPY: null }]] as const) assert.equal(matchesSwing({ ...row, ...changed }, id, defaultSwingRules(id), data.sessionDate), false);
  assert.equal(matchesSwing({ ...row, securityType: "adr" }, "doublers_ytd", defaultSwingRules("doublers_ytd"), data.sessionDate), false);
  assert.equal(matchesSwing({ ...row, securityType: "adr" }, "rvol2_up", defaultSwingRules("rvol2_up"), data.sessionDate), true);
});
test("stale and future bars never enter screens", () => {
  for (const changed of [{ asOf: "2026-10-08" }, { asOf: "2026-10-12" }, { quality: { status: "stale" as const } }]) assert.equal(matchesSwing({ ...row, ...changed }, "rvol2_up", defaultSwingRules("rvol2_up"), data.sessionDate), false);
});
test("down-day benchmark gates list with an explicit reason", () => {
  const rules = defaultSwingRules("strength_down");
  assert.equal(swingBenchmarkReason(data, "strength_down", rules), null);
  const noDown = { ...data, benchmarks: { SPY: { asOf: row.asOf, return1dPct: -0.99 } } };
  assert.match(swingBenchmarkReason(noDown, "strength_down", rules)!, /requires ≤ -1/);
  assert.deepEqual(selectSwingRows(noDown, "strength_down", rules), []);
  assert.match(swingBenchmarkReason({ ...data, benchmarks: {} }, "strength_down", rules)!, /unavailable/);
});
test("relevant metric and ticker ties determine chart queue order", () => {
  const sorted = selectSwingRows({ ...data, rows: [{ ...row, ticker: "Z" }, { ...row, ticker: "B", rvol20: 3 }, { ...row, ticker: "A" }] }, "rvol2_up", defaultSwingRules("rvol2_up"));
  assert.deepEqual(sorted.map((r) => r.ticker), ["B", "A", "Z"]);
});
test("browser settings validation prevents corrupted preset imports", () => {
  const rules = defaultSwingRules("rvol2_up");
  assert.equal(validSwingSettings({ version: 1, selectedPresetId: "rvol2_up", overrides: { rvol2_up: rules } }), true);
  assert.equal(validSwingSettings({ version: 1, selectedPresetId: "nope", overrides: {} }), false);
  assert.equal(validSavedSwingPresets([{ id: "1", name: "My volume", presetId: "rvol2_up", rules }]), true);
  assert.equal(validSavedSwingPresets([{ id: "1", name: "x", presetId: "rvol2_up", rules: { ...rules, minRvol20: Infinity } }]), false);
});
