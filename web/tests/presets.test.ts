/**
 * Unit tests for the built-in strategy presets (trader screens). Validates that
 * every preset is well-formed and that a few representative presets match the
 * kind of row they are meant to surface. Run with:
 *
 *   node --test tests/
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import { BUILTIN_SCREENS } from "../src/lib/screener/savedScreens.ts";
import { matchRow, countConditions, isEmptyGroup } from "../src/lib/screener/filters.ts";

function byId(id: string) {
  const s = BUILTIN_SCREENS.find((x) => x.id === id);
  assert.ok(s, `preset ${id} exists`);
  return s!;
}

test("built-in presets: unique ids, non-empty filters, well-formed", () => {
  const ids = new Set<string>();
  for (const s of BUILTIN_SCREENS) {
    assert.equal(ids.has(s.id), false, `duplicate id ${s.id}`);
    ids.add(s.id);
    assert.equal(typeof s.name, "string");
    assert.ok(s.name.length > 0, `${s.id} has a name`);
    assert.equal(s.builtin, true, `${s.id} is builtin`);
    assert.equal(isEmptyGroup(s.filter), false, `${s.id} filter is not empty`);
    assert.ok(countConditions(s.filter) > 0, `${s.id} has conditions`);
    assert.ok(Array.isArray(s.columns) && s.columns.every((c) => typeof c === "string"));
    assert.ok(Array.isArray(s.sorting) && s.sorting.every((r) => typeof r.id === "string" && typeof r.desc === "boolean"));
  }
});

test("built-in presets: matchRow never throws on a sparse row", () => {
  const sparse = { ticker: "AAA" };
  for (const s of BUILTIN_SCREENS) {
    assert.equal(typeof matchRow(sparse, s.filter), "boolean", `${s.id} evaluates to a boolean`);
  }
});

test("Minervini Trend Template matches a strong trend row, rejects a weak one", () => {
  const screen = byId("builtin_minervini_trend");
  const strong = { primary_setup: "minervini", rs_rating: 92, distance_to_52w_high_pct: -8 };
  const weak = { primary_setup: "minervini", rs_rating: 40, distance_to_52w_high_pct: -8 };
  const farFromHigh = { primary_setup: "minervini", rs_rating: 92, distance_to_52w_high_pct: -40 };
  assert.equal(matchRow(strong, screen.filter), true);
  assert.equal(matchRow(weak, screen.filter), false);
  assert.equal(matchRow(farFromHigh, screen.filter), false);
});

test("Qullamaggie Episodic Pivot matches a gap+volume row", () => {
  const screen = byId("builtin_qullamaggie_ep");
  const ep = { ret_1d_pct: 9, rvol_today: 4, avg_dollar_volume_50d: 50_000_000 };
  const quiet = { ret_1d_pct: 1, rvol_today: 1.1, avg_dollar_volume_50d: 50_000_000 };
  assert.equal(matchRow(ep, screen.filter), true);
  assert.equal(matchRow(quiet, screen.filter), false);
});

test("Weinstein Stage 2 requires stage 2 + volume + Mansfield RS", () => {
  const screen = byId("builtin_weinstein_stage2");
  const ok = { weinstein_stage: 2, weinstein_substage: "2A_fresh_breakout", mansfield_rs: 0.5, weekly_breakout_rvol: 1.8, weinstein_ext_pct: 6 };
  const noVol = { ...ok, weekly_breakout_rvol: 1.0 };
  const stage1 = { ...ok, weinstein_stage: 1 };
  assert.equal(matchRow(ok, screen.filter), true);
  assert.equal(matchRow(noVol, screen.filter), false);
  assert.equal(matchRow(stage1, screen.filter), false);
});
