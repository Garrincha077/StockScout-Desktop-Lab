export const SWING_SETTINGS_KEY = "scout:swing:settings:v1";
export const SWING_PRESETS_KEY = "scout:swing:presets:v1";
export const SWING_SOURCES = {
  kell: "https://theswingreport.com/wp-content/uploads/2024/04/Stock-Selection-Webinar-April-2024.pdf",
  deepvue: "https://deepvue.com/screener/stock-screener-by-trader/oliver-kell-bull-snorts-screener/",
};
export type SwingRow = {
  ticker: string; name?: string | null; exchange?: string | null;
  securityType: "common" | "adr" | "unknown"; asOf: string | null;
  close: number | null; return1dPct: number | null; gapPct: number | null;
  rvol20: number | null; avgVolume20: number | null; avgDollarVolume20: number | null;
  ytdReturnPct: number | null; new52WeekHigh: boolean | null; beta252SPY: number | null;
  quality: { status: "fresh" | "stale" | "missing"; historyBars?: number; priceBasis?: string; issues?: string[]; unavailableMetrics?: Record<string, string> };
};
export type SwingSnapshot = {
  schemaVersion: "stockscout-swing/v1"; sessionDate: string; generatedAt: string | null;
  available?: boolean; status?: string;
  universe: { count?: number; source?: string; [key: string]: unknown };
  coverage: { requested: number; fresh: number; stale: number; missing: number; insufficientHistory: number; metricCoverage?: Record<string, number> };
  benchmarks: Partial<Record<"SPY" | "QQQ", { asOf: string | null; return1dPct: number | null }>>;
  rows: SwingRow[]; definitions?: Record<string, unknown>; sources?: unknown;
};
export const SWING_PRESETS = [
  { id: "bull_snorts", name: "Bull Snorts — Strong Move", metric: "rvol20", source: "Deepvue" },
  { id: "rvol3_up", name: "RVOL 3× — Up Day", metric: "rvol20", source: "Kell slides" },
  { id: "rvol2_up", name: "RVOL 2× — Up Day", metric: "rvol20", source: "Kell slides" },
  { id: "doublers_ytd", name: "Doublers — YTD", metric: "ytdReturnPct", source: "Kell slides" },
  { id: "highs52", name: "52-week Highs", metric: "return1dPct", source: "Kell slides" },
  { id: "gappers", name: "Gappers", metric: "gapPct", source: "Kell slides" },
  { id: "strength_down", name: "Strength on Down Day", metric: "return1dPct", source: "Kell slides" },
] as const;
export type SwingPresetId = typeof SWING_PRESETS[number]["id"];
export type SwingRules = {
  minPrice: number; minAvgDollarVolume20: number; minRvol20: number; minDayGainPct: number;
  requireUpDay: boolean; minYtdReturnPct: number; minGapPct: number;
  requireBeta: boolean; minBeta: number; benchmark: "SPY" | "QQQ"; maxMarketReturnPct: number;
  securityScope: "common" | "common_adr";
};
export type SwingSettings = { version: 1; selectedPresetId: SwingPresetId; overrides: Partial<Record<SwingPresetId, SwingRules>> };
export type SavedSwingPreset = { id: string; name: string; presetId: SwingPresetId; rules: SwingRules };
export const DEFAULT_SWING_SETTINGS: SwingSettings = { version: 1, selectedPresetId: "rvol2_up", overrides: {} };
export function defaultSwingRules(id: SwingPresetId): SwingRules {
  return { minPrice: 5, minAvgDollarVolume20: 5_000_000, minRvol20: id === "rvol2_up" ? 2 : 3,
    minDayGainPct: id === "bull_snorts" ? 3 : 0, requireUpDay: ["bull_snorts", "rvol3_up", "rvol2_up", "strength_down"].includes(id),
    minYtdReturnPct: 100, minGapPct: 3, requireBeta: id === "highs52" || id === "strength_down", minBeta: 1,
    benchmark: "SPY", maxMarketReturnPct: -1, securityScope: id === "doublers_ytd" ? "common" : "common_adr" };
}
function object(v: unknown): v is Record<string, unknown> { return !!v && typeof v === "object" && !Array.isArray(v); }
function finite(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v); }
export function isSwingPresetId(v: unknown): v is SwingPresetId { return SWING_PRESETS.some((p) => p.id === v); }
export function validSwingRules(v: unknown): v is SwingRules {
  if (!object(v)) return false;
  const numeric = ["minPrice", "minAvgDollarVolume20", "minRvol20", "minDayGainPct", "minYtdReturnPct", "minGapPct", "minBeta", "maxMarketReturnPct"];
  return numeric.every((key) => finite(v[key]) && Math.abs(v[key] as number) <= 1e15)
    && (v.minPrice as number) >= 0 && (v.minAvgDollarVolume20 as number) >= 0 && (v.minRvol20 as number) >= 0
    && typeof v.requireUpDay === "boolean" && typeof v.requireBeta === "boolean"
    && ["SPY", "QQQ"].includes(String(v.benchmark)) && ["common", "common_adr"].includes(String(v.securityScope));
}
export function validSwingSettings(v: unknown): v is SwingSettings {
  return object(v) && v.version === 1 && isSwingPresetId(v.selectedPresetId) && object(v.overrides)
    && Object.entries(v.overrides).every(([key, value]) => isSwingPresetId(key) && validSwingRules(value));
}
export function validSavedSwingPresets(v: unknown): v is SavedSwingPreset[] {
  if (!Array.isArray(v) || v.length > 200) return false;
  const ids = new Set<string>();
  return v.every((p) => {
    if (!object(p) || typeof p.id !== "string" || !p.id || p.id.length > 100 || ids.has(p.id)
      || typeof p.name !== "string" || !p.name.trim() || p.name.length > 100 || !isSwingPresetId(p.presetId) || !validSwingRules(p.rules)) return false;
    ids.add(p.id); return true;
  });
}
export function swingRulesAreCustom(id: SwingPresetId, rules: SwingRules) {
  const defaults = defaultSwingRules(id);
  return Object.keys(defaults).some((key) => rules[key as keyof SwingRules] !== defaults[key as keyof SwingRules]);
}
export function swingBenchmarkReason(data: SwingSnapshot, id: SwingPresetId, rules: SwingRules): string | null {
  if (id !== "strength_down") return null;
  const b = data.benchmarks[rules.benchmark];
  if (!b || b.asOf !== data.sessionDate || !finite(b.return1dPct)) return `${rules.benchmark}: the selected session's return is unavailable. The down-day condition cannot be evaluated.`;
  return b.return1dPct > rules.maxMarketReturnPct
    ? `${rules.benchmark} changed ${b.return1dPct.toFixed(2)}% on ${data.sessionDate}; this screen requires ≤ ${rules.maxMarketReturnPct}%.` : null;
}
export function matchesSwing(row: SwingRow, id: SwingPresetId, rules: SwingRules, session: string): boolean {
  if (row.quality.status !== "fresh" || row.asOf !== session || !finite(row.close) || row.close < rules.minPrice
    || !finite(row.avgDollarVolume20) || row.avgDollarVolume20 < rules.minAvgDollarVolume20) return false;
  if (rules.securityScope === "common" ? row.securityType !== "common" : !["common", "adr"].includes(row.securityType)) return false;
  if (rules.requireUpDay && (!finite(row.return1dPct) || row.return1dPct <= rules.minDayGainPct)) return false;
  if (rules.requireBeta && (!finite(row.beta252SPY) || row.beta252SPY <= rules.minBeta)) return false;
  switch (id) {
    case "bull_snorts": case "rvol3_up": case "rvol2_up": return finite(row.rvol20) && row.rvol20 >= rules.minRvol20;
    case "doublers_ytd": return finite(row.ytdReturnPct) && row.ytdReturnPct > rules.minYtdReturnPct;
    case "highs52": return row.new52WeekHigh === true;
    case "gappers": return finite(row.gapPct) && row.gapPct > rules.minGapPct;
    case "strength_down": return finite(row.return1dPct) && row.return1dPct > (rules.requireUpDay ? rules.minDayGainPct : 0);
  }
}
export function selectSwingRows(data: SwingSnapshot, id: SwingPresetId, rules: SwingRules): SwingRow[] {
  if (swingBenchmarkReason(data, id, rules)) return [];
  const metric = SWING_PRESETS.find((p) => p.id === id)!.metric;
  return data.rows.filter((row) => matchesSwing(row, id, rules, data.sessionDate))
    .sort((a, b) => ((b[metric] ?? -Infinity) - (a[metric] ?? -Infinity)) || a.ticker.localeCompare(b.ticker));
}
