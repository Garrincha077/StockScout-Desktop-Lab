"use client";

import { useSyncExternalStore } from "react";
import { PERSONAL_EVENT } from "./personalReview.ts";

export const PERSONAL_HY_KEY = "scout:personal:hy:v1";
export const PERSONAL_HY_SOURCE = "https://fred.stlouisfed.org/series/BAMLH0A0HYM2";
export type PersonalHyReading = { date: string; value: number; source: "manual" | "fred_csv"; savedAt?: string };
export type PersonalHyStore = { version: 1; readings: PersonalHyReading[] };

export function validIsoDate(date: unknown): date is string {
  return typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date)
    && Number.isFinite(Date.parse(`${date}T00:00:00Z`))
    && new Date(`${date}T00:00:00Z`).toISOString().slice(0, 10) === date;
}

export function validHyReading(value: unknown): value is PersonalHyReading {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return validIsoDate(v.date) && typeof v.value === "number" && Number.isFinite(v.value)
    && v.value >= 0 && v.value <= 100 && ["manual", "fred_csv"].includes(String(v.source))
    && (v.savedAt === undefined || typeof v.savedAt === "string" && Number.isFinite(Date.parse(v.savedAt)));
}

export function parsePersonalHy(raw: string | null): PersonalHyStore {
  try {
    const value = JSON.parse(raw ?? "null");
    if (value?.version !== 1 || !Array.isArray(value.readings)) return { version: 1, readings: [] };
    const byDate = new Map<string, PersonalHyReading>();
    for (const reading of value.readings) if (validHyReading(reading)) byDate.set(reading.date, reading);
    return { version: 1, readings: [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date)) };
  } catch { return { version: 1, readings: [] }; }
}

/** Latest eligible observation date. A later personal entry is an overlay, not evidence it was known during the original scan. */
export function eligiblePersonalHy(readings: PersonalHyReading[], asOf: string): PersonalHyReading | null {
  if (!validIsoDate(asOf)) return null;
  return readings.filter((r) => validHyReading(r) && r.date <= asOf).sort((a, b) => b.date.localeCompare(a.date))[0] ?? null;
}

export function mergePersonalHy(existing: PersonalHyReading[], incoming: PersonalHyReading[]): PersonalHyStore {
  if (incoming.length > 50000 || !incoming.every(validHyReading)) throw new Error("Invalid HY reading. Use a valid date and a spread between 0 and 100 percent.");
  const byDate = new Map<string, PersonalHyReading>();
  for (const reading of [...existing, ...incoming]) byDate.set(reading.date, reading);
  return { version: 1, readings: [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date)).slice(-50000) };
}

/** FRED CSV: observation_date,BAMLH0A0HYM2 (DATE accepted). Dot / blank observations are absent, never zero. */
export function parsePersonalHyCsv(csv: string): PersonalHyReading[] {
  if (csv.length > 5000000) throw new Error("CSV is too large (maximum 5 MB).");
  const lines = csv.replace(/^\uFEFF/, "").trim().split(/\r?\n/);
  const header = lines.shift()?.replace(/"/g, "").split(",").map((s) => s.trim());
  const dateIndex = header?.findIndex((s) => ["DATE", "observation_date"].includes(s)) ?? -1;
  const valueIndex = header?.indexOf("BAMLH0A0HYM2") ?? -1;
  if (dateIndex < 0 || valueIndex < 0) throw new Error("Use a FRED CSV containing observation_date (or DATE) and BAMLH0A0HYM2.");
  const readings: PersonalHyReading[] = [];
  for (const [index, line] of lines.entries()) {
    if (!line.trim()) continue;
    const cells = line.replace(/"/g, "").split(",").map((s) => s.trim());
    if (cells[valueIndex] === "." || cells[valueIndex] === "") continue;
    const reading = { date: cells[dateIndex], value: Number(cells[valueIndex]), source: "fred_csv" as const };
    if (!validHyReading(reading)) throw new Error(`Invalid HY observation on CSV line ${index + 2}.`);
    readings.push(reading);
  }
  if (!readings.length) throw new Error("CSV has no valid HY observations.");
  return mergePersonalHy([], readings).readings;
}

const serverStore: PersonalHyStore = { version: 1, readings: [] };
let cachedRaw: string | null | undefined;
let cachedStore = serverStore;
function read() {
  let raw: string | null = null;
  try { raw = window.localStorage.getItem(PERSONAL_HY_KEY); } catch { /* Saving surfaces an error. */ }
  if (raw !== cachedRaw) { cachedRaw = raw; cachedStore = parsePersonalHy(raw); }
  return cachedStore;
}
function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(PERSONAL_EVENT, callback);
  return () => { window.removeEventListener("storage", callback); window.removeEventListener(PERSONAL_EVENT, callback); };
}
export function usePersonalHy(asOf: string) {
  const store = useSyncExternalStore(subscribe, read, () => serverStore);
  return {
    readings: store.readings,
    reading: eligiblePersonalHy(store.readings, asOf),
    save(readings: PersonalHyReading[]) {
      const savedAt = new Date().toISOString();
      window.localStorage.setItem(PERSONAL_HY_KEY, JSON.stringify(mergePersonalHy(read().readings, readings.map((r) => ({ ...r, savedAt })))));
      window.dispatchEvent(new Event(PERSONAL_EVENT));
    },
    clear() { window.localStorage.removeItem(PERSONAL_HY_KEY); window.dispatchEvent(new Event(PERSONAL_EVENT)); },
  };
}
