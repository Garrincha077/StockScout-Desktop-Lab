import { test } from "node:test";
import assert from "node:assert/strict";

import { changeRunHref, decodeRunId, displayRunLabel, encodeRunId, runHref, weightTotal, weightsMatch } from "../src/lib/runs.ts";

test("displayRunLabel formats original and versioned runs", () => {
  assert.equal(displayRunLabel("2026-05-29"), "29.5.2026.");
  assert.equal(displayRunLabel("2026-05-29 (2)"), "29.5.2026. (2)");
  assert.equal(displayRunLabel("2026-05-29%20%282%29"), "29.5.2026. (2)");
  assert.equal(displayRunLabel("not-a-run"), "not-a-run");
});

test("run id helpers normalize encoded versioned runs", () => {
  assert.equal(decodeRunId("2026-05-29%2520%25282%2529"), "2026-05-29 (2)");
  assert.equal(encodeRunId("2026-05-29 (2)"), "2026-05-29%20%282%29");
  assert.equal(runHref("2026-05-29%20%282%29", "/stages"), "/runs/2026-05-29%20%282%29/stages");
});

test("weight helpers total and compare floating point weights", () => {
  assert.equal(weightTotal({ a: 0.1, b: 0.25, c: 0.65 }), 1);
  assert.equal(weightsMatch({ a: 0.1 }, { a: 0.10001 }), true);
  assert.equal(weightsMatch({ a: 0.1 }, { a: 0.2 }), false);
});

test("session navigation retains the tab and filters across versioned runs", () => {
  assert.equal(changeRunHref("2026-11-19 (2)", "/runs/2026-11-13/groups", "sort=s2&method=blend"),
    "/runs/2026-11-19%20%282%29/groups?sort=s2&method=blend");
  assert.equal(changeRunHref("2026-11-19", "/runs/2026-11-13/DUK", "from=%2Fruns%2F2026-11-13"),
    "/runs/2026-11-19/DUK");
});
