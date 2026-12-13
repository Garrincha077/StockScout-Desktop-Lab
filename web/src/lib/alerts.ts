"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { FilterGroup } from "./screener/filters";
import { API_BASE, IS_SNAPSHOT_PREVIEW } from "./api";
import { CONDITION_KEY, CONDITION_EVENTS_KEY, parseConditions, validAlertsStore, mergeCheckEvents } from "./localConditions";
import { PERSONAL_EVENT } from "./personalReview";

export type TrendlineMode = "break_up" | "break_down" | "touch";
export type AlertKind = "screen" | "price" | "drawing" | "watchlist";
export type AlertEventKind = AlertKind | "entry_ready";
export type AlertOperator =
  | "crossing"
  | "crossing_up"
  | "crossing_down"
  | "greater_than"
  | "less_than"
  | "touch"
  | "entering"
  | "exiting"
  | "inside"
  | "outside";

export type TrendlinePoint = { time: string; price: number };

export type ScreenAlert = {
  id?: string;
  name: string;
  filter: FilterGroup;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
};

export type PriceAlert = {
  id?: string;
  name?: string | null;
  ticker: string;
  price: number;
  operator: AlertOperator;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
};

export type DrawingAlert = {
  id?: string;
  name?: string | null;
  ticker: string;
  drawing_id?: string | null;
  operator: AlertOperator;
  level?: number | null;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
  points?: TrendlinePoint[];
};

export type WatchlistAlert = {
  id?: string;
  name?: string | null;
  watchlist_id?: string | null;
  filter: FilterGroup;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
};

export type TrendlineAlert = {
  id?: string;
  ticker: string;
  points: TrendlinePoint[];
  mode: TrendlineMode;
  enabled: boolean;
  updated_at?: string;
};

export type AlertEvent = {
  kind: AlertEventKind;
  alert_id?: string;
  name?: string;
  ticker?: string;
  operator?: AlertOperator;
  date?: string;
  fired_at?: string;
  close?: number;
  level?: number;
  line_price?: number;
};

export type AlertsStore = {
  version?: number;
  screen: ScreenAlert[];
  price: PriceAlert[];
  drawing: DrawingAlert[];
  watchlist: WatchlistAlert[];
  trendline?: TrendlineAlert[];
};

function readLocalConditions() {
  return typeof window === "undefined" ? parseConditions(null) : parseConditions(window.localStorage.getItem(CONDITION_KEY));
}

export function readLocalConditionEvents(): AlertEvent[] {
  if (typeof window === "undefined") return [];
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(CONDITION_EVENTS_KEY) ?? "[]");
    return Array.isArray(parsed) ? parsed.filter((e) => e && typeof e === "object" && ["price", "screen", "drawing", "watchlist"].includes(e.kind) && typeof e.date === "string" && typeof e.alert_id === "string") : [];
  } catch { return []; }
}

export function saveLocalConditionEvents(events: AlertEvent[]) {
  const merged = mergeCheckEvents(readLocalConditionEvents(), events);
  window.localStorage.setItem(CONDITION_EVENTS_KEY, JSON.stringify(merged));
  window.dispatchEvent(new Event(PERSONAL_EVENT));
  return merged;
}

function writeLocalConditions(store: AlertsStore) {
  if (!validAlertsStore(store)) throw new Error("Condition is invalid. Check its ticker, level and filter.");
  window.localStorage.setItem(CONDITION_KEY, JSON.stringify(store));
  window.dispatchEvent(new Event(PERSONAL_EVENT));
}

async function saveLocalCondition<T>(kind: AlertKind, alert: T): Promise<T> {
  const store = readLocalConditions();
  const value = alert as { id?: string; created_at?: string };
  const now = new Date().toISOString();
  const saved = { ...value, id: value.id ?? crypto.randomUUID(), created_at: value.created_at ?? now, updated_at: now };
  const next = { ...store, [kind]: [...store[kind].filter((a) => a.id !== saved.id), saved] };
  writeLocalConditions(next);
  return saved as T;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  if (IS_SNAPSHOT_PREVIEW && init?.method && init.method !== "GET") {
    throw new Error("Alert creation and notifications are unavailable in this read-only snapshot.");
  }
  const r = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!r.ok) {
    const text = await r.text().catch(() => "");
    throw new Error(`${r.status} ${r.statusText}${text ? `: ${text}` : ""}`);
  }
  return (await r.json()) as T;
}

export const alertsApi = {
  getAll: () => IS_SNAPSHOT_PREVIEW ? Promise.resolve(readLocalConditions()) : req<AlertsStore>("/api/alerts"),
  events: () => IS_SNAPSHOT_PREVIEW ? Promise.resolve(readLocalConditionEvents()) : req<AlertEvent[]>("/api/alerts/events"),
  save: <T>(kind: AlertKind, alert: T) =>
    IS_SNAPSHOT_PREVIEW ? saveLocalCondition(kind, alert) : req<T>(`/api/alerts/${kind}`, { method: "POST", body: JSON.stringify(alert) }),
  patch: async <T>(kind: AlertKind, id: string, patch: Partial<T>) => {
    if (!IS_SNAPSHOT_PREVIEW) return req<T>(`/api/alerts/${kind}/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
    const existing = readLocalConditions()[kind].find((a) => a.id === id);
    if (!existing) throw new Error("Condition not found in this browser.");
    return saveLocalCondition(kind, { ...existing, ...patch, id }) as Promise<T>;
  },
  remove: async (kind: AlertKind, id: string) => {
    if (!IS_SNAPSHOT_PREVIEW) return req<{ ok: boolean }>(`/api/alerts/${kind}/${id}`, { method: "DELETE" });
    const store = readLocalConditions();
    writeLocalConditions({ ...store, [kind]: store[kind].filter((a) => a.id !== id) });
    return { ok: true };
  },
  preview: (kind: AlertKind, alert: unknown, date?: string) =>
    req<{ matches: unknown[] }>("/api/alerts/preview", { method: "POST", body: JSON.stringify({ kind, alert, date }) }),
};

export function trendlineModeToOperator(mode: TrendlineMode): AlertOperator {
  if (mode === "break_up") return "crossing_up";
  if (mode === "break_down") return "crossing_down";
  return "touch";
}

export function useAlerts() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["alerts"], queryFn: alertsApi.getAll, retry: false });
  const eventsQ = useQuery({ queryKey: ["alert-events"], queryFn: alertsApi.events, retry: false });
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["alerts"] });
    qc.invalidateQueries({ queryKey: ["alert-events"] });
  };

  return {
    store: q.data,
    events: eventsQ.data ?? [],
    isLoading: q.isLoading,
    error: q.error,
    saveScreen: async (a: ScreenAlert) => {
      const r = await alertsApi.save<ScreenAlert>("screen", a);
      invalidate();
      return r;
    },
    savePrice: async (a: PriceAlert) => {
      const r = await alertsApi.save<PriceAlert>("price", a);
      invalidate();
      return r;
    },
    saveDrawing: async (a: DrawingAlert) => {
      const r = await alertsApi.save<DrawingAlert>("drawing", a);
      invalidate();
      return r;
    },
    saveWatchlist: async (a: WatchlistAlert) => {
      const r = await alertsApi.save<WatchlistAlert>("watchlist", a);
      invalidate();
      return r;
    },
    saveTrendline: async (a: TrendlineAlert) => {
      const r = await alertsApi.save<DrawingAlert>("drawing", {
        id: a.id,
        ticker: a.ticker,
        drawing_id: a.id,
        operator: trendlineModeToOperator(a.mode),
        enabled: a.enabled,
        points: a.points,
      });
      invalidate();
      return r;
    },
    remove: async (kind: AlertKind | "trendline", id: string) => {
      await alertsApi.remove(kind === "trendline" ? "drawing" : kind, id);
      invalidate();
    },
    preview: alertsApi.preview,
  };
}
