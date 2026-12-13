import { test } from "node:test";
import assert from "node:assert/strict";

import { buildSuggestedAlert, isSuggestedAlertId, suggestionAlertId } from "../src/lib/suggestedAlerts.ts";
import type { CandidateRow } from "../src/lib/types.ts";

const row = {
  ticker: "abcd",
  alert_suggestions: [],
} as CandidateRow;

test("suggestionAlertId is deterministic and marked as suggested", () => {
  const id = suggestionAlertId("abcd", "price_crosses_12.34");
  assert.equal(id, "suggestion:ABCD:price_crosses_12.34");
  assert.equal(isSuggestedAlertId(id), true);
  assert.equal(isSuggestedAlertId("al_123"), false);
});

test("price crossing suggestion builds a price alert", () => {
  const alert = buildSuggestedAlert(row, "price_crosses_12.34");
  assert.equal(alert?.kind, "price");
  assert.equal(alert?.id, "suggestion:ABCD:price_crosses_12.34");
  if (alert?.kind !== "price") throw new Error("expected price alert");
  assert.equal(alert.alert.ticker, "abcd");
  assert.equal(alert.alert.operator, "crossing_up");
  assert.equal(alert.alert.price, 12.34);
});

test("close below suggestion builds an invalidation price alert", () => {
  const alert = buildSuggestedAlert(row, "close_below_10.50");
  assert.equal(alert?.kind, "price");
  if (alert?.kind !== "price") throw new Error("expected price alert");
  assert.equal(alert.alert.operator, "less_than");
  assert.equal(alert.alert.price, 10.5);
  assert.match(alert.label, /Strukturna invalidacija/);
  assert.match(alert.description, /not a tactical sizing stop/);
});

test("stage2 breakout suggestion builds a resistance crossing alert", () => {
  const alert = buildSuggestedAlert(row, "stage2_breakout_above_12.34");
  assert.equal(alert?.kind, "price");
  if (alert?.kind !== "price") throw new Error("expected price alert");
  assert.equal(alert.alert.operator, "crossing_up");
  assert.equal(alert.alert.price, 12.34);
  assert.match(alert.label, /Stage 2/);
});

test("range low touch suggestion builds a support touch alert", () => {
  const alert = buildSuggestedAlert(row, "range_low_touch_10.50");
  assert.equal(alert?.kind, "price");
  if (alert?.kind !== "price") throw new Error("expected price alert");
  assert.equal(alert.alert.operator, "touch");
  assert.equal(alert.alert.price, 10.5);
});

test("phase suggestion builds a ticker-scoped screen alert", () => {
  const alert = buildSuggestedAlert(row, "rwb_squeeze_volume_thrust");
  assert.equal(alert?.kind, "screen");
  if (alert?.kind !== "screen") throw new Error("expected screen alert");
  assert.equal(alert.alert.id, "suggestion:ABCD:rwb_squeeze_volume_thrust");
  assert.equal(alert.alert.filter.conditions[0].field, "ticker");
  assert.deepEqual(alert.alert.filter.conditions[0].values, ["ABCD"]);
  assert.equal(alert.alert.filter.conditions[1].field, "rwb_squeeze_phase");
});

test("secular recovery stage2 confirmation builds a ticker-scoped screen alert", () => {
  const alert = buildSuggestedAlert(row, "secular_recovery_stage2_confirmation");
  assert.equal(alert?.kind, "screen");
  if (alert?.kind !== "screen") throw new Error("expected screen alert");
  assert.equal(alert.alert.filter.conditions[0].field, "ticker");
  assert.equal(alert.alert.filter.groups[0].logic, "ANY");
});

test("secular recovery rvol thrust builds a ticker-scoped screen alert", () => {
  const alert = buildSuggestedAlert(row, "secular_recovery_rvol_thrust");
  assert.equal(alert?.kind, "screen");
  if (alert?.kind !== "screen") throw new Error("expected screen alert");
  assert.equal(alert.alert.filter.conditions[0].field, "ticker");
  assert.equal(alert.alert.filter.groups[0].conditions[0].field, "weekly_breakout_rvol");
});
