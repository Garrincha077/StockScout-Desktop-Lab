/**
 * Unit tests for the pure screener/chart logic. Run with Node's built-in test
 * runner + native TypeScript type-stripping (Node ≥ 22) — no extra deps:
 *
 *   node --test tests/
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  type FilterGroup,
  matchRow,
  matchCondition,
  isEmptyGroup,
  countConditions,
  emptyGroup,
  newCondition,
} from "../src/lib/screener/filters.ts";
import { toWeekly, computeRsLine } from "../src/lib/chart.ts";

// --- matchCondition --------------------------------------------------------

test("matchCondition: numeric operators", () => {
  const row = { rs: 90, ext: -3 };
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "gte", value: 90 }), true);
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "gt", value: 90 }), false);
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "lte", value: 90 }), true);
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "lt", value: 100 }), true);
  assert.equal(matchCondition(row, { id: "1", field: "ext", op: "between", min: -5, max: 0 }), true);
  assert.equal(matchCondition(row, { id: "1", field: "ext", op: "between", min: -2, max: 0 }), false);
});

test("matchCondition: missing values fail positive ops, pass is_unset", () => {
  const row = { rs: null as number | null };
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "gte", value: 1 }), false);
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "is_set" }), false);
  assert.equal(matchCondition(row, { id: "1", field: "rs", op: "is_unset" }), true);
  assert.equal(matchCondition(row, { id: "1", field: "missing", op: "is_unset" }), true);
});

test("matchCondition: bool + enum membership", () => {
  const row = { pocket: true, sector: "Technology" };
  assert.equal(matchCondition(row, { id: "1", field: "pocket", op: "is_true" }), true);
  assert.equal(matchCondition(row, { id: "1", field: "pocket", op: "is_false" }), false);
  assert.equal(matchCondition(row, { id: "1", field: "sector", op: "in", values: ["Technology", "Energy"] }), true);
  assert.equal(matchCondition(row, { id: "1", field: "sector", op: "not_in", values: ["Energy"] }), true);
});

// --- matchGroup / matchRow -------------------------------------------------

test("matchGroup: ALL vs ANY", () => {
  const row = { rs: 95, ext: -10 };
  const all: FilterGroup = {
    id: "g", logic: "ALL", groups: [],
    conditions: [
      { id: "a", field: "rs", op: "gte", value: 90 },
      { id: "b", field: "ext", op: "gte", value: -5 },
    ],
  };
  const any: FilterGroup = { ...all, logic: "ANY" };
  assert.equal(matchRow(row, all), false); // ext fails
  assert.equal(matchRow(row, any), true); // rs passes
});

test("matchGroup: nested groups", () => {
  // rs>=80 AND (ext>=-5 OR pocket)
  const filter: FilterGroup = {
    id: "g0", logic: "ALL",
    conditions: [{ id: "c1", field: "rs", op: "gte", value: 80 }],
    groups: [{
      id: "g1", logic: "ANY", groups: [],
      conditions: [
        { id: "c2", field: "ext", op: "gte", value: -5 },
        { id: "c3", field: "pocket", op: "is_true" },
      ],
    }],
  };
  assert.equal(matchRow({ rs: 85, ext: -10, pocket: true }, filter), true);
  assert.equal(matchRow({ rs: 85, ext: -2, pocket: false }, filter), true);
  assert.equal(matchRow({ rs: 85, ext: -10, pocket: false }, filter), false);
  assert.equal(matchRow({ rs: 70, ext: -2, pocket: true }, filter), false);
});

test("empty group matches everything; helpers", () => {
  const g = emptyGroup("ALL");
  assert.equal(isEmptyGroup(g), true);
  assert.equal(matchRow({ anything: 1 }, g), true);
  g.conditions.push(newCondition("rs", "gte"));
  assert.equal(isEmptyGroup(g), false);
  assert.equal(countConditions(g), 1);
});

// --- chart: toWeekly -------------------------------------------------------

test("toWeekly aggregates a week (open=first, high=max, low=min, close=last, vol=sum)", () => {
  // Mon–Fri of the same ISO week (2024-01-01 is a Monday).
  const daily = [
    { time: "2024-01-01", open: 10, high: 12, low: 9, close: 11, volume: 100 },
    { time: "2024-01-02", open: 11, high: 15, low: 10, close: 14, volume: 200 },
    { time: "2024-01-05", open: 14, high: 16, low: 8, close: 13, volume: 300 },
  ];
  const wk = toWeekly(daily);
  assert.equal(wk.length, 1);
  assert.deepEqual(
    { o: wk[0].open, h: wk[0].high, l: wk[0].low, c: wk[0].close, v: wk[0].volume, t: wk[0].time },
    { o: 10, h: 16, l: 8, c: 13, v: 600, t: "2024-01-05" }
  );
});

test("toWeekly splits across week boundaries", () => {
  const daily = [
    { time: "2024-01-04", open: 1, high: 2, low: 1, close: 2, volume: 10 }, // week 1
    { time: "2024-01-08", open: 2, high: 3, low: 2, close: 3, volume: 20 }, // week 2 (next Mon)
  ];
  const wk = toWeekly(daily);
  assert.equal(wk.length, 2);
  assert.equal(wk[0].close, 2);
  assert.equal(wk[1].close, 3);
});

// --- chart: computeRsLine --------------------------------------------------

test("computeRsLine = ticker/benchmark, aligned by date, skips gaps", () => {
  const bars = [
    { time: "2024-01-01", open: 0, high: 0, low: 0, close: 100, volume: 0 },
    { time: "2024-01-02", open: 0, high: 0, low: 0, close: 110, volume: 0 },
    { time: "2024-01-03", open: 0, high: 0, low: 0, close: 120, volume: 0 },
  ];
  const spy = [
    { time: "2024-01-01", open: 0, high: 0, low: 0, close: 50, volume: 0 },
    { time: "2024-01-03", open: 0, high: 0, low: 0, close: 60, volume: 0 },
  ];
  const rs = computeRsLine(bars, spy);
  assert.equal(rs.length, 2); // 01-02 has no SPY bar
  assert.equal(rs[0].time, "2024-01-01");
  assert.equal(rs[0].value, 2); // 100/50
  assert.equal(rs[1].value, 2); // 120/60
});
