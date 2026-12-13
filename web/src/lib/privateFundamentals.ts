import { validIsoDate } from "./personalHy.ts";
import { validTicker } from "./personalReview.ts";

export const PRIVATE_FMP_KEY = "scout:fundamentals:fmp-private:v1";
export const PRIVATE_VALUE_KEY = "scout:fundamentals:value-inputs:v1";
export const RYAN_SOURCE = "https://github.com/RyanJHamby/stock-screener/blob/00381af2136ac740a284ff7631c2e41a92cefb17/src/screening/screener.py";
export type Profile = { ticker: string; name: string | null; sector: string | null; industry: string | null; currency: string | null; marketCap: number | null; ipoDate: string | null };
export type Income = { ticker: string; periodEnd: string; publicDate: string | null; currency: string | null; revenue: number | null; netIncome: number | null; epsDiluted: number | null; grossProfit: number | null; operatingIncome: number | null };
export type Dataset<T> = { status: string; fetchedAt: string | null; value: T | null };
export type PrivateFmpRow = { ticker: string; profile: Dataset<Profile>; income: Dataset<Income[]> };
export type PrivateFmp = { version: 1; sessionDate: string; generatedAt: string; rows: PrivateFmpRow[] };
export type ValueInput = { ticker: string; date: string; source: string; pe: number | null; pb: number | null; fcfYieldPct: number | null; debtEquityPct: number | null };
export type ValueInputs = { version: 1; rows: ValueInput[] };
const statuses = new Set(["ready", "missing", "stale", "no_data", "plan_unavailable", "authentication_failed", "rate_limited", "network_error", "provider_error", "invalid_response", "response_too_large"]);
const obj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const nullableNum = (v: unknown) => v === null || num(v);
const nullableText = (v: unknown) => v === null || typeof v === "string" && v.length <= 200;
const isoStamp = (v: unknown): v is string => typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v) && Number.isFinite(Date.parse(v));
function keys(v: Record<string, unknown>, expected: string[]) { return Object.keys(v).length === expected.length && expected.every((k) => Object.hasOwn(v, k)); }
function validProfile(v: unknown): v is Profile {
  return obj(v) && keys(v, ["ticker", "name", "sector", "industry", "currency", "marketCap", "ipoDate"]) && validTicker(v.ticker)
    && [v.name, v.sector, v.industry, v.currency].every(nullableText) && nullableNum(v.marketCap) && (v.marketCap === null || (v.marketCap as number) >= 0) && (v.ipoDate === null || validIsoDate(v.ipoDate));
}
function validIncome(v: unknown): v is Income {
  return obj(v) && keys(v, ["ticker", "periodEnd", "publicDate", "currency", "revenue", "netIncome", "epsDiluted", "grossProfit", "operatingIncome"]) && validTicker(v.ticker)
    && validIsoDate(v.periodEnd) && (v.publicDate === null || validIsoDate(v.publicDate)) && nullableText(v.currency)
    && [v.revenue, v.netIncome, v.epsDiluted, v.grossProfit, v.operatingIncome].every(nullableNum) && (v.revenue === null || (v.revenue as number) >= 0);
}
function dataset<T>(v: unknown, valueValid: (v: unknown) => v is T): v is Dataset<T> {
  return obj(v) && keys(v, ["status", "fetchedAt", "value"]) && statuses.has(String(v.status)) && (v.fetchedAt === null || isoStamp(v.fetchedAt)) && (v.value === null || valueValid(v.value));
}
export function validPrivateFmp(v: unknown): v is PrivateFmp {
  if (!obj(v) || !keys(v, ["version", "sessionDate", "generatedAt", "rows"]) || v.version !== 1 || !validIsoDate(v.sessionDate) || !isoStamp(v.generatedAt) || !Array.isArray(v.rows) || v.rows.length > 7000) return false;
  const seen = new Set<string>();
  return v.rows.every((r) => {
    if (!obj(r) || !keys(r, ["ticker", "profile", "income"]) || !validTicker(r.ticker) || seen.has(r.ticker)) return false;
    seen.add(r.ticker);
    return dataset(r.profile, validProfile) && dataset(r.income, (a): a is Income[] => Array.isArray(a) && a.length <= 5 && a.every(validIncome))
      && (!r.profile.value || r.profile.value.ticker === r.ticker) && (!r.income.value || r.income.value.every((i) => i.ticker === r.ticker));
  });
}
/** Strip provider extras before storage, including credentials, URLs and raw payloads. */
export function parseFmpImport(raw: string): PrivateFmp {
  if (raw.length > 4_000_000) throw new Error("Private import exceeds 4 MB.");
  const v: unknown = JSON.parse(raw);
  if (!obj(v) || v.schemaVersion !== "stockscout-fmp-private/v1" || v.publicationPolicy !== "private_browser_only" || !Array.isArray(v.rows)) throw new Error("Expected a StockScout private FMP file.");
  const select = (value: unknown, allowed: string[]) => obj(value) ? Object.fromEntries(allowed.map((k) => [k, value[k] ?? null])) : null;
  const rows = v.rows.map((r) => {
    if (!obj(r) || !obj(r.profile) || !obj(r.income)) throw new Error("Invalid private row.");
    return { ticker: r.ticker, profile: { status: r.profile.status, fetchedAt: r.profile.fetchedAt, value: select(r.profile.value, ["ticker", "name", "sector", "industry", "currency", "marketCap", "ipoDate"]) },
      income: { status: r.income.status, fetchedAt: r.income.fetchedAt, value: Array.isArray(r.income.value) ? r.income.value.map((i) => select(i, ["ticker", "periodEnd", "publicDate", "currency", "revenue", "netIncome", "epsDiluted", "grossProfit", "operatingIncome"])) : null } };
  });
  const result = { version: 1, sessionDate: v.sessionDate, generatedAt: v.generatedAt, rows };
  if (!validPrivateFmp(result)) throw new Error("Private file contains invalid dates, numbers or duplicate symbols.");
  return result;
}
/** Incremental quota-limited files must not erase observations they did not refresh. */
export function mergePrivateFmp(previous: PrivateFmp | null, incoming: PrivateFmp): PrivateFmp {
  if (!previous) return incoming;
  const choose = <T,>(prior: Dataset<T>, next: Dataset<T>): Dataset<T> => {
    if (next.status === "missing" && next.fetchedAt === null) return prior;
    if (prior.fetchedAt && (!next.fetchedAt || Date.parse(prior.fetchedAt) > Date.parse(next.fetchedAt))) return prior;
    return next;
  };
  const rows = new Map(previous.rows.map((r) => [r.ticker, r]));
  for (const next of incoming.rows) {
    const prior = rows.get(next.ticker);
    rows.set(next.ticker, prior ? { ticker: next.ticker, profile: choose(prior.profile, next.profile), income: choose(prior.income, next.income) } : next);
  }
  const result = { ...incoming, rows: [...rows.values()] };
  if (!validPrivateFmp(result) || JSON.stringify(result).length > 4_000_000) throw new Error("Combined private data exceeds the import limit; back up and clear older data first.");
  return result;
}
export function validValueInputs(v: unknown): v is ValueInputs {
  if (!obj(v) || !keys(v, ["version", "rows"]) || v.version !== 1 || !Array.isArray(v.rows) || v.rows.length > 7000) return false;
  const seen = new Set<string>();
  return v.rows.every((r) => {
    if (!obj(r) || !keys(r, ["ticker", "date", "source", "pe", "pb", "fcfYieldPct", "debtEquityPct"]) || !validTicker(r.ticker) || !validIsoDate(r.date) || typeof r.source !== "string" || !r.source.trim() || r.source.length > 200 || seen.has(r.ticker) || ![r.pe, r.pb, r.fcfYieldPct, r.debtEquityPct].every(nullableNum)) return false;
    seen.add(r.ticker); return true;
  });
}
export function eligibleDataset<T>(item: Dataset<T> | undefined, session: string, ttl: number, now = Date.now()): T | null {
  if (!item || item.status !== "ready" || !item.fetchedAt || !validIsoDate(session)) return null;
  const age = now - Date.parse(item.fetchedAt);
  return age >= 0 && age <= ttl * 86_400_000 ? item.value : null;
}
/** Ryan Hamby's MIT-licensed value formula; unavailable terms never become zero or neutral observations. */
export function ryanValueScore(input: ValueInput | undefined, session: string) {
  const terms = [
    { key: "pe" as const, label: "P/E", max: 40, points: (x: number) => x <= 15 ? 40 : x <= 30 ? 40 - (x - 15) / 15 * 20 : Math.max(0, 20 - (x - 30)) },
    { key: "pb" as const, label: "P/B", max: 30, points: (x: number) => x <= 1.5 ? 30 : x <= 3 ? 30 - (x - 1.5) / 1.5 * 20 : Math.max(0, 10 - (x - 3) * 5) },
    { key: "fcfYieldPct" as const, label: "FCF yield %", max: 20, points: (x: number) => Math.min(20, Math.max(0, x * 4)) },
    { key: "debtEquityPct" as const, label: "Debt/equity %", max: 10, points: (x: number) => x <= 50 ? 10 : x <= 100 ? 10 - (x - 50) / 10 : Math.max(0, 5 - (x - 100) / 20) },
  ];
  const age = input ? (Date.parse(session) - Date.parse(input.date)) / 86_400_000 : NaN;
  const dateReady = Number.isFinite(age) && age >= 0 && age <= 30;
  const parts = terms.map((term) => {
    const value = input?.[term.key] ?? null;
    const meaningful = num(value) && (term.key === "pe" || term.key === "pb" ? value > 0 : term.key === "debtEquityPct" ? value >= 0 : true);
    return { ...term, value, points: dateReady && meaningful ? term.points(value as number) : null };
  });
  const coverage = parts.reduce((sum, part) => sum + (part.points === null ? 0 : part.max), 0);
  const earned = parts.reduce((sum, part) => sum + (part.points ?? 0), 0);
  return { parts, coverage, score: coverage === 100 ? Math.round(earned * 100) / 100 : null, reason: !input ? "No private inputs" : !dateReady ? "Inputs are future-dated or over 30 calendar days old" : coverage < 100 ? "Incomplete or non-meaningful ratios" : null };
}
export function annualGrowth(rows: Income[] | null, session: string) {
  const eligible = (rows ?? []).filter((r) => r.publicDate && r.publicDate <= session && r.periodEnd <= session).sort((a, b) => b.periodEnd.localeCompare(a.periodEnd));
  const latest = eligible[0], prior = eligible[1];
  const gap = latest && prior ? (Date.parse(latest.periodEnd) - Date.parse(prior.periodEnd)) / 86_400_000 : NaN;
  const age = latest ? (Date.parse(session) - Date.parse(latest.periodEnd)) / 86_400_000 : NaN;
  const consecutive = gap >= 300 && gap <= 430 && !!latest?.currency && latest.currency === prior?.currency;
  const growth = (a: number | null | undefined, b: number | null | undefined) => consecutive && num(a) && num(b) && b > 0 ? (a / b - 1) * 100 : null;
  const margin = (income: number | null | undefined, revenue: number | null | undefined) => num(income) && num(revenue) && revenue > 0 ? income / revenue * 100 : null;
  const fresh = age >= 0 && age <= 550;
  return { latest, prior, fresh, revenueYoY: fresh ? growth(latest?.revenue, prior?.revenue) : null, epsYoY: fresh ? growth(latest?.epsDiluted, prior?.epsDiluted) : null,
    operatingMargin: fresh ? margin(latest?.operatingIncome, latest?.revenue) : null, netMargin: fresh ? margin(latest?.netIncome, latest?.revenue) : null,
    epsTurnaround: fresh && consecutive && num(latest?.epsDiluted) && num(prior?.epsDiluted) && prior.epsDiluted < 0 && latest.epsDiluted > 0 };
}
