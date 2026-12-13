"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { TrendlinePoint } from "./alerts";

export type DrawingType =
  | "trendline"
  | "ray"
  | "horizontal"
  | "vertical"
  | "rectangle"
  | "channel"
  | "fib"
  | "text"
  | "measure";

export type DrawingStyle = {
  color?: string;
  width?: number;
  dash?: "solid" | "dashed" | "dotted";
};

export type ChartDrawing = {
  id?: string;
  ticker: string;
  type: DrawingType;
  points: TrendlinePoint[];
  style?: DrawingStyle;
  extend?: "none" | "left" | "right" | "both";
  text?: string | null;
  fibLevels?: number[] | null;
  locked?: boolean;
  hidden?: boolean;
  legacy?: boolean;
  created_at?: string;
  updated_at?: string;
};

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const key = "scout:mobile-preview:drawings:v1";
  let parsed: unknown = [];
  if (typeof window !== "undefined") {
    try { parsed = JSON.parse(window.localStorage.getItem(key) ?? "[]"); } catch { parsed = []; }
  }
  const drawings: ChartDrawing[] = Array.isArray(parsed) ? parsed.filter(d => d && typeof d.ticker === "string" && Array.isArray(d.points)) : [];
  const url = new URL(path, "https://snapshot.local");
  const method = init?.method ?? "GET";
  if (method === "GET") {
    const ticker = url.searchParams.get("ticker")?.toUpperCase();
    return (ticker ? drawings.filter(d => d.ticker.toUpperCase() === ticker) : drawings) as T;
  }
  const id = url.pathname.split("/")[3];
  if (method === "DELETE") {
    window.localStorage.setItem(key, JSON.stringify(drawings.filter(d => d.id !== id)));
    return { ok: true } as T;
  }
  const body = JSON.parse(String(init?.body ?? "{}")) as Partial<ChartDrawing>;
  const existing = drawings.find(d => d.id === (id || body.id));
  if (method === "PATCH" && !existing) throw new Error("Drawing not found in this browser.");
  const next = { ...existing, ...body, id: existing?.id ?? body.id ?? crypto.randomUUID(), updated_at: new Date().toISOString() } as ChartDrawing;
  window.localStorage.setItem(key, JSON.stringify([...drawings.filter(d => d.id !== next.id), next]));
  return next as T;
}

export const drawingsApi = {
  list: (ticker?: string) => req<ChartDrawing[]>(`/api/drawings${ticker ? `?ticker=${encodeURIComponent(ticker)}` : ""}`),
  save: (d: ChartDrawing) => req<ChartDrawing>("/api/drawings", { method: "POST", body: JSON.stringify(d) }),
  patch: (id: string, patch: Partial<ChartDrawing>) =>
    req<ChartDrawing>(`/api/drawings/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  remove: (id: string) => req<{ ok: boolean }>(`/api/drawings/${id}`, { method: "DELETE" }),
};

export function defaultDrawing(type: DrawingType, ticker: string, points: TrendlinePoint[]): ChartDrawing {
  return {
    ticker: ticker.toUpperCase(),
    type,
    points,
    style: { color: "#7c8595", width: 2, dash: "solid" },
    extend: type === "ray" ? "right" : type === "trendline" || type === "horizontal" ? "both" : "none",
    fibLevels: type === "fib" ? [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] : null,
    locked: false,
    hidden: false,
  };
}

export function useDrawings(ticker?: string) {
  const qc = useQueryClient();
  const queryKey = ["drawings", ticker?.toUpperCase() ?? "all"];
  const q = useQuery({ queryKey, queryFn: () => drawingsApi.list(ticker), retry: false });
  const invalidate = () => {
    qc.invalidateQueries({ queryKey });
    qc.invalidateQueries({ queryKey: ["drawings", "all"] });
  };
  return {
    drawings: q.data ?? [],
    isLoading: q.isLoading,
    error: q.error,
    saveDrawing: async (d: ChartDrawing) => {
      const r = await drawingsApi.save(d);
      invalidate();
      return r;
    },
    patchDrawing: async (id: string, patch: Partial<ChartDrawing>) => {
      const r = await drawingsApi.patch(id, patch);
      invalidate();
      return r;
    },
    removeDrawing: async (id: string) => {
      await drawingsApi.remove(id);
      invalidate();
    },
  };
}
