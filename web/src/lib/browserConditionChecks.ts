"use client";
import type { AlertsStore, AlertEvent } from "./alerts";
import type { ChartDrawing } from "./drawings";
import type { NamedWatchlist } from "./namedWatchlists";
import { CONDITION_KEY, CONDITION_EVENTS_KEY, reconcileCheckEvents, validAlertsStore, emptyConditions, type ConditionCheck } from "./localConditions.ts";
import { evaluateSnapshotConditions, type ConditionReader } from "./conditionRunner.ts";
import { DRAWINGS_KEY, WATCHLIST_KEY, ACTIVE_WATCHLIST_KEY } from "./personalWorkspace.ts";
import { PERSONAL_EVENT } from "./personalReview.ts";

export const LAST_CHECK_KEY = "scout:conditions:last-check:v1";
export const CONDITION_ERROR_KEY = "scout:conditions:last-error:v1";
export const CONDITION_STATUS_EVENT = "scout:condition-status";
export const CONDITION_INPUT_KEYS = [CONDITION_KEY, DRAWINGS_KEY, WATCHLIST_KEY, ACTIVE_WATCHLIST_KEY] as const;
const LEASE_KEY = "scout:conditions:check-lease:v1";
export type LastCheck = { signature: string; session: string; checkedAt: string; checks: ConditionCheck[] };
let currentError: string | null = null;

export function validLastCheck(value: unknown): value is LastCheck {
  if (!value || typeof value !== "object") return false;
  const check = value as Partial<LastCheck>;
  return typeof check.signature === "string" && typeof check.session === "string" && /^\d{4}-\d{2}-\d{2}$/.test(check.session) && typeof check.checkedAt === "string" && Number.isFinite(Date.parse(check.checkedAt))
    && Array.isArray(check.checks) && check.checks.every(c => !!c && typeof c === "object" && ["matched", "not_met", "unavailable"].includes(c.status) && ["price", "screen", "drawing", "watchlist"].includes(c.kind) && typeof c.id === "string" && typeof c.date === "string" && typeof c.explanation === "string");
}

export function readBrowserConditionError(): string | null {
  if (currentError) return currentError;
  try { return localStorage.getItem(CONDITION_ERROR_KEY); } catch { return null; }
}
export function reportBrowserConditionError(error: string | null) {
  currentError = error;
  try { if (error) localStorage.setItem(CONDITION_ERROR_KEY, error); else localStorage.removeItem(CONDITION_ERROR_KEY); } catch { /* The in-memory error remains visible when storage is blocked. */ }
  window.dispatchEvent(new Event(CONDITION_STATUS_EVENT));
}
export function conditionInputFingerprint(): string {
  return JSON.stringify(CONDITION_INPUT_KEYS.map(key => localStorage.getItem(key)));
}
function personalInput() {
  const raw = CONDITION_INPUT_KEYS.map(key => localStorage.getItem(key));
  const store: unknown = JSON.parse(raw[0] ?? "null");
  if (store !== null && !validAlertsStore(store)) throw new Error("Saved personal conditions are invalid. Restore a valid backup or repair the affected rule.");
  const drawings: unknown = JSON.parse(raw[1] ?? "[]");
  const lists: unknown = JSON.parse(raw[2] ?? "[]");
  if (!Array.isArray(drawings) || !Array.isArray(lists)) throw new Error("Saved drawings or watchlists could not be read.");
  return { raw, store: (store as AlertsStore | null) ?? emptyConditions(), drawings: drawings as ChartDrawing[], lists: lists as NamedWatchlist[], activeId: raw[3] };
}
export function hasEnabledBrowserConditions(): boolean {
  const { store } = personalInput();
  return [...store.price, ...store.screen, ...store.drawing, ...store.watchlist].some(a => a.enabled);
}
function previousCheck(): LastCheck | null {
  try {
    const value = JSON.parse(localStorage.getItem(LAST_CHECK_KEY) ?? "null");
    return validLastCheck(value) ? value : null;
  } catch { return null; }
}
function readEvents(): AlertEvent[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(CONDITION_EVENTS_KEY) ?? "[]");
    return Array.isArray(value) ? value.filter(e => e && typeof e === "object" && ["price", "screen", "drawing", "watchlist"].includes(e.kind) && typeof e.date === "string" && typeof e.alert_id === "string") : [];
  } catch { return []; }
}

// Web Locks serialize automatic and manual checks across tabs. The storage
// lease elects one owner after a short settlement on older browsers.
async function withStorageLease(work: () => Promise<LastCheck | null>): Promise<LastCheck | null> {
  const token = crypto.randomUUID();
  const readLease = () => { try { return JSON.parse(localStorage.getItem(LEASE_KEY) ?? "null") as { token: string; expires: number } | null; } catch { return null; } };
  const lease = readLease();
  if (lease && lease.expires > Date.now()) return null;
  const renew = () => localStorage.setItem(LEASE_KEY, JSON.stringify({ token, expires: Date.now() + 120_000 }));
  renew();
  await new Promise(resolve => setTimeout(resolve, 40));
  if (readLease()?.token !== token) return null;
  const heartbeat = setInterval(() => { if (readLease()?.token === token) { try { renew(); } catch { /* A failed final save reports storage failure. */ } } }, 15_000);
  try { return await work(); }
  finally { clearInterval(heartbeat); if (readLease()?.token === token) localStorage.removeItem(LEASE_KEY); }
}
let queued: Promise<LastCheck | null> = Promise.resolve(null);
export async function checkBrowserConditions(run: string, snapshotId: string, force = false, reader?: ConditionReader): Promise<LastCheck | null> {
  const work = async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      const input = personalInput();
      if (![...input.store.price, ...input.store.screen, ...input.store.drawing, ...input.store.watchlist].some(a => a.enabled)) return null;
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify([run, snapshotId, input.raw])));
      const signature = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
      const previous = previousCheck();
      if (!force && previous?.signature === signature && (previous.checks.every(c => c.status !== "unavailable") || Date.now() - Date.parse(previous.checkedAt) < 300_000)) return previous;
      const source = reader ?? (await import("./api")).api;
      const checks = await evaluateSnapshotConditions(input.store, run, input.lists, input.activeId, input.drawings, source);
      // An edit while requests were in flight starts a fresh check before saving.
      if (conditionInputFingerprint() !== JSON.stringify(input.raw)) continue;
      const result: LastCheck = { signature, session: run.slice(0, 10), checkedAt: new Date().toISOString(), checks };
      localStorage.setItem(CONDITION_EVENTS_KEY, JSON.stringify(reconcileCheckEvents(readEvents(), checks, result.checkedAt)));
      localStorage.setItem(LAST_CHECK_KEY, JSON.stringify(result));
      window.dispatchEvent(new Event(PERSONAL_EVENT));
      return result;
    }
    return null;
  };
  const runCheck = async (): Promise<LastCheck | null> => typeof navigator !== "undefined" && navigator.locks
    ? await navigator.locks.request("stockscout-condition-check", work)
    : await withStorageLease(work);
  const result = queued.catch(() => null).then(runCheck);
  queued = result;
  return result;
}
