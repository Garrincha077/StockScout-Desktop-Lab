import test from "node:test";
import assert from "node:assert/strict";
import { filterEtfQuality } from "../src/lib/etfQuality.ts";

const rows = [
  { ticker: "FRESH", last_bar: "2026-10-09", data_status: "fresh" },
  { ticker: "OLD", last_bar: "2026-07-23", data_status: "stale" },
  { ticker: "UNKNOWN", last_bar: null },
  { ticker: "WRONG_DATE", last_bar: "2026-10-08", data_status: "fresh" },
];

test("fresh ETF review requires a dated observation for the selected completed session", () => {
  assert.deepEqual(filterEtfQuality(rows, "2026-10-09 (1)", "2026-10-09", "fresh").map(r => r.ticker), ["FRESH"]);
  assert.deepEqual(filterEtfQuality(rows, "2026-10-09", undefined, "fresh"), []);
});

test("a historical ETF view never silently uses the newer common cohort", () => {
  assert.deepEqual(filterEtfQuality(rows, "2026-10-08", "2026-10-09", "fresh"), []);
});

test("stale and unknown ETF inputs remain inspectable without entering the fresh view", () => {
  assert.deepEqual(filterEtfQuality(rows, "2026-10-09", "2026-10-09", "stale").map(r => r.ticker), ["OLD", "UNKNOWN", "WRONG_DATE"]);
  assert.equal(filterEtfQuality(rows, "2026-10-09", "2026-10-09", "all"), rows);
});
