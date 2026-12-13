import { test } from "node:test";
import assert from "node:assert/strict";

import {
  calculateRiskReward,
  isEntryReady,
  isStructuralLevelInChartRange,
  positionSizingGate,
  tradeReasonLabel,
  tradeStatusLabel,
} from "../src/lib/tradePlan.ts";
import type { TradePlan } from "../src/lib/types.ts";

const readyPlan = (patch: Partial<TradePlan> = {}): TradePlan => ({
  status: "entry_ready",
  reason_codes: ["entry_ready"],
  trigger_state: "fresh",
  trigger_reference_level: 100,
  entry_reference_level: 102,
  structural_invalidation_level: 94,
  entry_risk_pct: 7.843,
  extension_atr: 0.25,
  tactical_stop_level: 94,
  tactical_risk_pct: 7.843,
  source: "primary_setup",
  version: 1,
  ...patch,
});

test("position sizing is allowed only for entry_ready with a valid tactical stop", () => {
  assert.deepEqual(positionSizingGate(readyPlan()), {
    allowed: true,
    entryLevel: 102,
    stopLevel: 94,
  });

  const pending = positionSizingGate(
    readyPlan({ status: "trigger_pending", trigger_state: "pending" })
  );
  assert.equal(pending.allowed, false);

  const wideRisk = positionSizingGate(
    readyPlan({ status: "not_tradeable", tactical_stop_level: 99 })
  );
  assert.equal(wideRisk.allowed, false);
});

test("readiness gate derives exclusively from the central trade plan", () => {
  assert.equal(isEntryReady({ trade_plan: readyPlan() }), true);
  const staleProjection = {
    trade_plan: readyPlan({ status: "trigger_pending", trigger_state: "pending" }),
    // A stale or malformed flat projection must never make this tradeable.
    trade_status: "entry_ready",
  };
  assert.equal(
    isEntryReady(staleProjection),
    false
  );
});

test("entry_ready without a tactical stop stays blocked and never falls back", () => {
  const gate = positionSizingGate(
    readyPlan({ tactical_stop_level: null, structural_invalidation_level: 94 })
  );
  assert.equal(gate.allowed, false);
  if (gate.allowed) throw new Error("expected sizing to be blocked");
  assert.match(gate.reason, /Tactical stop nije definiran/);
  assert.equal(calculateRiskReward(50_000, 1, readyPlan({ tactical_stop_level: null })), null);
});

test("risk/reward calculation uses the trade-plan entry and tactical stop", () => {
  const result = calculateRiskReward(50_000, 1, readyPlan());
  assert.ok(result);
  assert.equal(result.stopDistance, 8);
  assert.equal(result.shares, 62);
  assert.equal(result.target2R, 118);
  assert.equal(result.target3R, 126);
});

test("remote structural invalidation is kept out of chart autoscaling", () => {
  const bars = [
    { low: 90, high: 100 },
    { low: 95, high: 110 },
  ];
  // Candle span is 20, so the expanded visible range is 88..112.
  assert.equal(isStructuralLevelInChartRange(88, bars), true);
  assert.equal(isStructuralLevelInChartRange(112, bars), true);
  assert.equal(isStructuralLevelInChartRange(70, bars), false);
});

test("trade statuses have concise Croatian labels", () => {
  assert.equal(tradeStatusLabel("entry_ready"), "Spreman za ulaz");
  assert.equal(tradeStatusLabel("trigger_pending", true), "Čeka trigger");
  assert.equal(tradeStatusLabel("wait_for_retest"), "Čeka retest");
});

test("every backend reason code has a human-readable explanation", () => {
  const codes = [
    "missing_price",
    "invalid_price",
    "missing_atr",
    "invalid_atr",
    "missing_trigger",
    "invalid_trigger",
    "missing_structural_invalidation",
    "invalid_structural_invalidation",
    "entry_risk_above_limit",
    "trigger_pending",
    "entry_ready",
    "extension_above_half_atr",
  ];
  for (const code of codes) {
    assert.doesNotMatch(tradeReasonLabel(code), new RegExp(code));
  }
});
