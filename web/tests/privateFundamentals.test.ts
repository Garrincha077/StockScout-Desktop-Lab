import { test } from "node:test";
import assert from "node:assert/strict";
import { ryanValueScore, annualGrowth, parseFmpImport, mergePrivateFmp, validPrivateFmp, PRIVATE_FMP_KEY, PRIVATE_VALUE_KEY, type Income, type ValueInput } from "../src/lib/privateFundamentals.ts";
import { createWorkspaceBackup, parseWorkspaceBackup, validateWorkspaceEntry } from "../src/lib/personalWorkspace.ts";
const session = "2026-10-09";
const input: ValueInput = { ticker: "AAPL", date: session, source: "Dated statement", pe: 15, pb: 1.5, fcfYieldPct: 5, debtEquityPct: 50 };
test("Ryan value thresholds and weights reproduce the source formula", () => {
  assert.equal(ryanValueScore(input, session).score, 100);
  assert.equal(ryanValueScore({ ...input, pe: 30, pb: 3, fcfYieldPct: 2.5, debtEquityPct: 100 }, session).score, 45);
  assert.equal(ryanValueScore({ ...input, pe: 50, pb: 5, fcfYieldPct: 0, debtEquityPct: 200 }, session).score, 0);
  assert.equal(ryanValueScore({ ...input, pe: 75, pb: 6, fcfYieldPct: -1, debtEquityPct: 300 }, session).score, 0);
});
test("missing, negative-equity and expired inputs cannot produce a complete score", () => {
  for (const change of [{ pe: null }, { pe: -1 }, { pb: 0 }, { debtEquityPct: -5 }, { date: "2026-10-10" }, { date: "2026-09-08" }]) assert.equal(ryanValueScore({ ...input, ...change }, session).score, null);
  assert.equal(ryanValueScore({ ...input, pe: null }, session).coverage, 60);
  assert.equal(ryanValueScore({ ...input, date: "2026-09-09" }, session).score, 100);
});
const income = (periodEnd: string, revenue: number, epsDiluted: number, currency = "USD"): Income => ({ ticker: "AAPL", periodEnd, publicDate: periodEnd.slice(0, 4) + "-12-01", currency, revenue, epsDiluted, netIncome: 10, grossProfit: 40, operatingIncome: 20 });
test("annual growth uses consecutive filed periods and handles losses without invented growth", () => {
  const rows = [income("2025-09-30", 120, 3), income("2024-09-30", 100, 2)];
  const metrics = annualGrowth(rows, session);
  assert.ok(Math.abs(metrics.revenueYoY! - 20) < 1e-9);
  assert.equal(metrics.epsYoY, 50);
  assert.equal(annualGrowth([rows[0], { ...rows[1], epsDiluted: -2 }], session).epsYoY, null);
  assert.equal(annualGrowth([rows[0], { ...rows[1], epsDiluted: -2 }], session).epsTurnaround, true);
  for (const prior of [{ ...rows[1], currency: "EUR" }, { ...rows[1], periodEnd: "2023-09-30" }]) assert.equal(annualGrowth([rows[0], prior], session).revenueYoY, null);
  assert.equal(annualGrowth([{ ...rows[0], publicDate: "2026-10-10" }, rows[1]], session).revenueYoY, null);
  assert.equal(annualGrowth([{ ...rows[0], publicDate: null }], session).latest, undefined);
});
const payload = { schemaVersion: "stockscout-fmp-private/v1", publicationPolicy: "private_browser_only", sessionDate: session, generatedAt: "2026-10-11T10:00:00Z", apikey: "should-never-survive", rows: [{ ticker: "AAPL", profile: { status: "ready", fetchedAt: "2026-10-11T10:00:00Z", value: { ticker: "AAPL", name: "Apple", ipoDate: "1980-12-12", currency: "USD", marketCap: 123, sector: null, industry: null, apikey: "secret-extra" } }, income: { status: "missing", fetchedAt: null, value: null } }] };
test("private imports strip unknown fields and backup validators reject hidden credentials", () => {
  const data = parseFmpImport(JSON.stringify(payload));
  assert.ok(validPrivateFmp(data));
  assert.ok(!JSON.stringify(data).includes("apikey"));
  assert.ok(!JSON.stringify(data).includes("secret-extra"));
  assert.ok(validateWorkspaceEntry(PRIVATE_FMP_KEY, JSON.stringify(data)));
  assert.ok(!validateWorkspaceEntry(PRIVATE_FMP_KEY, JSON.stringify({ ...data, apiKey: "unsafe" })));
  assert.ok(validateWorkspaceEntry(PRIVATE_VALUE_KEY, JSON.stringify({ version: 1, rows: [input] })));
  assert.throws(() => parseFmpImport(JSON.stringify({ ...payload, rows: [...payload.rows, ...payload.rows] })));
  const values = new Map([[PRIVATE_FMP_KEY, JSON.stringify(data)], [PRIVATE_VALUE_KEY, JSON.stringify({ version: 1, rows: [input] })]]);
  const storage = { length: values.size, key: (i: number) => [...values.keys()][i] ?? null, getItem: (k: string) => values.get(k) ?? null, setItem: (k: string, v: string) => { values.set(k, v); }, removeItem: (k: string) => { values.delete(k); } };
  assert.deepEqual(parseWorkspaceBackup(JSON.stringify(createWorkspaceBackup(storage))).entries, createWorkspaceBackup(storage).entries);
});
test("partial imports preserve unfetched observations and honor newer failures without changing value inputs", () => {
  const prior = parseFmpImport(JSON.stringify(payload));
  const blank = { status: "missing", fetchedAt: null, value: null };
  const incoming = { ...prior, rows: [{ ticker: "AAPL", profile: blank, income: blank }] };
  assert.deepEqual(mergePrivateFmp(prior, incoming).rows, prior.rows);
  const denied = { ...prior, rows: [{ ...prior.rows[0], profile: { ...blank, status: "plan_unavailable", fetchedAt: "2026-10-12T10:00:00Z" } }] };
  assert.equal(mergePrivateFmp(prior, denied).rows[0].profile.status, "plan_unavailable");
  assert.equal(mergePrivateFmp(prior, denied).rows[0].profile.value, null);
});
