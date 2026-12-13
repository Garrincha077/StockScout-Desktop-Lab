import type {
  CandidateDetail,
  CandidateRow,
  DiffEntry,
  DiffContext,
  EtfCohort,
  GroupHistory,
  GroupHistoryRange,
  GroupLeaderboard,
  IpoRow,
  IpoSummary,
  MacroReturns,
  OhlcvBar,
  RunSummary,
  StageRow, StageMethod, StageComparisonRow,
  StageBreadthResponse,
} from "./types";
import { encodeRunId } from "./runs";
import type { SwingSnapshot } from "./swing";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "";

export const IS_SNAPSHOT_PREVIEW = true;

async function getJSON<T>(path: string): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  } catch (e) {
    throw new Error(`API unreachable at ${API_BASE}: ${(e as Error).message}`);
  }
  if (!r.ok) {
    const text = await r.text().catch(() => "");
    throw new Error(`${r.status} ${r.statusText}: ${text || path}`);
  }
  return (await r.json()) as T;
}

async function sendJSON<T>(
  path: string,
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  body?: unknown
): Promise<T> {
  if (IS_SNAPSHOT_PREVIEW) {
    throw new Error("This snapshot preview is read-only. Desktop operations remain in the original app.");
  }
  let r: Response;
  try {
    r = await fetch(`${API_BASE}${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    throw new Error(`API unreachable at ${API_BASE}: ${(e as Error).message}`);
  }
  if (!r.ok) {
    const text = await r.text().catch(() => "");
    throw new Error(`${r.status} ${r.statusText}: ${text || path}`);
  }
  return (await r.json()) as T;
}

const runPath = (date: string) => encodeRunId(date);

export type ScanState = {
  running: boolean;
  status: "idle" | "running" | "cancelling" | "cancelled" | "completed" | "failed";
  mode: string | null;
  pid: number | null;
  started_at: string | null;
  completed_at: string | null;
  duration_s: number | null;
  command: string | null;
  exit_code: number | null;
  last_error: string | null;
  latest_run: string | null;
  log_tail: string[];
};

export type WorkflowModuleStatus = { status: string; fresh?: number; observed?: number; total?: number; checkedAt?: string; errorCode?: string };
export type Health = { nextPublicationDueAt?: string | null; releasePolicy?: { minimumScanCoveragePct: number; minimumCandidateFreshPct: number } | null; workflowStatus?: { sessionDate: string; stage: string; updatedAt: string; modules: Record<string, WorkflowModuleStatus> } | null; fundamentals?: { available: boolean; generatedAt?: string; coverage?: { universe: number; observed: number; growthComplete: number; valueComplete: number } }; snapshotId?: string; ok: boolean; status?: string; runs: number; latest: string | null; readOnly?: boolean; exportedAt?: string; sourceSession?: string; sourceCommit?: string; sourcePartial?: boolean | null; releaseEligible?: boolean | null; sourceScanStatus?: string; swingCoverage?: SwingSnapshot["coverage"] | null; swingAvailable?: boolean };

export type SystemStatus = {
  ok: boolean;
  project_root: string;
  config_exists: boolean;
  env_exists: boolean;
  src_exists: boolean;
  stock_scout_importable: boolean;
  stock_scout_import_error: string;
  venv_python_exists: boolean;
  web_build_exists: boolean;
  ports: Record<string, { port: number; listening: boolean }>;
};

export type ProviderHealthMap = Record<
  string,
  { healthy: boolean; detail: string }
>;

export type AIReviewMode = "fast" | "deep";

export type ArchiveJob = {
  running: boolean;
  status: "idle" | "running" | "completed" | "failed" | string;
  step: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_s: number | null;
  exit_code: number | null;
  last_error: string | null;
  result: {
    swapped?: boolean;
    rows?: number;
    tickers?: number;
    min_date?: string;
    max_date?: string;
    eligible?: number;
    verify_ok?: boolean;
    backup?: string | null;
  } | null;
  log_tail: string[];
};

export type BundleImportResult = {
  files: string[];
  rows_read: number;
  rows_written: number;
  tickers: number;
  excluded_leveraged_rows: number;
  skipped_files: { path: string; reason: string }[];
  min_date: string | null;
  max_date: string | null;
  dry_run: boolean;
};

export type ArchiveStatus = {
  archive_dir: string;
  exists: boolean;
  files: number;
  archive_max_date: string | null;
  store_max_date: string | null;
  /** True when re-importing would actually gain history. */
  newer_than_store: boolean;
  last_import: {
    archive_dir: string;
    imported_at: string | null;
    archive_max_date: string | null;
    files: number;
    rows: number;
  } | null;
  free_disk_gb: number | null;
  job: ArchiveJob;
};

export type AutomationConfig = {
  enabled: boolean;
  schedule_time: string;
  weekdays_only: boolean;
  run_ai: boolean;
  ai_provider: string;
  ai_top_n: number;
  telegram_top_focus: number;
  telegram_top_launch: number;
  telegram_top_accumulation: number;
  power_action: "Hibernate" | "Sleep" | "Shutdown" | "None";
};

export type AutomationStatus = {
  config: Partial<AutomationConfig>;
  telegram: { bot_token_set: boolean; chat_id_set: boolean };
  telegram_marker: {
    path: string;
    count: number;
    last_sent?: {
      date?: string;
      digest?: string;
      sent_at?: string;
    } | null;
    error?: string;
  };
  task: {
    available: boolean;
    installed: boolean;
    task_name?: string;
    next_run_time?: string | null;
    last_run_time?: string | null;
    last_result?: string | null;
    status?: string | null;
    detail: string;
  };
  latest_log: string | null;
  latest_log_tail: string[];
};

export type AutomationActionResult = {
  ok: boolean;
  stdout?: string;
  stderr?: string;
  exit_code?: number;
  task?: AutomationStatus["task"];
  config?: AutomationConfig;
};

export const api = {
  health: () => getJSON<Health>("/api/health"),
  systemStatus: () => getJSON<SystemStatus>("/api/system/status"),
  runs: () => getJSON<RunSummary[]>("/api/runs"),
  latest: () => getJSON<{ date: string; run_id?: string; base_date?: string; display_label?: string }>("/api/runs/latest"),
  candidates: (date: string) =>
    getJSON<CandidateRow[]>(`/api/runs/${runPath(date)}/candidates`),
  swing: (date: string) =>
    getJSON<SwingSnapshot>(`/api/runs/${runPath(date)}/swing`),
  excluded: (date: string) =>
    getJSON<CandidateRow[]>(`/api/runs/${runPath(date)}/excluded`),
  focus: (date: string, limit = 60) =>
    getJSON<CandidateRow[]>(`/api/runs/${runPath(date)}/focus?limit=${limit}`),
  detail: (date: string, ticker: string) =>
    getJSON<CandidateDetail>(`/api/runs/${runPath(date)}/candidate/${ticker}`),
  // interval: "d" daily, "w" weekly, "m" monthly — aggregated server-side so a
  // 20Y or Max range does not ship thousands of daily bars.
  ohlcv: (date: string, ticker: string, days = 300, interval: "d" | "w" | "m" = "d") =>
    getJSON<OhlcvBar[]>(
      `/api/runs/${runPath(date)}/ohlcv/${ticker}?days=${days}&interval=${interval}`
    ),
  diff: (date: string, vs?: string) =>
    getJSON<DiffEntry[]>(
      `/api/runs/${runPath(date)}/diff${vs ? `?vs=${encodeURIComponent(vs)}` : ""}`
    ),
  diffContext: (date: string, vs?: string) =>
    getJSON<DiffContext>(`/api/runs/${runPath(date)}/diff-context${vs ? `?vs=${encodeURIComponent(vs)}` : ""}`),
  runStats: (date: string) =>
    getJSON<Record<string, unknown>>(`/api/runs/${runPath(date)}/stats`),
  dataQuality: (date: string) => getJSON<Record<string, unknown>>(`/api/runs/${runPath(date)}/data-quality`),
  stageBreadth: (date: string, method: StageMethod = "stockscout") => getJSON<StageBreadthResponse>(`/api/runs/${runPath(date)}/stage-breadth${method === "stockscout" ? "" : "?method=" + method}`),
  stageComparison: (date: string, ticker?: string) => getJSON<{ available: boolean; rows: StageComparisonRow[] }>(`/api/runs/${runPath(date)}/stage-comparison${ticker ? "?ticker=" + encodeURIComponent(ticker) : ""}`),
  stages: (date: string) => getJSON<StageRow[]>(`/api/runs/${runPath(date)}/stages`),
  groups: (date: string) => getJSON<GroupLeaderboard>(`/api/runs/${runPath(date)}/groups`),
  groupHistory: (level: "sector" | "industry", range: GroupHistoryRange, top?: number, asOf?: string) =>
    getJSON<GroupHistory>(
      `/api/groups/history?level=${level}&range=${range}${top ? `&top=${top}` : ""}${asOf ? `&as_of=${encodeURIComponent(asOf.slice(0, 10))}` : ""}`
    ),
  ipos: (date: string) => getJSON<IpoSummary>(`/api/runs/${runPath(date)}/ipos`),
  iposForYear: (date: string, year: string) =>
    getJSON<IpoRow[]>(`/api/runs/${runPath(date)}/ipos/${year}`),
  // ETFs are ranked within their own cohort; rs_rating here is NOT comparable
  // to the screener's, which ranks stocks against stocks.
  etfs: (kind = "plain") => getJSON<EtfCohort>(`/api/etfs?kind=${kind}`),
  macroReturns: (date: string) =>
    getJSON<MacroReturns>(`/api/runs/${runPath(date)}/returns`),
  yieldCurve: (date: string) => getJSON<{
    curve: Array<{ tenor: string; yield_pct: number; as_of: string }>;
    spread_2s10s: Array<{ time: string; value: number }>;
    as_of: string | null; status: string; inverted: boolean | null;
    source?: string; source_url?: string;
  }>(`/api/macro/yield-curve?as_of=${encodeURIComponent(date.slice(0, 10))}`),
  deleteRun: (date: string) =>
    sendJSON<{ ok: boolean; deleted: string; latest_run: string | null }>(
      `/api/runs/${runPath(date)}`,
      "DELETE"
    ),
  // Settings + scan control
  getConfig: () => getJSON<Record<string, unknown>>("/api/settings/config"),
  putConfig: (patch: Record<string, unknown>) =>
    sendJSON<{ ok: boolean; config: Record<string, unknown> }>(
      "/api/settings/config",
      "PUT",
      { patch }
    ),
  envStatus: () => getJSON<Record<string, boolean>>("/api/settings/env-status"),
  putEnv: (keys: Record<string, string>) =>
    sendJSON<{ ok: boolean; updated: string[] }>(
      "/api/settings/env-keys",
      "PUT",
      { keys }
    ),
  providersHealth: () =>
    getJSON<ProviderHealthMap>("/api/providers/health"),
  aiHealth: () => getJSON<ProviderHealthMap>("/api/ai/health"),
  scanStart: (mode: "smoke" | "run", no_ai: boolean, provider?: string) =>
    sendJSON<{ ok: boolean; command: string }>("/api/scan/start", "POST", {
      mode,
      no_ai,
      provider,
    }),
  aiReviewStart: (
    date: string,
    provider: string,
    top_n: number,
    ai_mode: AIReviewMode,
    model?: string
  ) =>
    sendJSON<{ ok: boolean; command: string }>("/api/ai/review/start", "POST", {
      date,
      provider,
      top_n,
      ai_mode,
      model,
    }),
  scanStatus: () => getJSON<ScanState>("/api/scan/status"),
  archiveStatus: () => getJSON<ArchiveStatus>("/api/marketdata/archive"),
  archiveImportStart: () =>
    sendJSON<{ ok: boolean; command: string }>("/api/marketdata/archive/import", "POST"),
  bundleImport: (path?: string) =>
    sendJSON<BundleImportResult>("/api/marketdata/bundle/import", "POST", {
      path: path?.trim() || null,
    }),
  scanCancel: () => sendJSON<{ ok: boolean; detail?: string }>("/api/scan/cancel", "POST"),
  scanRetry: () => sendJSON<{ ok: boolean; command: string }>("/api/scan/retry", "POST"),
  automationStatus: () => getJSON<AutomationStatus>("/api/automation/status"),
  automationSaveConfig: (config: AutomationConfig) =>
    sendJSON<AutomationActionResult>("/api/automation/config", "PUT", config),
  automationInstall: () =>
    sendJSON<AutomationActionResult>("/api/automation/install", "POST"),
  automationRemove: () =>
    sendJSON<AutomationActionResult>("/api/automation/remove", "POST"),
  automationDryRun: () =>
    sendJSON<AutomationActionResult>("/api/automation/dry-run", "POST", {
      force_telegram: false,
    }),
  automationPreviewDigest: () =>
    sendJSON<AutomationActionResult>("/api/automation/test-digest", "POST"),
  automationSendTestDigest: () =>
    sendJSON<AutomationActionResult>("/api/automation/send-test-digest", "POST"),
};
