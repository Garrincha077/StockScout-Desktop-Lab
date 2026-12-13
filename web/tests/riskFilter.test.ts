/**
 * The risk filter has to account for every name, in both directions.
 *
 * A run produces two files. `candidates.json` holds what survived, some of it
 * flagged `elevated`; `excluded.json` holds what policy removed outright, and
 * the two sets do not overlap at all. On 2026-07-31 that was 2,097 candidates
 * (40 of them elevated) against 17 excluded — every one of the 17 an M&A
 * verdict, and every one of them removed correctly.
 *
 * Before this, "Only risky" showed the 40 and not the 17, so the exclusions
 * could not be audited from the screen at all. That matters because a takeover
 * pin *raises* the score — APGE scored 83.7 on an ADR of 0.25 % because a stock
 * frozen at the deal price reads as a perfect base — so a misfiring M&A verdict
 * would take high-scoring names and leave no trace anywhere in the UI.
 *
 *   node --test tests/
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import { isRisky, selectByRiskMode, type RiskMode } from "../src/lib/riskSelection.ts";
import type { CandidateRow } from "../src/lib/types.ts";

const row = (ticker: string, risk_level?: CandidateRow["risk_level"]) =>
  ({ ticker, risk_level }) as CandidateRow;

const CANDIDATES = [row("AAA", "none"), row("BBB", "elevated"), row("CCC", "none")];
const EXCLUDED = [row("APGE", "excluded"), row("ACA", "excluded")];

const tickers = (rows: CandidateRow[]) => rows.map((r) => r.ticker).sort();

test("isRisky: anything not 'none' counts, and a missing verdict does not", () => {
  assert.equal(isRisky(row("X", "elevated")), true);
  assert.equal(isRisky(row("X", "excluded")), true);
  assert.equal(isRisky(row("X", "none")), false);
  assert.equal(isRisky(row("X", undefined)), false);
});

test("excluded names reach 'only', which is the whole point", () => {
  const only = selectByRiskMode(CANDIDATES, EXCLUDED, "only", true);
  assert.deepEqual(tickers(only), ["ACA", "APGE", "BBB"]);
});

test("'hide' leaves out both the elevated and the excluded", () => {
  const hidden = selectByRiskMode(CANDIDATES, EXCLUDED, "hide", true);
  assert.deepEqual(tickers(hidden), ["AAA", "CCC"]);
});

test("hide and only partition all — no name is visible in neither", () => {
  const all = selectByRiskMode(CANDIDATES, EXCLUDED, "all", true);
  const hide = selectByRiskMode(CANDIDATES, EXCLUDED, "hide", true);
  const only = selectByRiskMode(CANDIDATES, EXCLUDED, "only", true);

  assert.equal(hide.length + only.length, all.length);
  assert.deepEqual(tickers([...hide, ...only]), tickers(all));
});

test("a run predating risk_level is passed through untouched in every mode", () => {
  // `available` false: the control says so rather than filtering on a field
  // that isn't there, which would read as "this run is clean".
  const legacy = [row("AAA"), row("BBB")];
  for (const mode of ["hide", "all", "only"] as RiskMode[]) {
    assert.deepEqual(tickers(selectByRiskMode(legacy, [], mode, false)), ["AAA", "BBB"]);
  }
});

test("no excluded file (an older run) still behaves", () => {
  const only = selectByRiskMode(CANDIDATES, [], "only", true);
  assert.deepEqual(tickers(only), ["BBB"]);
  const all = selectByRiskMode(CANDIDATES, [], "all", true);
  assert.equal(all.length, 3);
});
