import type { PersonalHyReading } from "./personalHy";

type Observation = { value?: number | null; observed_at?: string | null; source?: string; status?: string; age_days?: number | null; cache_used?: boolean };
type Tier = { level: number; rsi_max: number; vix_min: number; hy_min: number; required: number };

// Exact legacy fallback from pipeline/market_stress.py::_TIERS. New snapshots
// provide rule_tiers so the browser uses the rules recorded with that scan.
export const LEGACY_STRESS_TIERS: Tier[] = [
  { level: 3, rsi_max: 30, vix_min: 40, hy_min: 8, required: 3 },
  { level: 2, rsi_max: 33, vix_min: 30, hy_min: 6, required: 2 },
  { level: 1, rsi_max: 40, vix_min: 25, hy_min: 4.5, required: 2 },
];
const LABELS = ["Calm", "Bull-market reset", "Cyclical bear", "Systemic panic"];
const finite = (value: unknown): number | null => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
const isoDate = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(`${value}T00:00:00Z`)) && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;

export function withPersonalHyStress(stress: Record<string, unknown> | undefined, reading: PersonalHyReading | null | undefined, asOf: string): Record<string, unknown> | undefined {
  if (!stress || !reading || !isoDate(asOf) || !isoDate(reading.date) || reading.date > asOf || finite(reading.value) == null) return stress;
  const age = Math.round((Date.parse(`${asOf}T00:00:00Z`) - Date.parse(`${reading.date}T00:00:00Z`)) / 86_400_000);
  const recorded = stress.components as Record<string, Observation> | undefined;
  const components: Record<string, Observation> = {
    weekly_rsi: { value: finite(stress.weekly_rsi), source: "archived_weekly_rsi", status: "unknown_date", ...recorded?.weekly_rsi },
    vix: { value: finite(stress.vix), source: stress.vix_source as string | undefined, status: "unknown_date", ...recorded?.vix },
    hy_spread: { value: reading.value, observed_at: reading.date, source: reading.source === "fred_csv" ? "personal_fred_csv" : "personal_manual", status: age > 7 ? "stale" : "fresh", age_days: age, cache_used: false },
  };
  const rsi = finite(components.weekly_rsi.value);
  const vix = finite(components.vix.value);
  const hy = reading.value;
  const tiers = Array.isArray(stress.rule_tiers) && stress.rule_tiers.length && stress.rule_tiers.every((tier) => tier && [1, 2, 3].includes(tier.level) && [1, 2, 3].includes(tier.required) && [tier.rsi_max, tier.vix_min, tier.hy_min].every((value) => finite(value) != null))
    ? (stress.rule_tiers as Tier[]).slice().sort((a, b) => b.level - a.level) : LEGACY_STRESS_TIERS;
  let level = 0;
  let conditions: string[] = [];
  for (const tier of tiers) {
    const met = [rsi != null && rsi <= tier.rsi_max ? `rsi<=${tier.rsi_max}` : null, vix != null && vix >= tier.vix_min ? `vix>=${tier.vix_min}` : null, hy >= tier.hy_min ? `hy>=${tier.hy_min}` : null].filter((value): value is string => !!value);
    if (met.length >= tier.required) { level = tier.level; conditions = met; break; }
  }
  const available = Object.values(components).filter((component) => finite(component.value) != null).length;
  const current = Object.values(components).filter((component) => finite(component.value) != null && ["fresh", "cached"].includes(component.status ?? "") && isoDate(component.observed_at) && component.observed_at <= asOf && (Date.parse(`${asOf}T00:00:00Z`) - Date.parse(`${component.observed_at}T00:00:00Z`)) / 86_400_000 <= 7).length;
  const proxy = String(components.vix.source ?? "").includes("proxy");
  const provisional = current < 3 || proxy;
  return { ...stress, level, label: LABELS[level], hy_spread: hy, conditions_met: conditions, components,
    personal_hy: true, as_of: asOf, available_components: available, current_components: current, total_components: 3,
    data_status: available === 0 ? "unavailable" : provisional ? "provisional" : "complete", level_provisional: provisional,
    missing_components: Object.entries(components).filter(([, value]) => finite(value.value) == null).map(([key]) => key),
    stale_components: Object.entries(components).filter(([, value]) => value.status === "stale" || value.status === "unknown_date").map(([key]) => key),
  };
}
