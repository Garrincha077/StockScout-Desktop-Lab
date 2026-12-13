import { isPersonalReview, validTicker, REVIEW_KEY } from "./personalReview.ts";
import { validHyReading, PERSONAL_HY_KEY } from "./personalHy.ts";
import { validAlertsStore, validFilterGroup, CONDITION_KEY, CONDITION_EVENTS_KEY } from "./localConditions.ts";
import { SWING_SETTINGS_KEY, SWING_PRESETS_KEY, validSwingSettings, validSavedSwingPresets } from "./swing.ts";
import { CHART_LABELS_KEY, isChartLabelMode } from "./chartLabels.ts";
import { PRIVATE_FMP_KEY, PRIVATE_VALUE_KEY, validPrivateFmp, validValueInputs } from "./privateFundamentals.ts";

export const WORKSPACE_SCHEMA = "stockscout-personal-workspace/v1";
export const WATCHLIST_KEY = "scout:mobile-preview:watchlists:v1";
export const ACTIVE_WATCHLIST_KEY = "scout:mobile-preview:watchlists:active";
export const DRAWINGS_KEY = "scout:mobile-preview:drawings:v1";
export const SCREENS_KEY = "scout:screens:v1";
export type WorkspaceBackup = { schema: typeof WORKSPACE_SCHEMA; exportedAt: string; entries: Record<string, string> };
export type StorageLike = Pick<Storage, "length" | "key" | "getItem" | "setItem" | "removeItem">;
export type WorkspaceSummary = { watchlists: number; tickers: number; drawings: number; screens: number; reviews: number; conditions: number; hyReadings: number; privateFundamentals: number; preferences: number };

const STATIC_PREFERENCES = new Set([
  "scout:chart:range:v2", "scout:chart:log", "scout:chart:weekly:v2", "scout:chart:rs",
  "scout:gallery:range", "scout:gallery:freq", "scout:watchlist:view", "scout:risk-filter", "scout.rr.account",
  "scout:view:macro:window", "scout:view:etfs:stage", "scout:view:etfs:sort", "scout:view:etfs:freshness",
  CHART_LABELS_KEY, SWING_SETTINGS_KEY, SWING_PRESETS_KEY,
  "scout:fundamentals:source:v1",
]);
const PERSONAL_KEYS = new Set([WATCHLIST_KEY, ACTIVE_WATCHLIST_KEY, DRAWINGS_KEY, SCREENS_KEY, REVIEW_KEY, CONDITION_KEY, CONDITION_EVENTS_KEY, PERSONAL_HY_KEY, PRIVATE_FMP_KEY, PRIVATE_VALUE_KEY]);

/** A closed allowlist: unrelated origin storage, tokens, caches, and credentials never enter a backup. */
export function workspaceKeyAllowed(key: string): boolean {
  return PERSONAL_KEYS.has(key) || STATIC_PREFERENCES.has(key)
    || /^scout:grid:(?:screener|stages|accumulation|crash-bases|launch|swing-trade|watchlist|ipos|etfs):(?:layout|position|fundamentals)$/.test(key)
    || /^scout:review-draft:[A-Z0-9^][A-Z0-9.^=-]{0,24}$/.test(key)
    || /^scout:view:\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\)|_[A-Za-z0-9_-]+)?:[a-z-]+:[A-Za-z]+$/.test(key)
    || /^scout:screener:\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\)|_[A-Za-z0-9_-]+)?:(?:filter|cols)$/.test(key)
    || /^scout:table:[A-Za-z0-9:_-]{1,90}(?: \([1-9]\d{0,5}\))?(?::(?:selected|scroll|limit))?$/.test(key);
}

function obj(v: unknown): v is Record<string, unknown> { return !!v && typeof v === "object" && !Array.isArray(v); }
function text(v: unknown, max = 200): v is string { return typeof v === "string" && v.length <= max; }
function finite(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v); }
function safeTree(v: unknown, depth = 0): boolean {
  if (depth > 16) return false;
  if (v === null || typeof v === "boolean" || typeof v === "string" || finite(v)) return true;
  if (Array.isArray(v)) return v.length <= 50000 && v.every((s) => safeTree(s, depth + 1));
  if (obj(v)) return Object.keys(v).length <= 10000 && Object.entries(v).every(([k, s]) => !["__proto__", "constructor", "prototype"].includes(k) && safeTree(s, depth + 1));
  return false;
}

function validWatchlists(v: unknown): boolean {
  if (!Array.isArray(v) || v.length > 200) return false;
  const ids = new Set();
  return v.every((list) => {
    if (!obj(list) || !text(list.id) || !list.id || ids.has(list.id) || !text(list.name, 200) || !list.name.trim() || !Array.isArray(list.tickers) || list.tickers.length > 10000 || !list.tickers.every(validTicker)) return false;
    ids.add(list.id);
    if (new Set(list.tickers).size !== list.tickers.length) return false;
    if (list.sections !== undefined && (!Array.isArray(list.sections) || list.sections.length > 100 || !list.sections.every((s) => obj(s) && text(s.id) && text(s.name)))) return false;
    if (list.items !== undefined && (!Array.isArray(list.items) || list.items.length > 10000 || !list.items.every((i) => obj(i) && validTicker(i.ticker) && list.tickers instanceof Array && list.tickers.includes(i.ticker) && (i.note === undefined || text(i.note, 10000)) && (i.tags === undefined || (Array.isArray(i.tags) && i.tags.length <= 100 && i.tags.every((t) => text(t, 100))))))) return false;
    return true;
  });
}

function validDrawings(v: unknown): boolean {
  return Array.isArray(v) && v.length <= 10000 && v.every((d) => obj(d) && validTicker(d.ticker)
    && ["trendline", "ray", "horizontal", "vertical", "rectangle", "channel", "fib", "text", "measure"].includes(String(d.type))
    && (d.id === undefined || text(d.id)) && Array.isArray(d.points) && d.points.length <= 20
    && d.points.every((p) => obj(p) && text(p.time) && Number.isFinite(Date.parse(p.time)) && finite(p.price))
    && (d.text === undefined || d.text === null || text(d.text, 10000)));
}

function validScreens(v: unknown): boolean {
  return Array.isArray(v) && v.length <= 1000 && v.every((s) => obj(s) && text(s.id) && text(s.name)
    && validFilterGroup(s.filter) && Array.isArray(s.columns) && s.columns.every((c) => text(c))
    && Array.isArray(s.sorting) && s.sorting.every((sort) => obj(sort) && text(sort.id) && typeof sort.desc === "boolean")
    && (s.readinessLane === undefined || ["all", "entry_ready", "trigger_pending", "wait_for_retest", "not_tradeable", "insufficient_data"].includes(String(s.readinessLane)))
    && (s.riskMode === undefined || ["hide", "all", "only"].includes(String(s.riskMode))));
}

function validPreference(key: string, value: unknown): boolean {
  if (key === "scout:fundamentals:source:v1") return ["automatic", "manual"].includes(String(value));
  if (key.startsWith("scout:grid:")) {
    if (key.endsWith(":layout")) return ["table", "grid"].includes(String(value));
    if (key.endsWith(":position")) return obj(value) && text(value.signature, 200000) && finite(value.page) && Number.isInteger(value.page) && value.page >= 0 && finite(value.top) && value.top >= 0;
    return obj(value) && typeof value.show === "boolean" && [value.growth, value.value].every(v => v === "" || typeof v === "string" && Number.isFinite(Number(v)) && Number(v) >= 0 && Number(v) <= 100);
  }
  if (key === CHART_LABELS_KEY) return isChartLabelMode(value);
  if (key === SWING_SETTINGS_KEY) return validSwingSettings(value);
  if (key === SWING_PRESETS_KEY) return validSavedSwingPresets(value);
  if (key === "scout:view:macro:window") return ["1W", "1M", "3M", "YTD", "1Y"].includes(String(value));
  if (key === "scout:view:etfs:stage") return ["all", "1", "2", "3", "4"].includes(String(value));
  if (key === "scout:view:etfs:sort") return ["rs", "liquidity", "ticker"].includes(String(value));
  if (key === "scout:view:etfs:freshness") return ["fresh", "stale", "all"].includes(String(value));
  if (key === "scout:chart:range:v2") return ["1y", "3y", "5y", "10y", "20y", "max"].includes(String(value));
  if (["scout:chart:log", "scout:chart:weekly:v2", "scout:chart:rs"].includes(key)) return typeof value === "boolean";
  if (key === "scout:gallery:range") return ["1y", "2y", "5y"].includes(String(value));
  if (key === "scout:gallery:freq") return ["w", "d"].includes(String(value));
  if (key === "scout:watchlist:view") return ["table", "gallery"].includes(String(value));
  if (key === "scout:risk-filter") return ["hide", "all", "only"].includes(String(value));
  if (key === "scout.rr.account") return obj(value) && Object.values(value).every((v) => finite(v) || text(v, 100));
  if (key.startsWith("scout:view:")) {
    if (key.endsWith(":sorting")) return Array.isArray(value) && value.every((s) => obj(s) && text(s.id) && typeof s.desc === "boolean");
    if (key.endsWith(":activeScreen")) return value === null || text(value);
    return typeof value === "boolean" || text(value, 100) || finite(value);
  }
  if (key.startsWith("scout:screener:")) return key.endsWith(":filter") ? validFilterGroup(value) : obj(value) && Object.values(value).every((v) => typeof v === "boolean");
  if (key.endsWith(":scroll")) return finite(value) || typeof value === "string" && /^\d+(?:\.\d+)?$/.test(value);
  if (key.startsWith("scout:table:") && key.endsWith(":limit")) return finite(value) && Number.isInteger(value) && value >= 200 && value <= 10000;
  if (key.endsWith(":selected")) return value === null || text(value, 200);
  return obj(value) && Array.isArray(value.sorting) && value.sorting.every((s) => obj(s) && text(s.id) && typeof s.desc === "boolean") && typeof value.smartSort === "boolean";
}

export function validateWorkspaceEntry(key: string, raw: string): boolean {
  if (!workspaceKeyAllowed(key) || raw.length > 5000000) return false;
  if (key === ACTIVE_WATCHLIST_KEY) return text(raw, 200);
  let v: unknown;
  try { v = JSON.parse(raw); } catch {
    return key.startsWith("scout:table:") && (key.endsWith(":selected") && text(raw) || key.endsWith(":scroll") && /^\d+(?:\.\d+)?$/.test(raw));
  }
  if (!safeTree(v)) return false;
  if (key.startsWith("scout:review-draft:")) return v === null || obj(v) && (v.status === null || ["accepted", "wait", "rejected"].includes(String(v.status))) && text(v.note, 10000);
  switch (key) {
    case WATCHLIST_KEY: return validWatchlists(v);
    case DRAWINGS_KEY: return validDrawings(v);
    case SCREENS_KEY: return validScreens(v);
    case REVIEW_KEY: return obj(v) && v.version === 1 && Array.isArray(v.reviews) && v.reviews.every(isPersonalReview);
    case CONDITION_KEY: return validAlertsStore(v);
    case CONDITION_EVENTS_KEY: return Array.isArray(v) && v.length <= 2000 && v.every((e) => obj(e) && ["price", "screen", "drawing", "watchlist"].includes(String(e.kind)) && text(e.alert_id) && text(e.date));
    case PERSONAL_HY_KEY: return obj(v) && v.version === 1 && Array.isArray(v.readings) && v.readings.length <= 50000 && v.readings.every(validHyReading);
    case PRIVATE_FMP_KEY: return v === null || validPrivateFmp(v);
    case PRIVATE_VALUE_KEY: return validValueInputs(v);
    default: return validPreference(key, v);
  }
}

export function parseWorkspaceBackup(raw: string): WorkspaceBackup {
  if (raw.length > 10000000) throw new Error("Backup exceeds 10 MB.");
  let value: unknown;
  try { value = JSON.parse(raw); } catch { throw new Error("This is not a valid JSON backup."); }
  if (!obj(value) || value.schema !== WORKSPACE_SCHEMA || !text(value.exportedAt) || !Number.isFinite(Date.parse(value.exportedAt)) || !obj(value.entries)) throw new Error("Use a StockScout personal workspace v1 backup.");
  const entries = Object.entries(value.entries);
  if (entries.length > 3000 || !entries.every(([key, raw]) => typeof raw === "string" && validateWorkspaceEntry(key, raw))) throw new Error("Backup contains an unsupported key or invalid personal data. Nothing has been changed.");
  return { schema: WORKSPACE_SCHEMA, exportedAt: value.exportedAt, entries: Object.fromEntries(entries) as Record<string, string> };
}

function collect(storage: StorageLike) {
  const entries: Record<string, string> = Object.create(null);
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!key || !workspaceKeyAllowed(key)) continue;
    const raw = storage.getItem(key);
    if (raw !== null) entries[key] = raw;
  }
  return entries;
}

export function createWorkspaceBackup(storage: StorageLike, now = new Date().toISOString()): WorkspaceBackup {
  // Validate before export too, so a corrupt origin record is never presented as a restorable backup.
  return parseWorkspaceBackup(JSON.stringify({ schema: WORKSPACE_SCHEMA, exportedAt: now, entries: collect(storage) }));
}

export function summarizeWorkspace(backup: WorkspaceBackup): WorkspaceSummary {
  const parsed = (key: string, fallback: unknown): unknown => backup.entries[key] ? JSON.parse(backup.entries[key]) : fallback;
  const lists = parsed(WATCHLIST_KEY, []) as { tickers: string[] }[];
  const reviews = parsed(REVIEW_KEY, { reviews: [] }) as { reviews: unknown[] };
  const conditions = parsed(CONDITION_KEY, { price: [], screen: [], drawing: [], watchlist: [] }) as Record<string, unknown[]>;
  const hy = parsed(PERSONAL_HY_KEY, { readings: [] }) as { readings: unknown[] };
  const fmp = parsed(PRIVATE_FMP_KEY, null) as { rows: { ticker: string }[] } | null;
  const value = parsed(PRIVATE_VALUE_KEY, { rows: [] }) as { rows: { ticker: string }[] };
  return { watchlists: lists.length, tickers: lists.reduce((sum, l) => sum + l.tickers.length, 0), drawings: (parsed(DRAWINGS_KEY, []) as unknown[]).length, screens: (parsed(SCREENS_KEY, []) as unknown[]).length, reviews: reviews.reviews.length, conditions: ["price", "screen", "drawing", "watchlist"].reduce((sum, k) => sum + conditions[k].length, 0), hyReadings: hy.readings.length, privateFundamentals: new Set([...(fmp?.rows ?? []), ...value.rows].map((r) => r.ticker)).size, preferences: Object.keys(backup.entries).filter((k) => !PERSONAL_KEYS.has(k)).length };
}

/** Replace only the personal allowlist. Roll back on quota/error rather than silently leaving a partial import. */
export function replacePersonalWorkspace(storage: StorageLike, backup: WorkspaceBackup) {
  const validated = parseWorkspaceBackup(JSON.stringify(backup));
  const previous = collect(storage);
  const keys = new Set([...Object.keys(previous), ...Object.keys(validated.entries)]);
  try {
    for (const key of keys) storage.removeItem(key);
    for (const [key, value] of Object.entries(validated.entries)) storage.setItem(key, value);
  } catch {
    try {
      for (const key of keys) storage.removeItem(key);
      for (const [key, value] of Object.entries(previous)) storage.setItem(key, value);
    } catch { throw new Error("Import failed and storage could not be restored. Keep your exported backup; browser storage is unavailable or full."); }
    throw new Error("Import failed. Previous personal workspace was restored. Browser storage may be full.");
  }
}
