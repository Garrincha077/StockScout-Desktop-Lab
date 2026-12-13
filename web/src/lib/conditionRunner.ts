import type { AlertsStore } from "./alerts";
import type { ChartDrawing } from "./drawings";
import type { NamedWatchlist } from "./namedWatchlists";
import type { OhlcvBar } from "./types";
import { evaluatePriceCondition, evaluateDrawingCondition, type ConditionCheck } from "./localConditions.ts";
import { matchCondition, type FilterGroup, type Row } from "./screener/filters.ts";

/** Three-valued filters preserve missing evidence, including negative membership tests. */
export function filterEvidence(row: Row, group: FilterGroup): boolean | null {
  const values = [...group.conditions.map(c => {
    const v = row[c.field];
    if (["is_set", "is_unset"].includes(c.op)) return matchCondition(row, c);
    if (v == null || typeof v === "string" && !v.trim() || typeof v === "number" && !Number.isFinite(v)) return null;
    if (["between", "gte", "lte", "gt", "lt", "eq", "neq"].includes(c.op) && !(typeof v === "number" || typeof v === "string" && Number.isFinite(Number(v.replace(/[$,%]/g, ""))))) return null;
    if (["is_true", "is_false"].includes(c.op) && typeof v !== "boolean") return null;
    return matchCondition(row, c);
  }), ...group.groups.map(g => filterEvidence(row, g))];
  if (!values.length) return true;
  if (group.logic === "ALL") return values.includes(false) ? false : values.includes(null) ? null : true;
  return values.includes(true) ? true : values.includes(null) ? null : false;
}
export type ConditionReader = { candidates: (run: string) => Promise<Row[]>; excluded: (run: string) => Promise<Row[]>; ohlcv: (run: string, ticker: string, days: number, interval: "d") => Promise<OhlcvBar[]>; runStats: (run: string) => Promise<Record<string, unknown>> };
export async function evaluateSnapshotConditions(store: AlertsStore, run: string, lists: NamedWatchlist[], activeId: string | null, drawings: ChartDrawing[], api: ConditionReader): Promise<ConditionCheck[]> {
  const session = run.slice(0,10);
  const tickers = [...new Set([...store.price, ...store.drawing].filter(a => a.enabled).map(a => a.ticker))];
  const needRows = [...store.screen, ...store.watchlist].some(a => a.enabled);
  const [candidateResult, excludedResult, statsResult] = await Promise.allSettled([needRows ? api.candidates(run) : Promise.resolve([]), needRows ? api.excluded(run) : Promise.resolve([]), api.runStats(run)]);
  const previousSession = statsResult.status === "fulfilled" && typeof statsResult.value.previousTradingSession === "string" ? statsResult.value.previousTradingSession : null;
  const bars = new Map<string, OhlcvBar[]>();
  // Bound network concurrency even when a large watchlist has many price rules.
  for (let i = 0; i < tickers.length; i += 4) {
    const names = tickers.slice(i, i + 4);
    const results = await Promise.allSettled(names.map(t => api.ohlcv(run, t, 10, "d")));
    names.forEach((t, n) => bars.set(t, results[n].status === "fulfilled" ? results[n].value : []));
  }
  const checks: ConditionCheck[] = [];
  for (const a of store.price.filter(a => a.enabled)) checks.push(evaluatePriceCondition(a, bars.get(a.ticker) ?? [], session, previousSession));
  for (const a of store.drawing.filter(a => a.enabled)) {
    const drawing = drawings.find(d => d.id === a.drawing_id && d.ticker === a.ticker);
    if (drawing && !["horizontal", "trendline", "ray", "rectangle"].includes(drawing.type)) checks.push({ kind: "drawing", id: a.id ?? "", name: a.name || a.ticker, ticker: a.ticker, status: "unavailable", date: session, explanation: "Supported drawings: horizontal lines, trendlines, rays and rectangle zones." });
    else checks.push(evaluateDrawingCondition(a, bars.get(a.ticker) ?? [], session, a.drawing_id ? drawing?.points ?? [] : a.points ?? [], drawing?.type === "rectangle", previousSession));
  }
  const complete = candidateResult.status === "fulfilled" && excludedResult.status === "fulfilled";
  const unique = complete ? [...new Map([...candidateResult.value, ...excludedResult.value].map(r => [r.ticker, r])).values()] : [];
  for (const kind of ["screen", "watchlist"] as const) for (const a of store[kind].filter(a => a.enabled)) {
    const base = { kind, id: a.id ?? "", name: a.name || "Saved condition", date: session };
    const list = kind === "watchlist" ? lists.find(l => l.id === ("watchlist_id" in a && a.watchlist_id || activeId)) : null;
    if (!complete || kind === "watchlist" && !list) { checks.push({ ...base, status: "unavailable", explanation: "Required snapshot data or saved watchlist unavailable." }); continue; }
    const scope = list ? unique.filter(r => list.tickers.includes(String(r.ticker))) : unique;
    let matched = 0, unknown = 0;
    const ruleChecks: ConditionCheck[] = [], evaluatedTickers: string[] = [];
    for (const row of scope) {
      const stale = /stale|future|missing/i.test(String(row.data_status ?? "")) || typeof row.last_bar === "string" && row.last_bar !== session;
      const result = stale ? null : filterEvidence(row, a.filter);
      if (result === null) unknown++;
      else evaluatedTickers.push(String(row.ticker));
      if (result === true) { matched++; ruleChecks.push({ ...base, ticker: String(row.ticker), status: "matched", explanation: "Saved filter matches this snapshot row.", close: typeof row.price === "number" && Number.isFinite(row.price) ? row.price : undefined }); }
    }
    const missing = list ? list.tickers.filter(t => !scope.some(r => r.ticker === t)).length : 0;
    if (unknown || missing) ruleChecks.push({ ...base, status: "unavailable", explanation: `${unknown} rows lack current required fields; ${missing} watchlist tickers are outside the candidate / excluded snapshot.` });
    if (!matched && !unknown && !missing) ruleChecks.push({ ...base, status: "not_met", explanation: "No row in the selected candidate / excluded scope matched." });
    ruleChecks[0].evaluatedTickers = evaluatedTickers;
    checks.push(...ruleChecks);
  }
  return checks;
}
