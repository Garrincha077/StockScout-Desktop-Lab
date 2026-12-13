import { test } from "node:test";
import assert from "node:assert/strict";
import { emptyConditions, evaluatePriceCondition, evaluateDrawingCondition, checksToEvents, reconcileCheckEvents } from "../src/lib/localConditions.ts";
import { filterEvidence, evaluateSnapshotConditions, type ConditionReader } from "../src/lib/conditionRunner.ts";
import type { OhlcvBar } from "../src/lib/types.ts";
import type { PriceAlert, DrawingAlert } from "../src/lib/alerts.ts";
import type { FilterGroup } from "../src/lib/screener/filters.ts";

const date = "2026-10-09", previous = "2026-10-08";
const bar = (time: string, close: number, low = close - 1, high = close + 1): OhlcvBar => ({ time, open: close, close, low, high, volume: 1000 });
const price: PriceAlert = { id: "p", ticker: "ABC", enabled: true, operator: "crossing_up", price: 10 };
const bars = [bar(previous, 9), bar(date, 11)];
const group = (field: string, op: "gte" | "not_in" = "gte"): FilterGroup => ({ id: "g", logic: "ALL", conditions: [{ id: "c", field, op, value: 5, values: ["bad"] }], groups: [] });
const reader = (overrides: Partial<ConditionReader> = {}): ConditionReader => ({ candidates: async () => [], excluded: async () => [], ohlcv: async () => bars, runStats: async () => ({ previousTradingSession: previous }), ...overrides });

test("price close, touch and crossings use completed current and exact previous sessions", () => {
  assert.equal(evaluatePriceCondition(price, bars, date, previous).status, "matched");
  assert.equal(evaluatePriceCondition({ ...price, operator: "crossing_down" }, bars, date, previous).status, "not_met");
  assert.equal(evaluatePriceCondition({ ...price, operator: "greater_than" }, bars, date).status, "matched");
  assert.equal(evaluatePriceCondition({ ...price, operator: "less_than" }, bars, date).status, "not_met");
  assert.equal(evaluatePriceCondition({ ...price, operator: "touch" }, bars, date).status, "matched");
  assert.equal(evaluatePriceCondition({ ...price, price: 12, operator: "touch" }, bars, date).status, "matched");
  assert.equal(evaluatePriceCondition(price, [bar("2026-10-07", 9), bar(date, 11)], date, previous).status, "unavailable");
  assert.equal(evaluatePriceCondition(price, bars, date, null).status, "unavailable");
  // A weekend is valid only when calendar metadata says Friday is preceding.
  assert.equal(evaluatePriceCondition(price, [bar(date, 9), bar("2026-10-12", 11)], "2026-10-12", date).status, "matched");
});

test("stale, future, duplicate and invalid daily evidence never produces a match", () => {
  const above = { ...price, operator: "greater_than" as const };
  for (const input of [[bar(previous, 12)], [bar("2026-10-12", 12)], [bar(date, 12), bar(date, 13)], [bar(date, 12, 13, 11)], [bar(date, NaN)], [bar(date, -1)]]) assert.equal(evaluatePriceCondition(above, input, date).status, "unavailable");
  assert.equal(evaluatePriceCondition(above, [...bars, bar("2026-10-12", 1)], date).status, "matched");
});

test("drawing lines and zones support positive and negative evidence without bridging gaps", () => {
  const drawing: DrawingAlert = { id: "d", ticker: "ABC", enabled: true, operator: "crossing_up", points: [{ time: previous, price: 10 }, { time: date, price: 10.5 }] };
  assert.equal(evaluateDrawingCondition(drawing, bars, date, drawing.points, false, previous).status, "matched");
  assert.equal(evaluateDrawingCondition({ ...drawing, operator: "crossing_down" }, bars, date, drawing.points, false, previous).status, "not_met");
  assert.equal(evaluateDrawingCondition(drawing, bars, date, drawing.points, false, "2026-10-07").status, "unavailable");
  const zone = [{ time: previous, price: 10 }, { time: date, price: 12 }];
  for (const operator of ["inside", "entering", "touch"] as const) assert.equal(evaluateDrawingCondition({ ...drawing, operator }, bars, date, zone, true, previous).status, "matched");
  for (const operator of ["outside", "exiting"] as const) assert.equal(evaluateDrawingCondition({ ...drawing, operator }, bars, date, zone, true, previous).status, "not_met");
});

test("nested ALL / ANY evidence preserves missing values, including negative filters", () => {
  assert.equal(filterEvidence({}, group("sector", "not_in")), null);
  assert.equal(filterEvidence({ sector: "good" }, group("sector", "not_in")), true);
  assert.equal(filterEvidence({ score: "Unavailable" }, group("score")), null);
  const all = { ...group("missing"), groups: [group("known")] };
  assert.equal(filterEvidence({ known: 1 }, all), false);
  assert.equal(filterEvidence({ known: 7 }, all), null);
  assert.equal(filterEvidence({ known: 7 }, { ...all, logic: "ANY" }), true);
  assert.equal(filterEvidence({ known: 1 }, { ...all, logic: "ANY" }), null);
});

test("disabled rules make no price requests; missing calendar blocks crossing only", async () => {
  const store = emptyConditions();
  store.price = [{ ...price, enabled: false }];
  assert.deepEqual(await evaluateSnapshotConditions(store, date, [], null, [], reader({ ohlcv: async () => { throw new Error("disabled must not request"); } })), []);
  store.price = [price, { ...price, id: "above", operator: "greater_than" }];
  const checks = await evaluateSnapshotConditions(store, date, [], null, [], reader({ runStats: async () => { throw new Error("calendar missing"); } }));
  assert.deepEqual(checks.map(c => c.status), ["unavailable", "matched"]);
});

test("screen and watchlist checks expose unknown fields, unavailable members and stale rows", async () => {
  const store = emptyConditions();
  store.screen = [{ id: "s", name: "Quality", enabled: true, filter: group("score") }];
  store.watchlist = [{ id: "w", name: "My list", enabled: true, watchlist_id: "l", filter: group("score") }];
  const checks = await evaluateSnapshotConditions(store, date, [{ id: "l", name: "List", tickers: ["ABC", "MISSING"] }], null, [], reader({ candidates: async () => [{ ticker: "ABC", score: 7, price: 10 }, { ticker: "UNKNOWN", score: null }, { ticker: "OLD", score: 20, data_status: "STALE" }] }));
  assert.equal(checks.filter(c => c.status === "matched").length, 2);
  assert.equal(checks.filter(c => c.status === "unavailable").length, 2);
  assert.deepEqual(checks.find(c => c.kind === "screen")?.evaluatedTickers, ["ABC"]);
  assert.match(checks.find(c => c.kind === "watchlist" && c.status === "unavailable")!.explanation, /1 watchlist tickers/);
  const failed = await evaluateSnapshotConditions(store, date, [], null, [], reader({ excluded: async () => { throw new Error("offline"); } }));
  assert.ok(failed.every(c => c.status === "unavailable"));
});

test("history stays idempotent and corrected known evidence removes obsolete matches", () => {
  const matched = evaluatePriceCondition(price, bars, date, previous);
  const events = checksToEvents([matched], "2026-10-10T00:00:00Z");
  const repeated = reconcileCheckEvents(events, [matched], "2026-10-10T01:00:00Z");
  assert.equal(repeated.length, 1);
  assert.equal(repeated[0].fired_at, events[0].fired_at);
  assert.deepEqual(reconcileCheckEvents(events, [{ ...matched, status: "not_met" }], "later"), []);
  assert.equal(reconcileCheckEvents(events, [{ ...matched, status: "unavailable" }], "later").length, 1);
  const screen = [{ kind: "screen" as const, alert_id: "s", ticker: "ABC", date }, { kind: "screen" as const, alert_id: "s", ticker: "UNKNOWN", date }];
  const result = reconcileCheckEvents(screen, [{ kind: "screen", id: "s", name: "Screen", date, status: "unavailable", explanation: "One unknown", evaluatedTickers: ["ABC"] }], "later");
  assert.deepEqual(result.map(e => e.ticker), ["UNKNOWN"]);
});
