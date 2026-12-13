import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveChartLabelMode } from "../src/lib/chartLabels.ts";

test("automatic chart labels follow the phone/desktop breakpoint", () => {
  assert.equal(resolveChartLabelMode("auto", false), "compact");
  assert.equal(resolveChartLabelMode("auto", true), "full");
});

test("explicit label preferences survive a viewport change", () => {
  for (const desktop of [false, true]) {
    assert.equal(resolveChartLabelMode("compact", desktop), "compact");
    assert.equal(resolveChartLabelMode("full", desktop), "full");
  }
});

test("invalid or absent saved preferences use automatic labels", () => {
  for (const value of [null, undefined, "old", 0, {}]) {
    assert.equal(resolveChartLabelMode(value, false), "compact");
    assert.equal(resolveChartLabelMode(value, true), "full");
  }
});
