import test from "node:test";
import assert from "node:assert/strict";
import { rankGroups } from "../src/lib/groupRanks.ts";
import type { GroupRsRow, SectorBreadth } from "../src/lib/types.ts";

const rs = (group: string, rank: number, count: number, median_rs: number): GroupRsRow =>
  ({ group, level: "sector", rank, count, median_rs, mean_rs: 50, max_rs: 99, top: [] });
const stages = (sector: string | null, s2: number, total: number): SectorBreadth =>
  ({ sector, total, counts: { 1: total - s2, 2: s2, 3: 0, 4: 0 }, health: null });

test("RS and S2 rank their own populations and retain the original denominators", () => {
  const groups = [rs("Technology", 5, 716, 50.4), rs("Utilities", 1, 99, 60.7)];
  const coverage = [stages("Utilities", 5, 100), stages("Technology", 148, 728), stages(null, 9, 10), stages("Small", 0, 2)];
  const byRs = rankGroups(groups, coverage, "rs");
  assert.deepEqual(byRs.map(r => [r.name, r.rank]), [["Utilities", 1], ["Technology", 5]]);
  const byS2 = rankGroups(groups, coverage, "s2");
  assert.deepEqual(byS2.map(r => r.name), ["Technology", "Utilities", "Small"]);
  assert.equal(byS2[0].rs?.count, 716);
  assert.equal(byS2[0].breadth?.total, 728);
  assert.equal(byS2[2].rs, undefined);
  assert.equal(rankGroups(groups, [], "rs")[0].breadth, undefined);
});

test("S2 ranks unrounded shares, resolves ties by name and omits empty sectors", () => {
  const coverage = [stages("A", 201, 2004), stages("Z", 101, 1006), stages("C", 1, 10), stages("B", 5, 50), stages("Empty", 0, 0)];
  assert.deepEqual(rankGroups([], coverage, "s2").map(row => row.name), ["Z", "A", "B", "C"]);
});
