/** Server-side adapter over a finished, bundled scan. Never calls the desktop API. */
import { readFile, realpath } from "node:fs/promises";
import path from "node:path";
import { gunzipSync } from "node:zlib";
import type { CandidateDetail, CandidateRow, DiffEntry, DiffContext, GroupHistory, OhlcvBar, RunSummary, StageBreadth, StageComparisonRow, StagePoint, StageWeekChanges } from "./types";
import type { SwingSnapshot } from "./swing";

const SCHEMA_VERSION = "stockscout-desktop-mobile/v1";
const RUN_ID = /^\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\))?$/;
const TICKER = /^[A-Z0-9][A-Z0-9._-]{0,19}$/;
const MAX_CHART_BARS = 3000;

export type SnapshotRun = RunSummary & { market_data_date?: string; [key: string]: unknown };
export type SnapshotManifest = {
  schemaVersion: typeof SCHEMA_VERSION;
  generatedAt: string;
  sourceCommit: string;
  runs: SnapshotRun[];
  [key: string]: unknown;
};

export class SnapshotError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "SnapshotError";
    this.status = status;
  }
}

function normalRunId(value: string): string {
  let decoded = value;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const next = decodeURIComponent(decoded);
      if (next === decoded) break;
      decoded = next;
    } catch {
      throw new SnapshotError(400, "Invalid run ID");
    }
  }
  if (!RUN_ID.test(decoded)) throw new SnapshotError(400, "Invalid run ID");
  return decoded;
}

function normalTicker(value: string): string {
  const ticker = value.toUpperCase();
  if (!TICKER.test(ticker) || ticker.includes("..")) {
    throw new SnapshotError(400, "Invalid ticker");
  }
  return ticker;
}

function tickerFile(ticker: string): string {
  return /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(ticker) ? `_${ticker}` : ticker;
}

function numberParam(query: URLSearchParams, key: string, fallback: number): number {
  const raw = query.get(key);
  if (raw === null) return fallback;
  const value = Number(raw);
  if (!Number.isFinite(value) || !Number.isInteger(value)) {
    throw new SnapshotError(400, `Invalid ${key}`);
  }
  return value;
}

function score(row: CandidateRow): number {
  return row.focus_score || row.score || 0;
}

/** Same focus eligibility and stable score order as the desktop get_focus endpoint. */
export function focusCandidates(rows: CandidateRow[], limit = 60): CandidateRow[] {
  const focus = rows.filter((row) =>
    ["actionable_now", "near_actionable"].includes(row.actionability)
    || score(row) >= 70
    || (row.accumulation_score || 0) >= 70
    || (row.long_base_score || 0) >= 70
    || (row.crash_base_score || 0) >= 65
    || (row.secular_recovery_score || 0) >= 70
    || String(row.special_alert_level || "").startsWith("tier")
    || ((row.rwb_squeeze_score || 0) >= 70 && row.rwb_squeeze_phase !== "watch_squeeze")
    || ((row.ema_stack_launch_score || 0) >= 70 && row.ema_stack_phase !== "coil_watch")
    || ((row.ma_cluster_score || 0) >= 70 && !["pre_breakout", "weak_breakout", "extended"].includes(row.ma_cluster_phase || ""))
  );
  return focus.sort((a, b) => score(b) - score(a)).slice(0, Math.max(1, Math.min(limit, 200)));
}

/** DuckDB convention: Monday-based weeks, stamped with the last actual trading day. */
export function aggregateBars(bars: OhlcvBar[], interval: "d" | "w" | "m", days: number): OhlcvBar[] {
  const limit = Math.min(MAX_CHART_BARS, days <= 0 ? MAX_CHART_BARS : Math.max(1, Math.floor(days / ({ d: 1, w: 5, m: 21 }[interval]))));
  if (interval === "d") return bars.slice(-limit);
  const buckets = new Map<string, OhlcvBar>();
  for (const bar of bars) {
    let bucket = bar.time.slice(0, 7);
    if (interval === "w") {
      const stamp = new Date(`${bar.time}T00:00:00Z`);
      stamp.setUTCDate(stamp.getUTCDate() - ((stamp.getUTCDay() + 6) % 7));
      bucket = stamp.toISOString().slice(0, 10);
    }
    const current = buckets.get(bucket);
    if (!current) buckets.set(bucket, { ...bar });
    else {
      current.time = bar.time;
      current.high = Math.max(current.high, bar.high);
      current.low = Math.min(current.low, bar.low);
      current.close = bar.close;
      current.volume += bar.volume;
    }
  }
  return [...buckets.values()].slice(-limit);
}

export function diffCandidates(today: CandidateRow[], previous: CandidateRow[]): DiffEntry[] {
  const current = new Map(today.map((row) => [row.ticker, row.actionability || "watch"]));
  const prior = new Map(previous.map((row) => [row.ticker, row.actionability || "watch"]));
  const rank: Record<string, number> = { actionable_now: 3, near_actionable: 2, watch: 1 };
  const out: DiffEntry[] = [];
  for (const [ticker, todayActionability] of current) {
    const yesterday = prior.get(ticker);
    const status = yesterday === undefined ? "new"
      : (rank[todayActionability] || 0) > (rank[yesterday] || 0) ? "promoted"
        : (rank[todayActionability] || 0) < (rank[yesterday] || 0) ? "demoted" : "unchanged";
    out.push({ ticker, status, today_actionability: todayActionability, yesterday_actionability: yesterday ?? null });
  }
  for (const [ticker, yesterdayActionability] of prior) {
    if (!current.has(ticker)) out.push({ ticker, status: "dropped", today_actionability: null, yesterday_actionability: yesterdayActionability });
  }
  return out;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

type HistorySession = { run_id: string; date: string; rows: CandidateRow[] };
type ScanHistory = { sessions: HistorySession[]; tracking?: Record<string, unknown> };

export function snapshotRoot() { return process.env.STOCKSCOUT_SNAPSHOT_ROOT || path.join(process.cwd(), "snapshot-data"); }

export class SnapshotRepository {
  private readonly root: string;

  constructor(root = snapshotRoot()) {
    this.root = root;
  }

  private async json<T>(relative: string, optional = false): Promise<T | undefined> {
    const absoluteRoot = path.resolve(this.root);
    const target = path.resolve(absoluteRoot, relative);
    if (!target.startsWith(`${absoluteRoot}${path.sep}`)) throw new SnapshotError(400, "Invalid snapshot path");
    for (const compressed of [false, true]) {
      try {
        // Check the resolved path as well: a symlink must not expose files outside the bundle.
        const [actualRoot, actualTarget] = await Promise.all([realpath(absoluteRoot), realpath(compressed ? `${target}.gz` : target)]);
        if (!actualTarget.startsWith(`${actualRoot}${path.sep}`)) throw new SnapshotError(400, "Invalid snapshot path");
        const bytes = await readFile(actualTarget);
        const content = compressed ? gunzipSync(bytes, { maxOutputLength: 100 * 1024 * 1024 }) : bytes;
        return JSON.parse(content.toString("utf8")) as T;
      } catch (error) {
        if (error instanceof SnapshotError) throw error;
        if ((error as NodeJS.ErrnoException).code === "ENOENT") continue;
        throw new SnapshotError(503, "The published snapshot could not be read");
      }
    }
    if (optional) return undefined;
    throw new SnapshotError(404, "This data is not included in the published snapshot");
  }

  private async commonJson<T>(file: string): Promise<T | undefined> {
    return (await this.json<T>(`data/common/${file}`, true))
      ?? (await this.json<T>(`common/${file}`, true))
      ?? this.json<T>(file, true);
  }

  async manifest(): Promise<SnapshotManifest> {
    const value = await this.json<SnapshotManifest>("manifest.json");
    if (!value || value.schemaVersion !== SCHEMA_VERSION || !Array.isArray(value.runs)
      || typeof value.generatedAt !== "string" || typeof value.sourceCommit !== "string") {
      throw new SnapshotError(503, "The published snapshot manifest is invalid");
    }
    const names = value.runs.map((run) => normalRunId(String(run.date || run.run_id || "")));
    if (new Set(names).size !== names.length) throw new SnapshotError(503, "Duplicate runs in snapshot manifest");
    return value;
  }

  async runs(): Promise<SnapshotRun[]> {
    const manifest = await this.manifest();
    const runs = manifest.runs.map((run) => ({ ...run, date: normalRunId(String(run.date || run.run_id)), run_id: String(run.run_id || run.date) }));
    if (typeof manifest.latestRun === "string") {
      const latest = normalRunId(manifest.latestRun);
      if (!runs.some((run) => run.date === latest)) throw new SnapshotError(503, "Latest run is missing from snapshot manifest");
      runs.sort((a, b) => Number(b.date === latest) - Number(a.date === latest));
    }
    return runs;
  }

  async latest(): Promise<{ date: string; run_id: string; base_date: string; display_label: string }> {
    const [latest] = await this.runs();
    if (!latest) throw new SnapshotError(404, "No completed scan has been published yet");
    return { date: latest.date, run_id: latest.run_id, base_date: latest.base_date || latest.date.slice(0, 10), display_label: latest.display_label || latest.date };
  }

  private async runId(requested: string): Promise<string> {
    const run = normalRunId(requested);
    if (!(await this.runs()).some((row) => row.date === run)) throw new SnapshotError(404, "Run is not included in this snapshot");
    return run;
  }

  private async runJson<T>(run: string, file: string, optional = false): Promise<T | undefined> {
    return this.json<T>(`data/runs/${await this.runId(run)}/${file}`, optional);
  }

  async candidates(run: string): Promise<CandidateRow[]> {
    const rows = await this.runJson<CandidateRow[]>(run, "candidates.json");
    if (!Array.isArray(rows)) throw new SnapshotError(503, "Candidate snapshot is invalid");
    return rows;
  }

  async diffContext(run: string, requestedPrevious?: string | null): Promise<DiffContext> {
    const current = await this.runId(run);
    const date = current.slice(0, 10);
    const runs = await this.runs();
    let previous: string | null = null;
    let priorRows: CandidateRow[] | undefined;
    if (requestedPrevious) {
      previous = await this.runId(requestedPrevious);
      if (previous === current || previous.slice(0, 10) > date) throw new SnapshotError(400, "Choose an earlier comparison run");
      priorRows = await this.candidates(previous);
    } else {
      const history = await this.commonJson<ScanHistory>("scan-history.json");
      const prior = history?.sessions?.filter((session) => session.date < date && Array.isArray(session.rows))
        .sort((a, b) => b.date.localeCompare(a.date))[0];
      if (prior) { previous = normalRunId(prior.run_id); priorRows = prior.rows; }
      else {
        const priorRuns = runs.filter((item) => (item.base_date || item.date.slice(0, 10)) < date)
          .sort((a, b) => b.date.localeCompare(a.date));
        for (const priorRun of priorRuns) {
          const stats = await this.runJson<{ partial?: boolean; release_eligible?: boolean }>(priorRun.date, "stats.json", true);
          if (stats?.partial === false && stats.release_eligible === true) {
            previous = priorRun.date; priorRows = await this.candidates(previous); break;
          }
        }
      }
    }
    return { baseline_available: priorRows !== undefined, previous_run: previous, current_run: current,
      items: priorRows === undefined ? [] : diffCandidates(await this.candidates(current), priorRows) };
  }

  private async chart(run: string, ticker: string, query: URLSearchParams): Promise<OhlcvBar[]> {
    const interval = query.get("interval") || "d";
    if (interval !== "d" && interval !== "w" && interval !== "m") throw new SnapshotError(400, "Unsupported chart interval");
    const days = numberParam(query, "days", 300);
    const manifest = await this.manifest();
    const extended = interval === "w" && (days <= 0 || days > Number(manifest.chartBarLimit || 1265))
      ? await this.runJson<OhlcvBar[]>(run, `weekly-extended/${tickerFile(normalTicker(ticker))}.json`, true) : undefined;
    const raw: Array<OhlcvBar & { date?: string }> | undefined = extended ?? await this.runJson<Array<OhlcvBar & { date?: string }>>(run, `ohlcv/${tickerFile(normalTicker(ticker))}.json`);
    if (!Array.isArray(raw)) throw new SnapshotError(503, "Chart snapshot is invalid");
    const terminalDate = (await this.runs()).find((item) => item.date === normalRunId(run))?.market_data_date || normalRunId(run).slice(0, 10);
    const deduplicated = new Map<string, OhlcvBar>();
    for (const input of raw) {
      const time = String(input.time || input.date || "").slice(0, 10);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(time) || time > terminalDate || time === "1970-01-01") continue;
      const stamp = new Date(`${time}T00:00:00Z`);
      if (!Number.isFinite(stamp.getTime()) || stamp.toISOString().slice(0, 10) !== time) continue;
      if (![input.open, input.high, input.low, input.close].every((value) => Number.isFinite(value) && value > 0)) continue;
      deduplicated.set(time, { time, open: input.open, high: Math.max(input.high, input.open, input.close), low: Math.min(input.low, input.open, input.close), close: input.close, volume: Number.isFinite(input.volume) ? input.volume : 0 });
    }
    return aggregateBars([...deduplicated.values()].sort((a, b) => a.time.localeCompare(b.time)), interval, days);
  }

  async read(parts: string[], query = new URLSearchParams()): Promise<unknown> {
    if (parts.length > 6 || parts.some((part) => !part || part.includes("/") || part.includes("\\") || part === "." || part === "..")) {
      throw new SnapshotError(400, "Invalid API path");
    }
    if (parts.length === 1 && parts[0] === "health") {
      const manifest = await this.manifest();
      const latest = (await this.runs())[0];
      const stats = latest ? await this.runJson<Record<string, unknown>>(latest.date, "stats.json", true) : undefined;
      const swing = latest ? await this.runJson<SwingSnapshot>(latest.date, "swing.json", true) : undefined;
      const partial = manifest.sourcePartial ?? stats?.partial;
      const releaseEligible = manifest.sourceReleaseEligible ?? stats?.release_eligible;
      return {
        ok: true, status: "snapshot", runs: manifest.runs.length, latest: latest?.date || null,
        readOnly: true, pricesAreLive: false, generatedAt: manifest.generatedAt, exportedAt: manifest.generatedAt,
        nextPublicationDueAt: manifest.nextPublicationDueAt ?? null,
        sourceCommit: manifest.sourceCommit,
        buildCommit: process.env.VERCEL_GIT_COMMIT_SHA ?? null, snapshotId: manifest.snapshotId ?? null,
        sourceSession: stats?.market_data_date || latest?.market_data_date || manifest.marketDataDate || latest?.date?.slice(0, 10) || null,
        sourcePartial: typeof partial === "boolean" ? partial : null,
        releaseEligible: typeof releaseEligible === "boolean" ? releaseEligible : null,
        sourceScanStatus: typeof stats?.data_status === "string" ? stats.data_status : "unknown",
        chartCoverage: manifest.chartCoverage ?? null, chartHistoryYears: manifest.chartHistoryYears ?? null,
        chartBarLimit: manifest.chartBarLimit ?? null, etfAsOf: manifest.etfAsOf ?? null,
        fundamentals: manifest.fundamentals ?? { available: false },
        releasePolicy: manifest.releasePolicy ?? null,
        workflowStatus: manifest.workflowStatus ?? null,
        swingCoverage: swing?.coverage ?? manifest.swingCoverage ?? null,
        swingAvailable: !!swing && swing.available !== false && swing.coverage?.fresh > 0 && swing.rows?.length > 0,
      };
    }
    if (parts.length === 1 && parts[0] === "runs") return this.runs();
    if (parts.length === 2 && parts[0] === "runs" && parts[1] === "latest") return this.latest();
    if (parts.length === 1 && parts[0] === "etfs") {
      const value = await this.commonJson<{ as_of: string | null; count?: number; total?: number; rows: Array<Record<string, unknown>> }>("etfs.json");
      if (!value) return { as_of: null, count: 0, total: 0, rows: [], available: false };
      const wanted = new Set((query.get("kind") ?? "plain").split(",").map((item) => item.trim()).filter(Boolean));
      let rows = (value.rows || []).filter((row) => !wanted.size || wanted.has("all") || wanted.has(String(row.etf_kind)));
      const limit = numberParam(query, "limit", 0);
      if (limit > 0) rows = rows.slice(0, limit);
      return { ...value, count: rows.length, total: value.total ?? value.count ?? value.rows.length, rows };
    }
    if (parts.join("/") === "groups/history") {
      const empty: GroupHistory = { dates: [], series: [] };
      const data = await this.commonJson<Record<string, unknown>>("group-history.json");
      const level = (query.get("level") || "sector").toLowerCase().startsWith("ind") ? "industry" : "sector";
      const range = query.get("range") || "scan";
      if (!["scan", "1m", "3m", "6m", "ytd", "1y"].includes(range)) throw new SnapshotError(400, "Unsupported group history range");
      const branch = data?.[level];
      const selected = isObject(branch) && "dates" in branch ? branch : isObject(branch) ? branch.scan ?? branch[range] : undefined;
      if (!isObject(selected) || !Array.isArray(selected.dates) || !Array.isArray(selected.series)) return { ...empty, available: false };
      const history = selected as unknown as GroupHistory;
      const top = numberParam(query, "top", 0);
      const latestDate = String((await this.latest()).base_date);
      const asOf = query.get("as_of") || latestDate;
      const stamp = new Date(`${asOf}T00:00:00Z`);
      if (!Number.isFinite(stamp.getTime()) || stamp.toISOString().slice(0, 10) !== asOf || asOf > latestDate) throw new SnapshotError(400, "Invalid history date");
      const floor = range === "ytd" ? `${asOf.slice(0, 4)}-01-01` : range === "scan" ? "0000-00-00"
        : new Date(stamp.getTime() - ({ "1m": 31, "3m": 92, "6m": 183, "1y": 366 }[range as "1m"] * 86400000)).toISOString().slice(0, 10);
      const dates = history.dates.filter((date) => date >= floor && date <= asOf);
      const allowed = new Set(dates);
      const series = history.series.map((item) => ({ ...item, points: item.points.filter((point) => allowed.has(point.date)) }))
        .sort((a, b) => (a.points.findLast((point) => point.rank !== null)?.rank ?? Infinity) - (b.points.findLast((point) => point.rank !== null)?.rank ?? Infinity));
      return { dates, series: top > 0 ? series.slice(0, top) : series, available: dates.length > 0, as_of: asOf };
    }
    if (parts.join("/") === "macro/yield-curve") {
      const curve = await this.commonJson<{ curve: Array<{ as_of: string }>; spread_2s10s: Array<{ time: string; value: number }>; as_of: string | null; status: string }>("yield-curve.json");
      if (!curve) throw new SnapshotError(404, "The yield curve is not included in this snapshot");
      const asOf = query.get("as_of") || (await this.latest()).base_date;
      const stamp = new Date(`${asOf}T00:00:00Z`);
      if (!Number.isFinite(stamp.getTime()) || stamp.toISOString().slice(0, 10) !== asOf || asOf > (await this.latest()).base_date) throw new SnapshotError(400, "Invalid yield curve date");
      const points = curve.spread_2s10s.filter((row) => row.time <= asOf);
      const tenors = curve.curve.filter((row) => row.as_of <= asOf);
      return { ...curve, curve: tenors, spread_2s10s: points,
        as_of: curve.as_of && curve.as_of <= asOf ? curve.as_of : null,
        status: tenors.length ? curve.status : points.length ? "partial" : "unavailable",
        inverted: points.length ? points.at(-1)!.value < 0 : null };
    }
    if (parts.join("/") === "watchlists") return { version: 1, lists: [], active_id: null, available: false, readOnly: true };
    if (parts.join("/") === "drawings" || parts.join("/") === "alerts/events") return [];
    if (parts.join("/") === "alerts") return { version: 1, screen: [], price: [], drawing: [], watchlist: [], trendline: [], available: false, readOnly: true };
    if (parts[0] !== "runs" || parts.length < 3) throw new SnapshotError(404, "Read endpoint is not available in snapshot mode");
    const run = await this.runId(parts[1]);
    const endpoint = parts[2];
    if (parts.length === 3) {
      if (endpoint === "stage-comparison") {
        const ticker = query.has("ticker") ? normalTicker(query.get("ticker") ?? "") : null;
        const rows = await this.runJson<StageComparisonRow[]>(run, "stage-comparison.json", true);
        return { available: Boolean(rows), rows: ticker ? (rows ?? []).filter(row => row.ticker === ticker) : rows ?? [] };
      }
      if (endpoint === "stage-breadth") {
        const method = query.get("method") ?? "stockscout";
        if (!["stockscout", "ma1040", "blend"].includes(method)) throw new SnapshotError(400, "Unsupported stage method");
        const suffix = method === "stockscout" ? "" : "-" + method;
        const [summary, history, changes] = await Promise.all([
          this.runJson<StageBreadth>(run, `stage-breadth${suffix}.json`, true),
          this.commonJson<StagePoint[]>(`stage-breadth${suffix}-history.json`),
          this.runJson<StageWeekChanges>(run, "stage-week-changes.json", true),
        ]);
        if (!summary) return { available: false };
        const earlier = (history ?? []).filter(point => point.date < summary.market.date
          && point.replicaVersion === summary.market.replicaVersion);
        const weekly = changes?.date === summary.market.date ? { previous: changes.previous, changes: changes.methods[method] ?? null } : undefined;
        return { available: true, ...summary, ...(weekly && { weekly }), history: [...earlier, summary.market].slice(-252) };
      }
      if (endpoint === "candidates") return this.candidates(run);
      if (endpoint === "swing") return (await this.runJson(run, "swing.json", true)) ?? {
        schemaVersion: "stockscout-swing/v1", sessionDate: run.slice(0, 10), generatedAt: null,
        available: false, status: "unavailable", universe: { count: 0 },
        coverage: { requested: 0, fresh: 0, stale: 0, missing: 0, insufficientHistory: 0 },
        benchmarks: {}, rows: [],
      };
      if (endpoint === "focus") {
        const limit = Math.max(1, Math.min(numberParam(query, "limit", 60), 200));
        const published = await this.runJson<CandidateRow[]>(run, "focus.json", true);
        return published ? published.slice(0, limit) : focusCandidates(await this.candidates(run), limit);
      }
      if (endpoint === "excluded" || endpoint === "stages") return (await this.runJson<unknown[]>(run, `${endpoint}.json`, true)) ?? [];
      if (endpoint === "groups") return (await this.runJson(run, "groups.json", true)) ?? { sectors: [], industries: [], available: false };
      if (endpoint === "returns") return (await this.runJson(run, "returns.json", true)) ?? { as_of: run.slice(0, 10), windows: {}, available: false };
      if (endpoint === "stats") return (await this.runJson(run, "stats.json", true)) ?? { available: false };
      if (endpoint === "data-quality") return (await this.runJson(run, "data-quality.json", true)) ?? { available: false, sources: {}, per_ticker: {} };
      if (endpoint === "ipos") return (await this.runJson(run, "ipos.json", true)) ?? { years: [], total: 0, available: false };
      if (endpoint === "diff" || endpoint === "diff-context") {
        const context = await this.diffContext(run, query.get("vs"));
        return endpoint === "diff-context" ? context : context.items;
      }
    }
    if (parts.length === 4 && endpoint === "candidate") {
      const ticker = normalTicker(parts[3]);
      const detail = await this.runJson<CandidateDetail>(run, `details/${tickerFile(ticker)}.json`);
      if (!detail || detail.row?.ticker !== ticker) throw new SnapshotError(404, "Candidate detail is not included in this snapshot");
      const history = await this.commonJson<ScanHistory>("scan-history.json");
      const coverage = await this.runJson<{ charts?: Record<string, { firstDate: string; lastDate: string }> }>(run, "chart-coverage.json", true);
      const manifest = await this.manifest();
      const extended = await this.runJson<OhlcvBar[]>(run, `weekly-extended/${tickerFile(ticker)}.json`, true);
      const quality = await this.runJson<Record<string, unknown>>(run, "data-quality.json", true);
      const etfs = await this.commonJson<{ rows: Array<{ ticker: string; data_status?: string; last_bar?: string }> }>("etfs.json");
      const etf = etfs?.rows?.find((row) => row.ticker === ticker);
      const lastBar = etf?.last_bar ?? coverage?.charts?.[ticker]?.lastDate;
      const priceStatus = !lastBar ? "unavailable" : lastBar > run.slice(0, 10) ? "future" : lastBar < run.slice(0, 10) ? "stale" : "fresh";
      const tickerQuality = isObject(quality?.per_ticker) && isObject(quality.per_ticker[ticker]) ? quality.per_ticker[ticker] : {};
      return { ...detail, row: etf ? { ...detail.row, data_status: priceStatus === "fresh" ? "OK" : priceStatus.toUpperCase() } : detail.row,
        tracking: run === manifest.latestRun ? history?.tracking?.[ticker] ?? null : null,
        data_quality: { ...tickerQuality, prices: { status: priceStatus, observed_at: lastBar ?? null } },
        chart_history: { daily_max_bars: manifest.chartBarLimit || 1265, weekly_max_bars: extended ? 530 : 270,
          has_extended_weekly: Array.isArray(extended), as_of: run.slice(0, 10),
          first_date: extended?.[0]?.time ?? coverage?.charts?.[ticker]?.firstDate ?? null,
          last_date: extended?.at(-1)?.time ?? coverage?.charts?.[ticker]?.lastDate ?? null } };
    }
    if (parts.length === 4 && endpoint === "ohlcv") return this.chart(run, parts[3], query);
    if (parts.length === 4 && endpoint === "ipos") {
      if (!/^\d{4}$/.test(parts[3])) throw new SnapshotError(400, "Invalid IPO year");
      return (await this.runJson(run, `ipos/${parts[3]}.json`, true)) ?? [];
    }
    throw new SnapshotError(404, "Read endpoint is not available in snapshot mode");
  }
}

export const snapshotRepository = new SnapshotRepository();
