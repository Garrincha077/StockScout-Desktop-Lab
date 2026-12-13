import { test } from "node:test";
import assert from "node:assert/strict";
import { withPersonalHyStress, LEGACY_STRESS_TIERS } from "../src/lib/personalMarketStress.ts";

const source = (rsi: number, vix: number) => ({ weekly_rsi: rsi, vix, hy_spread: null, level: 0, rule_tiers: LEGACY_STRESS_TIERS, components: { weekly_rsi: { value: rsi, observed_at: "2026-10-08", status: "fresh", source: "SPY" }, vix: { value: vix, observed_at: "2026-10-08", status: "fresh", source: "vix" }, hy_spread: { value: null, status: "restricted" } } });

test("private HY follows recorded stress tiers without mutating the public snapshot", () => {
  const publicData = source(30, 40);
  const result = withPersonalHyStress(publicData, { date: "2026-10-08", value: 8, source: "manual" }, "2026-10-08");
  assert.equal(result?.level, 3);
  assert.equal(result?.data_status, "complete");
  assert.equal(publicData.hy_spread, null);
  assert.equal(withPersonalHyStress(source(32, 30), { date: "2026-10-08", value: 2, source: "manual" }, "2026-10-08")?.level, 2);
  assert.equal(withPersonalHyStress(source(39, 24), { date: "2026-10-08", value: 4.5, source: "manual" }, "2026-10-08")?.level, 1);
  assert.equal(withPersonalHyStress(source(50, 15), { date: "2026-10-08", value: 8, source: "manual" }, "2026-10-08")?.level, 0);
});

test("future personal readings cannot alter historical market stress; old data and proxies stay provisional", () => {
  const data = source(30, 40);
  assert.equal(withPersonalHyStress(data, { date: "2026-10-09", value: 8, source: "manual" }, "2026-10-08"), data);
  assert.equal(withPersonalHyStress(data, { date: "2026-09-01", value: 8, source: "manual" }, "2026-10-08")?.level_provisional, true);
  const proxy = { ...data, components: { ...data.components, vix: { ...data.components.vix, source: "realized_proxy" } } };
  assert.equal(withPersonalHyStress(proxy, { date: "2026-10-08", value: 8, source: "fred_csv" }, "2026-10-08")?.level_provisional, true);
  assert.equal(withPersonalHyStress({ weekly_rsi: 30, vix: 40 }, { date: "2026-10-08", value: 8, source: "manual" }, "2026-10-08")?.level_provisional, true);
});

test("the recorded scan's rule tiers take precedence over legacy defaults", () => {
  const data = { ...source(50, 15), rule_tiers: [{ level: 1, rsi_max: 60, vix_min: 10, hy_min: 5, required: 2 }] };
  assert.equal(withPersonalHyStress(data, { date: "2026-10-08", value: 2, source: "manual" }, "2026-10-08")?.level, 1);
});
