import test from "node:test";
import assert from "node:assert/strict";
import { fundamentalScores, growthScore, type GrowthMetrics, type FundamentalRecord } from "../src/lib/fundamentalScores.ts";
const metrics: GrowthMetrics = { revenueYoY: 25, epsYoY: 50, revenueQoQ: 10, operatingMargin: 20, netMargin: 15, periodEnd: "2026-06-30", publicDate: null, observedAt: "2026-10-12T12:00:00Z", epsTurnaround: false, epsChange: 1, inventoryQoQ: null };
const now = Date.parse("2026-10-12T14:00:00Z");
const row: FundamentalRecord = { ticker: "TEST", source: "Yahoo", status: "ready", observedAt: metrics.observedAt, profile: { name: null, ipoDate: null, currency: "USD" }, growth: metrics, value: { date: "2026-10-09", source: "Yahoo", observedAt: metrics.observedAt, pe: 15, pb: 1.5, fcfYieldPct: 5, debtEquityPct: 50 }, reasons: [] };
test("growth caps, midpoint and negative metrics are bounded independently", () => {
  assert.equal(growthScore(metrics).score, 100);
  assert.equal(growthScore({ ...metrics, revenueYoY: 12.5 }).score, 85);
  assert.equal(growthScore({ ...metrics, epsYoY: -25 }).score, 70);
  assert.equal(growthScore({ ...metrics, revenueYoY: 1000 }).score, 100);
});
test("missing and turnaround EPS never get placeholder or zero total scores", () => {
  const s = growthScore({ ...metrics, epsYoY: null, epsTurnaround: true });
  assert.equal(s.score, null); assert.equal(s.coverage, 70);
  assert.equal(s.parts.find(p => p.key === "epsYoY")?.points, null);
  assert.equal(growthScore({ ...metrics, netMargin: NaN }).score, null);
});
test("current reference is available but cannot be attributed to older sessions", () => {
  assert.equal(fundamentalScores(row, "2026-10-09 (1)", "2026-10-09", now).growth.score, 100);
  assert.equal(fundamentalScores(row, "2026-10-08", "2026-10-09", now).growth.score, null);
  assert.equal(fundamentalScores(row, "2026-10-09", "2026-10-09", now).value.score, 100);
});
test("stale, future retrievals and stale quarters cannot support growth", () => {
  for (const patch of [{ observedAt: "2026-09-01T00:00:00Z" }, { observedAt: "2026-10-13T00:00:00Z" }, { periodEnd: "2026-10-15" }, { periodEnd: "2025-12-31" }]) {
    assert.equal(fundamentalScores({ ...row, growth: { ...metrics, ...patch } }, "2026-10-09", "2026-10-09", now).growth.score, null);
  }
  assert.equal(fundamentalScores({ ...row, growth: { ...metrics, publicDate: "2026-10-13" } }, "2026-10-09", "2026-10-09", now).growth.score, null);
});
test("automatic Value uses seven-day quote age and preserves negative-ratio guard", () => {
  assert.equal(fundamentalScores({ ...row, value: { ...row.value!, observedAt: "2026-09-30T00:00:00Z" } }, "2026-10-09", "2026-10-09", now).value.score, null);
  assert.equal(fundamentalScores({ ...row, value: { ...row.value!, date: "2026-10-01" } }, "2026-10-09", "2026-10-09", now).value.score, null);
  assert.equal(fundamentalScores({ ...row, value: { ...row.value!, pe: -2 } }, "2026-10-09", "2026-10-09", now).value.score, null);
});
