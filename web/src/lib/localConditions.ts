import type { AlertEvent, AlertsStore, AlertOperator, PriceAlert, DrawingAlert, TrendlinePoint } from "./alerts";
import type { OhlcvBar } from "./types";
import type { FilterGroup } from "./screener/filters";

export const CONDITION_KEY = "scout:mobile:conditions:v1";
export const CONDITION_EVENTS_KEY = "scout:mobile:condition-checks:v1";
export type ConditionCheck = {
  kind: "price" | "screen" | "drawing" | "watchlist";
  id: string;
  name: string;
  ticker?: string;
  status: "matched" | "not_met" | "unavailable";
  explanation: string;
  date: string;
  close?: number;
  level?: number;
  /** Known rows reconciled by a filter check; unknown rows keep prior evidence. */
  evaluatedTickers?: string[];
};

const OPERATORS: AlertOperator[] = ["crossing", "crossing_up", "crossing_down", "greater_than", "less_than", "touch", "entering", "exiting", "inside", "outside"];
const FILTER_OPS = ["between", "gte", "lte", "gt", "lt", "eq", "neq", "in", "not_in", "is_true", "is_false", "is_set", "is_unset"];
function obj(v: unknown): v is Record<string, unknown> { return !!v && typeof v === "object" && !Array.isArray(v); }
function finite(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v); }
function text(v: unknown, max = 200): v is string { return typeof v === "string" && v.length <= max; }

export function validFilterGroup(v: unknown, depth = 0): v is FilterGroup {
  if (!obj(v) || depth > 8 || !text(v.id) || !["ALL", "ANY"].includes(String(v.logic)) || !Array.isArray(v.conditions) || !Array.isArray(v.groups) || v.conditions.length > 100 || v.groups.length > 30) return false;
  return v.conditions.every((c) => obj(c) && text(c.id) && text(c.field) && FILTER_OPS.includes(String(c.op))
    && (c.value === undefined || c.value === null || finite(c.value) || typeof c.value === "string" || typeof c.value === "boolean")
    && (c.min === undefined || c.min === null || finite(c.min)) && (c.max === undefined || c.max === null || finite(c.max))
    && (c.values === undefined || (Array.isArray(c.values) && c.values.length <= 10000 && c.values.every((s) => text(s, 200)))))
    && v.groups.every((g) => validFilterGroup(g, depth + 1));
}

export function validAlertsStore(v: unknown): v is AlertsStore {
  if (!obj(v)) return false;
  const common = (a: unknown): a is Record<string, unknown> => obj(a) && (a.id === undefined || text(a.id)) && (a.name === undefined || a.name === null || text(a.name, 500)) && typeof a.enabled === "boolean";
  const ticker = (a: Record<string, unknown>) => typeof a.ticker === "string" && /^[A-Z0-9^][A-Z0-9.^=-]{0,24}$/.test(a.ticker);
  for (const kind of ["price", "screen", "drawing", "watchlist"] as const) {
    const items = v[kind];
    if (!Array.isArray(items) || items.length > 10000) return false;
    for (const item of items) {
      if (!common(item)) return false;
      if (kind === "screen" || kind === "watchlist") {
        if (!validFilterGroup(item.filter)) return false;
        if (kind === "screen" && !text(item.name, 500)) return false;
        if (kind === "watchlist" && item.watchlist_id !== undefined && item.watchlist_id !== null && !text(item.watchlist_id)) return false;
      } else {
        if (!ticker(item) || !OPERATORS.includes(item.operator as AlertOperator)) return false;
        if (kind === "price" && (!finite(item.price) || item.price <= 0)) return false;
        if (kind === "drawing" && item.points !== undefined && (!Array.isArray(item.points) || item.points.length > 20 || !item.points.every((p) => obj(p) && typeof p.time === "string" && Number.isFinite(Date.parse(p.time)) && finite(p.price)))) return false;
      }
    }
  }
  return true;
}

export function emptyConditions(): AlertsStore { return { version: 1, price: [], screen: [], drawing: [], watchlist: [] }; }
export function parseConditions(raw: string | null): AlertsStore {
  try { const parsed: unknown = JSON.parse(raw ?? "null"); return validAlertsStore(parsed) ? parsed : emptyConditions(); }
  catch { return emptyConditions(); }
}

function sessionBars(bars: OhlcvBar[], date: string) {
  const relevant = bars.filter(b => /^\d{4}-\d{2}-\d{2}$/.test(b.time) && b.time <= date);
  const seen = new Set<string>();
  for (const bar of relevant) {
    if (seen.has(bar.time)) return { error: "Duplicate daily bars cannot confirm a condition." };
    seen.add(bar.time);
  }
  const ordered = relevant.filter(b => [b.close, b.high, b.low].every(v => Number.isFinite(v) && v > 0) && b.low <= b.close && b.close <= b.high).sort((a, b) => a.time.localeCompare(b.time));
  const last = ordered.at(-1);
  return !last || last.time !== date
    ? { error: "No valid daily bar for this session. Stale or future bars cannot confirm a condition." }
    : { last, previous: ordered.at(-2) };
}

/** Evaluate end-of-session bars. Crossings require both closes; absent data never counts as success. */
export function evaluatePriceCondition(alert: PriceAlert, bars: OhlcvBar[], date: string, previousSession?: string | null): ConditionCheck {
  const base = { kind: "price" as const, id: alert.id ?? "", name: alert.name || `${alert.ticker} ${alert.operator.replace(/_/g, " ")}`, ticker: alert.ticker, date };
  const evidence = sessionBars(bars, date);
  if (!evidence.last) return { ...base, status: "unavailable", explanation: evidence.error! };
  const { last, previous } = evidence;
  const result = (hit: boolean, explanation: string): ConditionCheck => ({ ...base, status: hit ? "matched" : "not_met", explanation, close: last.close, level: alert.price });
  if (!(alert.price > 0 && Number.isFinite(alert.price))) return { ...base, status: "unavailable", explanation: "Invalid price level." };
  switch (alert.operator) {
    case "greater_than": return result(last.close > alert.price, `Close ${last.close.toFixed(2)} is ${last.close > alert.price ? "above" : "not above"} the saved level ${alert.price.toFixed(2)}.`);
    case "less_than": return result(last.close < alert.price, `Close ${last.close.toFixed(2)} is ${last.close < alert.price ? "below" : "not below"} the saved level ${alert.price.toFixed(2)}.`);
    case "touch": return result(last.low <= alert.price && last.high >= alert.price, `Level ${alert.price.toFixed(2)} is ${last.low <= alert.price && last.high >= alert.price ? "within" : "outside"} the session range ${last.low.toFixed(2)}–${last.high.toFixed(2)}.`);
    case "crossing_up":
    case "crossing_down":
    case "crossing": {
      if (!previous || !previousSession || previous.time !== previousSession) return { ...base, status: "unavailable", explanation: "The immediately preceding NYSE session is needed to confirm a crossing; missing sessions cannot be bridged." };
      const up = previous.close <= alert.price && last.close > alert.price;
      const down = previous.close >= alert.price && last.close < alert.price;
      return result(alert.operator === "crossing_up" ? up : alert.operator === "crossing_down" ? down : up || down, `Close-to-close crossing; previous close ${previous.close}.`);
    }
    default: return { ...base, status: "unavailable", explanation: "This operator requires a drawing zone; use a price close or crossing condition instead." };
  }
}

export function checksToEvents(checks: ConditionCheck[], checkedAt: string): AlertEvent[] {
  return checks.filter((c) => c.status === "matched").map((c) => ({ kind: c.kind, alert_id: c.id, name: c.name, ticker: c.ticker, date: c.date, fired_at: checkedAt, close: c.close, level: c.level }));
}

export function evaluateDrawingCondition(alert: DrawingAlert, bars: OhlcvBar[], date: string, points: TrendlinePoint[] = alert.points ?? [], priceZone = false, previousSession?: string | null): ConditionCheck {
  const base = { kind: "drawing" as const, id: alert.id ?? "", name: alert.name || `${alert.ticker} drawing condition`, ticker: alert.ticker, date };
  const evidence = sessionBars(bars, date);
  if (!evidence.last) return { ...base, status: "unavailable", explanation: evidence.error! };
  const { last, previous } = evidence;
  if (!points.length || !points.every((p) => Number.isFinite(p.price) && p.price > 0 && Number.isFinite(Date.parse(p.time)))) return { ...base, status: "unavailable", explanation: "Valid saved drawing points unavailable." };
  const p1 = points[0]; const p2 = points[1] ?? p1;
  const time1 = Date.parse(p1.time); const time2 = Date.parse(p2.time);
  const levelAt = (time: string) => time1 === time2 ? p1.price : p1.price + (p2.price - p1.price) * (Date.parse(time) - time1) / (time2 - time1);
  const zoneLow = Math.min(p1.price, p2.price); const zoneHigh = Math.max(p1.price, p2.price);
  const inside = (close: number) => close >= zoneLow && close <= zoneHigh;
  const level = levelAt(last.time);
  if (!priceZone && !(Number.isFinite(level) && level > 0)) return { ...base, status: "unavailable", explanation: "The projected drawing level is not a valid positive price." };
  let hit: boolean;
  let explanation = "Daily close checked against the saved drawing geometry.";
  switch (alert.operator) {
    case "inside": hit = inside(last.close); break;
    case "outside": hit = !inside(last.close); break;
    case "entering": case "exiting":
      if (!previous || !previousSession || previous.time !== previousSession) return { ...base, status: "unavailable", explanation: "The preceding NYSE session is needed for a zone transition." };
      hit = alert.operator === "entering" ? !inside(previous.close) && inside(last.close) : inside(previous.close) && !inside(last.close); break;
    case "greater_than": hit = last.close > level; break;
    case "less_than": hit = last.close < level; break;
    case "touch": hit = priceZone ? last.low <= zoneHigh && last.high >= zoneLow : last.low <= level && last.high >= level; explanation = priceZone ? "Daily high / low intersects the saved price zone." : "Saved line within the daily high / low range."; break;
    case "crossing": case "crossing_up": case "crossing_down": {
      if (!previous || !previousSession || previous.time !== previousSession) return { ...base, status: "unavailable", explanation: "The preceding NYSE session is needed for a line crossing." };
      const previousLevel = levelAt(previous.time);
      const up = previous.close <= previousLevel && last.close > level;
      const down = previous.close >= previousLevel && last.close < level;
      hit = alert.operator === "crossing_up" ? up : alert.operator === "crossing_down" ? down : up || down;
      break;
    }
    default: return { ...base, status: "unavailable", explanation: "Unsupported drawing condition." };
  }
  return { ...base, status: hit ? "matched" : "not_met", explanation, close: last.close, level };
}

/** Manual checks are idempotent for an alert / session / ticker. */
export function mergeCheckEvents(previous: AlertEvent[], fresh: AlertEvent[]): AlertEvent[] {
  const keyed = new Map<string, AlertEvent>();
  for (const event of [...previous, ...fresh]) {
    const key = `${event.kind}:${event.alert_id}:${event.date}:${event.ticker ?? ""}`;
    const old = keyed.get(key);
    keyed.set(key, old && old.name === event.name && old.close === event.close && old.level === event.level ? old : event);
  }
  return [...keyed.values()].sort((a, b) => String(b.date).localeCompare(String(a.date))).slice(0, 2000);
}

/** Replace confirmed evidence after rule edits or a corrected same-session snapshot. */
export function reconcileCheckEvents(previous: AlertEvent[], checks: ConditionCheck[], checkedAt: string): AlertEvent[] {
  const key = (event: AlertEvent) => `${event.kind}:${event.alert_id}:${event.date}:${event.ticker ?? ""}`;
  const oldEvents = new Map(previous.map(event => [key(event), event]));
  const resolved = new Set<string>();
  for (const check of checks) {
    if (check.status !== "unavailable" && check.ticker) resolved.add(`${check.kind}:${check.id}:${check.date}:${check.ticker}`);
    for (const ticker of check.evaluatedTickers ?? []) resolved.add(`${check.kind}:${check.id}:${check.date}:${ticker}`);
  }
  const fresh = checksToEvents(checks, checkedAt).map(event => {
    const old = oldEvents.get(key(event));
    return old && old.name === event.name && old.close === event.close && old.level === event.level ? { ...event, fired_at: old.fired_at } : event;
  });
  return mergeCheckEvents(previous.filter(e => !resolved.has(`${e.kind}:${e.alert_id}:${e.date}:${e.ticker ?? ""}`)), fresh);
}
