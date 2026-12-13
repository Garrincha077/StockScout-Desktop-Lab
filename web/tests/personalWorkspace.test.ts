import { test } from "node:test";
import assert from "node:assert/strict";
import { parseReviews, upsertReview, reviewNeighbors, REVIEW_KEY } from "../src/lib/personalReview.ts";
import { createWorkspaceBackup, parseWorkspaceBackup, replacePersonalWorkspace, summarizeWorkspace, WORKSPACE_SCHEMA, WATCHLIST_KEY, DRAWINGS_KEY, SCREENS_KEY, workspaceKeyAllowed } from "../src/lib/personalWorkspace.ts";
import { parsePersonalHyCsv, eligiblePersonalHy, mergePersonalHy, validHyReading, validIsoDate, PERSONAL_HY_KEY } from "../src/lib/personalHy.ts";
import { CONDITION_KEY, evaluatePriceCondition, evaluateDrawingCondition, mergeCheckEvents, checksToEvents, validFilterGroup } from "../src/lib/localConditions.ts";
import type { PriceAlert, AlertEvent } from "../src/lib/alerts.ts";
import type { OhlcvBar } from "../src/lib/types.ts";
import { SWING_SETTINGS_KEY, SWING_PRESETS_KEY, defaultSwingRules } from "../src/lib/swing.ts";
import { CHART_LABELS_KEY } from "../src/lib/chartLabels.ts";

class MemoryStorage {
  values = new Map<string, string>();
  failNext = false;
  get length() { return this.values.size; }
  key(index: number) { return [...this.values.keys()][index] ?? null; }
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, value: string) { if (this.failNext) { this.failNext = false; throw new Error("quota"); } this.values.set(key, value); }
  removeItem(key: string) { this.values.delete(key); }
}
const date = "2026-10-08";
const review = { ticker: "PAG", status: "wait" as const, note: "Wait for weekly close", runId: date, savedAt: "2026-10-09T10:00:00Z" };
const group = { id: "root", logic: "ALL" as const, conditions: [{ id: "rs", field: "rs_rating", op: "gte" as const, value: 90 }], groups: [] };
function seeded() {
  const storage = new MemoryStorage();
  storage.setItem(WATCHLIST_KEY, JSON.stringify([{ id: "wl_core", name: "Weekly bases", tickers: ["PAG"], items: [{ ticker: "PAG", note: "Retest", tags: ["base"] }] }]));
  storage.setItem(REVIEW_KEY, JSON.stringify({ version: 1, reviews: [review] }));
  storage.setItem(DRAWINGS_KEY, JSON.stringify([{ id: "d1", ticker: "PAG", type: "horizontal", points: [{ time: date, price: 150 }] }]));
  storage.setItem(SCREENS_KEY, JSON.stringify([{ id: "s1", name: "Leaders", filter: group, columns: ["ticker"], sorting: [{ id: "rs_rating", desc: true }] }]));
  storage.setItem(CONDITION_KEY, JSON.stringify({ version: 1, price: [{ id: "p1", ticker: "PAG", price: 150, operator: "crossing_up", enabled: true }], screen: [], drawing: [], watchlist: [] }));
  storage.setItem(PERSONAL_HY_KEY, JSON.stringify({ version: 1, readings: [{ date, value: 3.25, source: "manual" }] }));
  storage.setItem("scout:chart:weekly:v2", "true");
  storage.setItem("scout:risk-filter", '"all"');
  storage.setItem("access_token", "do-not-copy");
  return storage;
}

test("explicit reviews parse without inventing decisions or recording a new visit", () => {
  assert.deepEqual(parseReviews(null).reviews, []);
  assert.deepEqual(parseReviews(JSON.stringify({ version: 1, reviews: [review, { ...review, status: "buy" }, { ...review, ticker: "MSFT", note: 123 }] })).reviews, [review]);
  const parsed = parseReviews(JSON.stringify({ version: 1, reviews: [review] }));
  assert.equal(parsed.reviews[0].savedAt, review.savedAt);
  assert.equal(upsertReview(parsed, { ...review, status: "accepted" }).reviews.length, 1);
  assert.equal(upsertReview(parsed, { ...review, status: "accepted" }).reviews[0].status, "accepted");
});

test("review navigation respects visible queue order and does not wrap boundaries", () => {
  assert.deepEqual(reviewNeighbors(["MSFT", "PAG", "PAG", "AAPL"], "PAG"), { index: 1, count: 3, previous: "MSFT", next: "AAPL" });
  assert.equal(reviewNeighbors(["PAG", "MSFT"], "PAG").previous, null);
  assert.equal(reviewNeighbors(["PAG", "MSFT"], "MSFT").next, null);
  assert.equal(reviewNeighbors(["PAG"], "UNKNOWN").index, -1);
});

test("backups retain versioned report preferences and review drafts independently of saved decisions", () => {
  const storage = new MemoryStorage();
  storage.setItem("scout:view:2026-10-09 (1):screener:bucket", '"all"');
  storage.setItem("scout:screener:2026-10-09 (1):filter", JSON.stringify(group));
  storage.setItem("scout:view:macro:window", '"3M"');
  storage.setItem("scout:view:etfs:stage", '"2"');
  storage.setItem("scout:view:etfs:freshness", '"stale"');
  storage.setItem("scout:review-draft:PAG", JSON.stringify({ status: "wait", note: "Unconfirmed draft" }));
  const backup = createWorkspaceBackup(storage);
  const target = new MemoryStorage();
  replacePersonalWorkspace(target, backup);
  assert.equal(target.length, 6);
  assert.equal(target.getItem("scout:view:etfs:freshness"), '"stale"');
  assert.equal(target.getItem(REVIEW_KEY), null);
  assert.equal(upsertReview({ version: 1, reviews: [] }, { ...review, runId: "2026-10-09 (1)" }).reviews.length, 1);
});

test("backup roundtrip preserves all personal categories and never includes unrelated credentials", () => {
  const backup = createWorkspaceBackup(seeded(), "2026-10-09T10:00:00Z");
  assert.equal(backup.entries.access_token, undefined);
  assert.deepEqual(summarizeWorkspace(backup), { watchlists: 1, tickers: 1, drawings: 1, screens: 1, reviews: 1, conditions: 1, hyReadings: 1, privateFundamentals: 0, preferences: 2 });
  const target = new MemoryStorage(); target.setItem("access_token", "leave-alone");
  replacePersonalWorkspace(target, parseWorkspaceBackup(JSON.stringify(backup)));
  assert.equal(target.getItem("access_token"), "leave-alone");
  assert.equal(target.getItem(REVIEW_KEY), backup.entries[REVIEW_KEY]);
  assert.equal(target.getItem(DRAWINGS_KEY), backup.entries[DRAWINGS_KEY]);
});

test("chart label modes and personal Swing rules survive a validated backup roundtrip", () => {
  const storage = new MemoryStorage();
  const rules = { ...defaultSwingRules("rvol2_up"), minPrice: 8, minRvol20: 2.5 };
  storage.setItem(CHART_LABELS_KEY, '"compact"');
  storage.setItem(SWING_SETTINGS_KEY, JSON.stringify({ version: 1, selectedPresetId: "rvol2_up", overrides: { rvol2_up: rules } }));
  storage.setItem(SWING_PRESETS_KEY, JSON.stringify([{ id: "personal1", name: "My volume", presetId: "rvol2_up", rules }]));
  const backup = createWorkspaceBackup(storage);
  const target = new MemoryStorage(); replacePersonalWorkspace(target, backup);
  for (const key of [CHART_LABELS_KEY, SWING_SETTINGS_KEY, SWING_PRESETS_KEY]) assert.equal(target.getItem(key), storage.getItem(key));
  assert.throws(() => parseWorkspaceBackup(JSON.stringify({ ...backup, entries: { [CHART_LABELS_KEY]: '"hidden"' } })), /invalid personal data/);
  assert.throws(() => parseWorkspaceBackup(JSON.stringify({ ...backup, entries: { [SWING_SETTINGS_KEY]: JSON.stringify({ version: 1, selectedPresetId: "unknown", overrides: {} }) } })), /invalid personal data/);
});

test("import rejects unknown keys, corrupt filters and schema before any replacement", () => {
  const bad = (entries: Record<string, string>) => JSON.stringify({ schema: WORKSPACE_SCHEMA, exportedAt: "2026-10-09T10:00:00Z", entries });
  assert.throws(() => parseWorkspaceBackup(bad({ OPENAI_API_KEY: "secret" })), /unsupported key/);
  assert.throws(() => parseWorkspaceBackup(bad({ [SCREENS_KEY]: JSON.stringify([{ id: "s", name: "Bad", filter: { conditions: null }, columns: [], sorting: [] }]) })), /invalid personal data/);
  assert.throws(() => parseWorkspaceBackup(JSON.stringify({ schema: "other", exportedAt: date, entries: {} })), /workspace v1/);
  assert.equal(workspaceKeyAllowed("scout:token"), false);
  assert.equal(workspaceKeyAllowed("scout:table:screener:2026-10-08:selected"), true);
});

test("prototype-shaped data is rejected without polluting objects", () => {
  const raw = JSON.stringify({ schema: WORKSPACE_SCHEMA, exportedAt: "2026-10-09T10:00:00Z", entries: { "scout.rr.account": '{"__proto__":{"polluted":true}}' } });
  assert.throws(() => parseWorkspaceBackup(raw), /invalid personal data/);
  assert.equal(({} as Record<string, unknown>).polluted, undefined);
});

test("quota failure rolls replacement back and leaves unrelated storage intact", () => {
  const source = createWorkspaceBackup(seeded());
  const target = new MemoryStorage(); target.setItem(REVIEW_KEY, JSON.stringify({ version: 1, reviews: [] })); target.setItem("access_token", "stay");
  const previous = [...target.values]; target.failNext = true;
  assert.throws(() => replacePersonalWorkspace(target, source), /Previous personal workspace was restored/);
  assert.deepEqual([...target.values].sort(), previous.sort());
});

test("FRED CSV observes real missing values, percent units and sorted deduplicated dates", () => {
  const rows = parsePersonalHyCsv("observation_date,BAMLH0A0HYM2\n2026-10-08,3.25\n2026-10-07,.\n2026-10-06,\n2026-10-05,3.4\n2026-10-08,3.3");
  assert.deepEqual(rows, [{ date: "2026-10-05", value: 3.4, source: "fred_csv" }, { date: "2026-10-08", value: 3.3, source: "fred_csv" }]);
  assert.throws(() => parsePersonalHyCsv("DATE,BAMLH0A0HYM2\n2026-10-08,325"), /Invalid HY observation/);
  assert.throws(() => parsePersonalHyCsv("DATE,OTHER\n2026-10-08,3.25"), /BAMLH0A0HYM2/);
});

test("HY validates calendar dates and finite nonnegative percent values", () => {
  assert.equal(validIsoDate("2026-02-30"), false);
  assert.equal(validIsoDate("2024-02-29"), true);
  for (const value of [-1, NaN, Infinity, 101]) assert.equal(validHyReading({ date, value, source: "manual" }), false);
  assert.equal(validHyReading({ date, value: 0, source: "manual" }), true);
});

test("personal HY never selects a future observation for a historic snapshot", () => {
  const readings = mergePersonalHy([], [{ date: "2026-10-05", value: 3.4, source: "manual" }, { date: "2026-10-09", value: 5.1, source: "manual" }]).readings;
  assert.equal(eligiblePersonalHy(readings, date)?.value, 3.4);
  assert.equal(eligiblePersonalHy(readings, "2026-10-01"), null);
});

const priceAlert: PriceAlert = { id: "p", ticker: "PAG", price: 100, operator: "crossing_up", enabled: true };
const bar = (time: string, close: number, high = close + 2, low = close - 2): OhlcvBar => ({ time, close, open: close, high, low, volume: 100000 });

test("crossing uses previous close, exact selected session and excludes future bars", () => {
  assert.equal(evaluatePriceCondition(priceAlert, [bar("2026-10-07", 99), bar(date, 101), bar("2026-10-09", 80)], date, "2026-10-07").status, "matched");
  assert.equal(evaluatePriceCondition(priceAlert, [bar("2026-10-07", 101), bar(date, 102)], date, "2026-10-07").status, "not_met");
  assert.equal(evaluatePriceCondition(priceAlert, [bar("2026-10-07", 99)], date).status, "unavailable");
  assert.equal(evaluatePriceCondition(priceAlert, [bar(date, 101)], date).status, "unavailable");
});

test("touch uses full daily range while close condition uses close", () => {
  assert.equal(evaluatePriceCondition({ ...priceAlert, operator: "touch" }, [bar(date, 99, 102, 98)], date).status, "matched");
  assert.equal(evaluatePriceCondition({ ...priceAlert, operator: "greater_than" }, [bar(date, 99, 102, 98)], date).status, "not_met");
});

test("drawing crossing checks both dates against the sloping line and missing geometry fails closed", () => {
  const alert = { id: "d", ticker: "PAG", operator: "crossing_up" as const, enabled: true };
  const points = [{ time: "2026-10-06", price: 100 }, { time: date, price: 102 }];
  assert.equal(evaluateDrawingCondition(alert, [bar("2026-10-07", 100), bar(date, 103)], date, points, false, "2026-10-07").status, "matched");
  assert.equal(evaluateDrawingCondition(alert, [bar(date, 103)], date, []).status, "unavailable");
  assert.equal(evaluateDrawingCondition({ ...alert, operator: "touch" }, [bar(date, 103, 104, 101)], date, points, true).status, "matched");
});

test("manual events record matches only and deduplicate each condition / ticker / session", () => {
  const match = evaluatePriceCondition(priceAlert, [bar("2026-10-07", 99), bar(date, 101)], date, "2026-10-07");
  const unavailable = evaluatePriceCondition(priceAlert, [], date);
  const fresh = checksToEvents([match, unavailable], "2026-10-09T10:00:00Z");
  assert.equal(fresh.length, 1);
  assert.equal(mergeCheckEvents(fresh, fresh).length, 1);
  const another: AlertEvent = { ...fresh[0], ticker: "MSFT" };
  assert.equal(mergeCheckEvents(fresh, [another]).length, 2);
});

test("nested condition validation rejects invalid operators and excessive nesting", () => {
  assert.equal(validFilterGroup(group), true);
  assert.equal(validFilterGroup({ ...group, conditions: [{ id: "c", field: "price", op: "eval" }] }), false);
  let nested = group;
  for (let i = 0; i < 10; i++) nested = { ...group, groups: [nested] };
  assert.equal(validFilterGroup(nested), false);
});
