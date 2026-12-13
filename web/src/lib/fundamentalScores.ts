import { ryanValueScore } from "./privateFundamentals.ts";

export const FUNDAMENTAL_MODEL = "stockscout-growth/v1";
export const PRIVATE_ACCESS_KEY = "scout:private-access:v1"; // Deliberately excluded from workspace backups.
export type GrowthMetrics = {
  revenueYoY: number | null; epsYoY: number | null; revenueQoQ: number | null;
  operatingMargin: number | null; netMargin: number | null;
  periodEnd: string | null; publicDate: string | null; observedAt: string | null;
  epsTurnaround: boolean; epsChange: number | null; inventoryQoQ: number | null;
  source?: string | null; dateQuality?: string; inventoryPeriodEnd?: string | null;
};
export type FundamentalRecord = {
  ticker: string; source: string; status: string; observedAt: string | null;
  profile: { name: string | null; ipoDate: string | null; currency: string | null; observedAt?: string | null };
  growth: GrowthMetrics;
  value: { date: string; source: string; observedAt: string | null; pe: number | null; pb: number | null; fcfYieldPct: number | null; debtEquityPct: number | null } | null;
  reasons: string[];
};
export type FundamentalIndex = { schemaVersion: "stockscout-fundamentals/v2"; sessionDate: string; generatedAt: string; dataVersion: string; rows: FundamentalRecord[]; coverage: Record<string, number> };
export const GROWTH_TERMS = [
  { key: "revenueYoY", label: "Revenue YoY", max: 30, cap: 25 },
  { key: "epsYoY", label: "Diluted EPS YoY", max: 30, cap: 50 },
  { key: "revenueQoQ", label: "Mean revenue QoQ (3 changes)", max: 20, cap: 10 },
  { key: "operatingMargin", label: "Operating margin TTM", max: 10, cap: 20 },
  { key: "netMargin", label: "Net margin TTM", max: 10, cap: 15 },
] as const;

export function growthScore(metrics: GrowthMetrics | undefined, usable = true) {
  const parts = GROWTH_TERMS.map(term => {
    const value = metrics?.[term.key] ?? null;
    return { ...term, value, points: usable && typeof value === "number" && Number.isFinite(value) ? Math.max(0, Math.min(1, value / term.cap)) * term.max : null };
  });
  const coverage = parts.reduce((sum, p) => sum + (p.points === null ? 0 : p.max), 0);
  return { parts, coverage, score: coverage === 100 ? Math.round(parts.reduce((sum, p) => sum + (p.points ?? 0), 0) * 100) / 100 : null };
}

/** A retrieval timestamp is never a historical filing date. Latest views explicitly show current reference. */
export function fundamentalScores(record: FundamentalRecord | undefined, session: string, latestSession: string, now = Date.now()) {
  const current = session.slice(0, 10) === latestSession;
  const g = record?.growth;
  const age = g?.observedAt ? (now - Date.parse(g.observedAt)) / 86400000 : Infinity;
  const periodAge = g?.periodEnd ? (Date.parse(latestSession) - Date.parse(g.periodEnd)) / 86400000 : Infinity;
  const dated = current || !!g?.publicDate && g.publicDate <= session.slice(0, 10) && !!g.observedAt && g.observedAt.slice(0, 10) <= session.slice(0, 10);
  const publicationKnown = !g?.publicDate || Date.parse(g.publicDate) <= now;
  const growthUsable = age >= 0 && age <= 14 && periodAge >= 0 && periodAge <= 200 && dated && publicationKnown;
  const growth = growthScore(g, growthUsable);
  const v = record?.value;
  const valueAge = v ? (Date.parse(latestSession) - Date.parse(v.date)) / 86400000 : Infinity;
  const valueObservedAge = v?.observedAt ? (now - Date.parse(v.observedAt)) / 86400000 : Infinity;
  const valueDated = current || !!v?.observedAt && v.observedAt.slice(0, 10) <= session.slice(0, 10);
  const value = ryanValueScore(v && valueAge >= 0 && valueAge <= 7 && valueObservedAge >= 0 && valueObservedAge <= 7 && valueDated ? { ...v, ticker: record!.ticker } : undefined, session.slice(0, 10));
  const availability = !dated ? "Current reference unavailable for this historical session" : !publicationKnown ? "Publication is future dated" : !growthUsable && g?.periodEnd ? "Quarterly reference is stale, future dated or too old" : null;
  return { growth, value, currentReference: current, reason: !record ? "Not refreshed yet" : [availability, ...record.reasons].filter(Boolean).join(" · ") };
}
