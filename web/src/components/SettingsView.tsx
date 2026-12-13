"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type AIReviewMode, type AutomationConfig, type AutomationStatus, type ProviderHealthMap, type ScanState } from "@/lib/api";
import { useToast } from "@/components/Toast";
import { SCORE_COMPONENTS, SCORE_PRESETS, type ScoreWeightKey } from "@/lib/helpText";
import { runHref, weightTotal, weightsMatch } from "@/lib/runs";

type Tab = "scan" | "automation" | "providers" | "ai" | "keys" | "setups" | "scoring";

type ConfigShape = {
  providers?: {
    primary_data_provider?: string;
    secondary_validation_provider?: string;
    fallback_provider?: string;
    tertiary_fallback_provider?: string;
    sector_provider?: string;
    broker_provider?: string;
  };
  ai_ranker?: {
    enabled?: boolean;
    provider?: string;
    model?: string;
    temperature?: number;
    max_candidates?: number;
    compact_input?: boolean;
    groq_timeout_seconds?: number;
    mistral_timeout_seconds?: number;
    fallback_chain?: { provider: string; model: string }[];
  };
  setups?: Record<string, { enabled?: boolean } & Record<string, unknown>>;
  scoring?: {
    weights?: Partial<Record<ScoreWeightKey, number>>;
    top_n_for_report?: number;
    top_n_for_ai?: number;
  };
  yfinance?: { requests_per_second?: number; max_workers?: number };
  prefilter?: {
    min_price?: number;
    min_avg_dollar_volume_50d?: number;
    max_distance_to_52w_high_pct?: number;
  };
  automation?: Partial<AutomationConfig>;
};

const PROVIDER_OPTIONS = ["yfinance", "alpaca", "tiingo", "fmp", "ibkr"];
const AI_PROVIDER_OPTIONS = ["claude", "mistral", "groq", "ollama", "none"];

const AUTOMATION_DEFAULTS: AutomationConfig = {
  enabled: false,
  schedule_time: "07:30",
  weekdays_only: true,
  run_ai: true,
  ai_provider: "groq",
  ai_top_n: 15,
  telegram_top_focus: 8,
  telegram_top_launch: 4,
  telegram_top_accumulation: 4,
  power_action: "Hibernate",
};

const AI_DEFAULT_MODELS: Record<string, string> = {
  claude: "claude-haiku-4-5-20251001",
  mistral: "mistral-small-latest",
  groq: "meta-llama/llama-4-scout-17b-16e-instruct",
  ollama: "llama3:latest",
  none: "",
};

export default function SettingsView() {
  const [tab, setTab] = useState<Tab>("scan");

  return (
    <div className="min-h-screen flex flex-col">
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[color-mix(in_oklab,var(--surface-0)_88%,transparent)] backdrop-blur-md">
        <div className="flex items-center px-4 sm:px-6 h-[var(--topbar-h)] gap-4">
          <Link prefetch={false} href="/" className="flex items-center gap-2">
            <span className="grid h-7 w-7 place-items-center rounded-[var(--radius-md)] bg-[var(--accent)] text-white font-bold text-sm">S</span>
            <span className="text-sm font-semibold tracking-tight">Scout</span>
            <span className="text-xs text-[var(--fg-faint)]">settings</span>
          </Link>
          <nav className="flex items-center gap-0.5 ml-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] p-0.5 overflow-x-auto scrollbar-thin">
            {(["scan", "automation", "providers", "ai", "keys", "setups", "scoring"] as Tab[]).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`px-3 py-1 text-xs rounded-[var(--radius-sm)] font-medium whitespace-nowrap transition-colors ${
                  t === tab
                    ? "bg-[var(--surface-3)] text-[var(--fg)] shadow-[var(--shadow-sm)]"
                    : "text-[var(--fg-muted)] hover:text-[var(--fg)]"
                }`}
              >
                {t === "scan"
                  ? "Run scan"
                  : t === "automation"
                  ? "Automation"
                  : t === "providers"
                  ? "Data providers"
                  : t === "ai"
                  ? "AI ranker"
                  : t === "keys"
                  ? "API keys"
                  : t === "setups"
                  ? "Setups"
                  : "Scoring"}
              </button>
            ))}
          </nav>
          <Link prefetch={false}
            href="/"
            className="ml-auto text-xs text-[var(--fg-muted)] hover:text-[var(--fg)] whitespace-nowrap"
          >
            ← Back
          </Link>
        </div>
      </header>
      <main className="flex-1 px-6 py-6 max-w-5xl mx-auto w-full">
        {tab === "scan" && <ScanTab />}
        {tab === "automation" && <AutomationTab />}
        {tab === "providers" && <ProvidersTab />}
        {tab === "ai" && <AITab />}
        {tab === "keys" && <KeysTab />}
        {tab === "setups" && <SetupsTab />}
        {tab === "scoring" && <ScoringTab />}
      </main>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Scan tab — start / monitor scans
// ---------------------------------------------------------------------------

function ScanTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const health = useQuery({
    queryKey: ["api-health"],
    queryFn: api.health,
    refetchInterval: 10000,
    retry: false,
  });
  const latest = useQuery({
    queryKey: ["latest-run"],
    queryFn: api.latest,
    refetchOnWindowFocus: false,
  });
  const status = useQuery({
    queryKey: ["scan-status"],
    queryFn: api.scanStatus,
    refetchInterval: (q) => (q.state.data?.running ? 1500 : 5000),
  });
  const startScan = useMutation({
    mutationFn: ({
      mode,
      no_ai,
      provider,
    }: {
      mode: "smoke" | "run";
      no_ai: boolean;
      provider?: string;
    }) => api.scanStart(mode, no_ai, provider),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scan-status"] });
      toast.show("Scan started", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const startAi = useMutation({
    mutationFn: ({
      date,
      provider,
      top_n,
      ai_mode,
    }: {
      date: string;
      provider: string;
      top_n: number;
      ai_mode: AIReviewMode;
    }) => api.aiReviewStart(date, provider, top_n, ai_mode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scan-status"] });
      qc.invalidateQueries({ queryKey: ["latest-run"] });
      toast.show("AI review started", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const cancelScan = useMutation({
    mutationFn: api.scanCancel,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["scan-status"] });
      toast.show(res.ok ? "Cancel requested" : res.detail ?? "No scan is running", res.ok ? "info" : "error");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const retryScan = useMutation({
    mutationFn: api.scanRetry,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scan-status"] });
      toast.show("Retry started", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });

  const [mode, setMode] = useState<"smoke" | "run">("smoke");
  const [noAi, setNoAi] = useState(true);
  const [provider, setProvider] = useState("");
  const [reviewDate, setReviewDate] = useState("latest");
  const [reviewProvider, setReviewProvider] = useState("groq");
  const [reviewMode, setReviewMode] = useState<AIReviewMode>("fast");
  const [reviewTopN, setReviewTopN] = useState(15);

  const s: ScanState | undefined = status.data;
  const running = s?.running ?? false;
  const latestDate = latest.data?.date;
  const canRetry = !!s && !running && ["failed", "cancelled", "completed"].includes(s.status);
  const statusLabel = running
    ? s?.status === "cancelling"
      ? "CANCELLING"
      : "RUNNING"
    : s?.status === "completed"
    ? "OK"
    : s?.status === "failed"
    ? `EXIT ${s.exit_code ?? "?"}`
    : s?.status === "cancelled"
    ? "CANCELLED"
    : "idle";

  useEffect(() => {
    if (s?.exit_code === 0) {
      qc.invalidateQueries({ queryKey: ["latest-run"] });
      qc.invalidateQueries({ queryKey: ["runs"] });
    }
  }, [qc, s?.exit_code]);

  return (
    <div className="space-y-6">
      <section className={`border rounded-lg p-4 ${health.error ? "border-rose-500/40 bg-rose-500/10" : "border-emerald-500/30 bg-emerald-500/10"}`}>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className={`inline-block h-2 w-2 rounded-full ${health.error ? "bg-rose-400" : "bg-emerald-400"}`} />
          <span className="font-medium">{health.error ? "API offline" : "API connected"}</span>
          <span className="text-xs text-[var(--fg-muted)]">
            {health.error ? String(health.error) : `Latest run ${health.data?.latest ?? "none"} · ${health.data?.runs ?? 0} reports`}
          </span>
          <button
            type="button"
            onClick={() => health.refetch()}
            className="ml-auto text-xs border border-[var(--border)] rounded px-2 py-0.5 text-[var(--fg-muted)] hover:text-[var(--fg)]"
          >
            refresh
          </button>
        </div>
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">Pokreni novi scan</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
          <Field label="Mode">
            <select
              className="select"
              value={mode}
              onChange={(e) => setMode(e.target.value as "smoke" | "run")}
              disabled={running}
            >
              <option value="smoke">Smoke (100 tickera, ~2 min)</option>
              <option value="run">Full (~5000 tickera, 20-40 min)</option>
            </select>
          </Field>
          <Field label="AI ranker">
            <select
              className="select"
              value={noAi ? "off" : provider || "default"}
              onChange={(e) => {
                if (e.target.value === "off") {
                  setNoAi(true);
                  setProvider("");
                } else {
                  setNoAi(false);
                  setProvider(e.target.value === "default" ? "" : e.target.value);
                }
              }}
              disabled={running}
            >
              <option value="off">Off (--no-ai, najbrže)</option>
              <option value="default">Default (iz config.yaml)</option>
              <option value="claude">Claude (paid)</option>
              <option value="mistral">Mistral (free)</option>
              <option value="groq">Groq (free, najbrži)</option>
              <option value="ollama">Ollama (local)</option>
            </select>
          </Field>
          <div className="flex items-end">
            <button
              className="btn-primary w-full"
              disabled={running || startScan.isPending}
              onClick={() =>
                startScan.mutate({
                  mode,
                  no_ai: noAi,
                  provider: provider || undefined,
                })
              }
            >
              {running ? "Scan u tijeku..." : "Pokreni scan"}
            </button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="text-xs border border-[var(--border)] rounded px-2 py-1 text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
            disabled={!running || cancelScan.isPending}
            onClick={() => cancelScan.mutate()}
          >
            Cancel scan
          </button>
          <button
            type="button"
            className="text-xs border border-[var(--border)] rounded px-2 py-1 text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
            disabled={!canRetry || retryScan.isPending}
            onClick={() => retryScan.mutate()}
          >
            Retry last
          </button>
          {s?.latest_run && (
            <Link prefetch={false} href={runHref(String(s.latest_run))} className="text-xs text-[var(--accent-strong)] hover:underline">
              Open latest run {s.latest_run}
            </Link>
          )}
        </div>
        {startScan.error && (
          <p className="text-xs text-rose-400 mt-2">
            {(startScan.error as Error).message}
          </p>
        )}
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">AI review</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
          <Field label="Report">
            <input
              className="input"
              value={reviewDate}
              onChange={(e) => setReviewDate(e.target.value || "latest")}
              disabled={running}
              placeholder={latestDate ? `latest = ${latestDate}` : "latest"}
            />
          </Field>
          <Field label="Mode">
            <select
              className="select"
              value={reviewMode}
              onChange={(e) => {
                const next = e.target.value as AIReviewMode;
                setReviewMode(next);
                setReviewTopN(next === "deep" ? 5 : 15);
              }}
              disabled={running}
            >
              <option value="fast">Fast</option>
              <option value="deep">Deep</option>
            </select>
          </Field>
          <Field label="Provider">
            <select
              className="select"
              value={reviewProvider}
              onChange={(e) => setReviewProvider(e.target.value)}
              disabled={running}
            >
              <option value="groq">Groq</option>
              <option value="mistral">Mistral</option>
              <option value="default">Default</option>
              <option value="claude">Claude</option>
              <option value="ollama">Ollama</option>
            </select>
          </Field>
          <Field label="Top N">
            <input
              type="number"
              min={1}
              max={100}
              className="input"
              value={reviewTopN}
              onChange={(e) => setReviewTopN(parseInt(e.target.value || "15", 10))}
              disabled={running}
            />
          </Field>
          <div className="flex items-end">
            <button
              className="btn-primary w-full"
              disabled={running || startAi.isPending}
              onClick={() =>
                startAi.mutate({
                  date: reviewDate || "latest",
                  provider: reviewProvider,
                  top_n: reviewTopN,
                  ai_mode: reviewMode,
                })
              }
            >
              {running ? "Running..." : "Run AI review"}
            </button>
          </div>
        </div>
        <div className="flex items-center gap-3 text-xs text-[var(--fg-muted)]">
          <span>Latest: {latestDate ?? "none"}</span>
          {startAi.error && (
            <span className="text-rose-400">{(startAi.error as Error).message}</span>
          )}
        </div>
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-base font-medium">Status</h2>
          {s && (
            <span
              className={`text-xs px-2 py-0.5 rounded font-mono ${
                running
                  ? "bg-amber-500/15 text-amber-300"
                  : s.status === "completed" && s.exit_code === 0
                  ? "bg-emerald-500/15 text-emerald-300"
                  : s.status === "failed" || s.status === "cancelled"
                  ? "bg-rose-500/15 text-rose-300"
                  : "bg-[var(--bg-elev-2)] text-[var(--fg-muted)]"
              }`}
            >
              {statusLabel}
            </span>
          )}
        </div>
        {s && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4 text-xs">
            <Stat label="Command" value={s.command ?? "-"} />
            <Stat label="PID" value={s.pid ?? "-"} />
            <Stat label="Started" value={s.started_at ?? "-"} />
            <Stat label="Completed" value={s.completed_at ?? "-"} />
            <Stat label="Duration" value={s.duration_s != null ? `${s.duration_s}s` : "-"} />
            <Stat label="Exit code" value={s.exit_code ?? "-"} />
            <Stat label="Mode" value={s.mode ?? "-"} />
            <Stat label="Latest run" value={s.latest_run ?? "-"} />
          </div>
        )}
        {s?.last_error && (
          <p className="mb-3 rounded border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            {s.last_error}
          </p>
        )}
        <div className="bg-black/30 rounded p-3 font-mono text-[11px] leading-relaxed max-h-96 overflow-auto whitespace-pre-wrap">
          {s?.log_tail?.length
            ? s.log_tail.join("\n")
            : "(no output yet)"}
        </div>
      </section>

      <MarketDataArchiveSection scanRunning={running} />
      <BundleImportSection scanRunning={running} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Stooq archive — re-import and rebuild the price store
// ---------------------------------------------------------------------------

function BundleImportSection({ scanRunning }: { scanRunning: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [path, setPath] = useState("");

  const run = useMutation({
    mutationFn: () => api.bundleImport(path),
    onSuccess: (r) => {
      if (r.rows_written > 0) {
        toast.show(`Uvezeno ${r.rows_written.toLocaleString()} barova do ${r.max_date}`);
      } else if (r.skipped_files.length) {
        toast.show("Ništa novo — bundle je već uvezen ili nema US dnevnih redaka");
      } else {
        toast.show("Nije pronađen nijedan bundle");
      }
      qc.invalidateQueries({ queryKey: ["archive-status"] });
    },
    onError: (e: Error) => toast.show(e.message, "error"),
  });

  const r = run.data;
  return (
    <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
      <h2 className="text-base font-medium mb-1">Dnevni bundle</h2>
      <p className="text-xs text-[var(--fg-muted)] mb-4">
        Stooqova dnevna datoteka — jedan dan, svi US simboli, jedna datoteka. Zamjenjuje mrežni
        delta: isti dan koji s mreže traje ~20 minuta uveze se u nekoliko sekundi. Ostavi polje
        prazno da se pregledaju podešene mape, ili upiši putanju do skinute datoteke.
      </p>

      <div className="flex flex-col sm:flex-row gap-2 mb-3">
        <input
          className="flex-1 bg-[var(--bg)] border border-[var(--border)] rounded px-3 py-2 text-xs font-mono"
          placeholder="npr. C:\Users\...\Downloads\20260723_d.txt  (prazno = podešene mape)"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          spellCheck={false}
        />
        <button
          className="btn-primary whitespace-nowrap"
          disabled={run.isPending || scanRunning}
          onClick={() => run.mutate()}
        >
          {run.isPending ? "Uvozim..." : "Uvezi bundle"}
        </button>
      </div>

      {scanRunning && (
        <div className="text-xs text-amber-300 mb-2">
          Scan je u tijeku; baza je zaključana dok ne završi.
        </div>
      )}

      {r && (
        <div className="text-xs space-y-1">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Stat label="Upisano" value={r.rows_written.toLocaleString()} />
            <Stat label="Tickera" value={r.tickers.toLocaleString()} />
            <Stat label="Do datuma" value={r.max_date ?? "—"} />
            <Stat
              label="Izbačeno leveraged"
              value={r.excluded_leveraged_rows.toLocaleString()}
            />
          </div>
          {r.skipped_files.map((f) => (
            <div key={f.path} className="text-[var(--fg-muted)]">
              preskočeno: {f.path.split(/[\/]/).pop()} — {f.reason}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function MarketDataArchiveSection({ scanRunning }: { scanRunning: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const statusQ = useQuery({
    queryKey: ["archive-status"],
    queryFn: api.archiveStatus,
    // Poll fast while the rebuild runs, slowly otherwise.
    refetchInterval: (q) => (q.state.data?.job.running ? 2000 : 30000),
    retry: false,
  });
  const start = useMutation({
    mutationFn: api.archiveImportStart,
    onSuccess: () => {
      toast.show("Uvoz arhive pokrenut");
      qc.invalidateQueries({ queryKey: ["archive-status"] });
    },
    onError: (e: Error) => toast.show(e.message, "error"),
  });

  const d = statusQ.data;
  const job = d?.job;
  const busy = Boolean(job?.running) || start.isPending;
  // A rebuild swaps the store file; a scan writing to it at the same time
  // would lose its work, so the two are mutually exclusive.
  const blocked = scanRunning || busy || !d?.exists;
  const lowDisk = d?.free_disk_gb != null && d.free_disk_gb < 6;

  return (
    <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
      <div className="flex items-center justify-between mb-1">
        <h2 className="text-base font-medium">Stooq arhiva</h2>
        {d?.newer_than_store && !busy && (
          <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
            novija od baze
          </span>
        )}
      </div>
      <p className="text-xs text-[var(--fg-muted)] mb-4">
        Ponovni uvoz pregradi bazu cijena iz lokalne arhive i zamijeni je tek kad nova prođe
        provjeru integriteta. Traje par minuta; stara baza ostaje kao backup.
      </p>

      {statusQ.error ? (
        <div className="text-xs text-rose-400">{(statusQ.error as Error).message}</div>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4 text-xs">
            <Stat label="Arhiva" value={d?.archive_max_date ?? "—"} />
            <Stat label="Baza" value={d?.store_max_date ?? "—"} />
            <Stat label="Datoteka" value={d?.files ? d.files.toLocaleString() : "—"} />
            <Stat label="Slobodno" value={d?.free_disk_gb != null ? `${d.free_disk_gb} GB` : "—"} />
          </div>

          {!d?.exists && (
            <div className="text-xs text-amber-300 mb-3">
              Arhiva nije pronađena na {d?.archive_dir ?? "—"}. Skini je sa stooq.com i raspakiraj
              onamo.
            </div>
          )}
          {lowDisk && d?.exists && (
            <div className="text-xs text-amber-300 mb-3">
              Malo slobodnog prostora — gradnja treba ~5 GB privremeno.
            </div>
          )}
          {scanRunning && (
            <div className="text-xs text-amber-300 mb-3">
              Scan je u tijeku; uvoz može krenuti tek kad završi.
            </div>
          )}

          <div className="flex items-center gap-3">
            <button
              className="btn-primary"
              disabled={blocked}
              onClick={() => start.mutate()}
              title={
                d?.newer_than_store
                  ? "Arhiva ima novije barove od baze"
                  : "Arhiva nije novija od baze — uvoz je moguć, ali neće dodati povijest"
              }
            >
              {busy ? "Uvozim..." : "Uvezi i pregradi"}
            </button>
            {job?.running && job.step && (
              <span className="text-xs text-[var(--fg-muted)]">{job.step}</span>
            )}
            {!job?.running && job?.status === "completed" && job.result && (
              <span className="text-xs text-emerald-300">
                {job.result.rows?.toLocaleString()} barova ·{" "}
                {job.result.min_date}–{job.result.max_date}
                {job.duration_s != null && ` · ${Math.round(job.duration_s)}s`}
              </span>
            )}
            {!job?.running && job?.status === "failed" && (
              <span className="text-xs text-rose-400">
                Nije uspjelo{job.last_error ? `: ${job.last_error}` : ""} — baza je netaknuta
              </span>
            )}
          </div>

          {d?.last_import?.imported_at && !job?.running && (
            <div className="mt-3 text-[11px] text-[var(--fg-faint)]">
              Zadnji uvoz: {d.last_import.imported_at.replace("T", " ").slice(0, 16)} ·{" "}
              {d.last_import.rows.toLocaleString()} barova
            </div>
          )}

          {job && job.log_tail.length > 0 && (
            <div className="mt-3 bg-[var(--bg)] border border-[var(--border)] rounded p-3 font-mono text-[11px] text-[var(--fg-muted)] whitespace-pre-wrap max-h-48 overflow-auto">
              {job.log_tail.slice(-12).join("\n")}
            </div>
          )}
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Automation tab — schedule scan + Telegram digest
// ---------------------------------------------------------------------------

function normalizeAutomationConfig(input?: Partial<AutomationConfig>): AutomationConfig {
  return {
    ...AUTOMATION_DEFAULTS,
    ...(input ?? {}),
    power_action: (input?.power_action ?? AUTOMATION_DEFAULTS.power_action) as AutomationConfig["power_action"],
  };
}

function AutomationTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const status = useQuery({
    queryKey: ["automation-status"],
    queryFn: api.automationStatus,
    refetchOnWindowFocus: false,
  });
  const serverDraft = useMemo(
    () => normalizeAutomationConfig(status.data?.config),
    [status.data?.config]
  );
  const [draftPatch, setDraftPatch] = useState<Partial<AutomationConfig>>({});
  const draft = useMemo(
    () => ({ ...serverDraft, ...draftPatch }),
    [serverDraft, draftPatch]
  );
  const [preview, setPreview] = useState("");

  const save = useMutation({
    mutationFn: () => api.automationSaveConfig(draft),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["automation-status"] });
      qc.invalidateQueries({ queryKey: ["config"] });
      toast.show("Automation settings saved", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const install = useMutation({
    mutationFn: async () => {
      await api.automationSaveConfig(draft);
      return api.automationInstall();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["automation-status"] });
      toast.show("Scheduled task installed/updated", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const remove = useMutation({
    mutationFn: api.automationRemove,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["automation-status"] });
      toast.show("Scheduled task removed", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const previewDigest = useMutation({
    mutationFn: async () => {
      await api.automationSaveConfig(draft);
      return api.automationPreviewDigest();
    },
    onSuccess: (res) => setPreview((res.stdout || res.stderr || "").trim()),
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const sendTest = useMutation({
    mutationFn: async () => {
      await api.automationSaveConfig(draft);
      return api.automationSendTestDigest();
    },
    onSuccess: (res) => {
      setPreview((res.stdout || res.stderr || "").trim());
      const detail = (res.stderr || res.stdout || "Telegram send failed").replace(/\s+/g, " ").slice(0, 220);
      toast.show(res.ok ? "Telegram test digest sent" : detail, res.ok ? "success" : "error");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const smokeRun = useMutation({
    mutationFn: async () => {
      await api.automationSaveConfig(draft);
      return api.automationDryRun();
    },
    onSuccess: (res) => {
      setPreview((res.stdout || res.stderr || "").trim());
      toast.show(res.ok ? "Automation smoke dry-run finished" : "Automation smoke dry-run failed", res.ok ? "success" : "error");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });

  const s: AutomationStatus | undefined = status.data;
  const busy = save.isPending || install.isPending || remove.isPending || previewDigest.isPending || sendTest.isPending || smokeRun.isPending;
  const lastTelegram = s?.telegram_marker.last_sent
    ? `${s.telegram_marker.last_sent.date ?? "-"} ${s.telegram_marker.last_sent.digest ?? ""}`.trim()
    : "-";
  const patch = <K extends keyof AutomationConfig>(key: K, value: AutomationConfig[K]) => {
    setDraftPatch((prev) => ({ ...prev, [key]: value }));
  };

  if (status.isLoading && !s) return <Loading />;

  return (
    <div className="space-y-6">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <div className="flex items-start justify-between gap-4 mb-4">
          <div>
            <h2 className="text-base font-medium">Daily server automation</h2>
            <p className="text-xs text-[var(--fg-muted)] mt-1">
              Windows wakes this PC, runs Stock Scout, sends Telegram, then applies the selected power action.
            </p>
          </div>
          <span
            className={`text-[10px] px-2 py-0.5 rounded font-mono ${
              s?.task.installed
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-[var(--bg-elev-2)] text-[var(--fg-muted)]"
            }`}
          >
            {s?.task.installed ? "TASK INSTALLED" : "NOT INSTALLED"}
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Field label="Automation">
            <label className="flex items-center gap-2 mt-2">
              <input type="checkbox" checked={draft.enabled} onChange={(e) => patch("enabled", e.target.checked)} />
              <span className="text-sm">Enabled</span>
            </label>
            <p className="text-[11px] text-[var(--fg-muted)] mt-2">
              If off, an installed task wakes up but exits without scanning or sending Telegram.
            </p>
          </Field>
          <Field label="Schedule time">
            <input className="input" type="time" value={draft.schedule_time} onChange={(e) => patch("schedule_time", e.target.value)} />
          </Field>
          <Field label="Schedule days">
            <select className="select" value={draft.weekdays_only ? "weekdays" : "daily"} onChange={(e) => patch("weekdays_only", e.target.value === "weekdays")}>
              <option value="weekdays">Weekdays</option>
              <option value="daily">Every day</option>
            </select>
          </Field>
          <Field label="Power action after run">
            <select className="select" value={draft.power_action} onChange={(e) => patch("power_action", e.target.value as AutomationConfig["power_action"])}>
              <option value="Hibernate">Hibernate</option>
              <option value="Sleep">Sleep</option>
              <option value="Shutdown">Shutdown</option>
              <option value="None">None</option>
            </select>
          </Field>
          <Field label="AI review">
            <label className="flex items-center gap-2 mt-2">
              <input type="checkbox" checked={draft.run_ai} onChange={(e) => patch("run_ai", e.target.checked)} />
              <span className="text-sm">Run fast AI after scan</span>
            </label>
          </Field>
          <Field label="AI provider">
            <select className="select" value={draft.ai_provider} onChange={(e) => patch("ai_provider", e.target.value)}>
              <option value="groq">Groq</option>
              <option value="mistral">Mistral</option>
              <option value="claude">Claude</option>
              <option value="ollama">Ollama</option>
            </select>
          </Field>
          <Field label="AI top N">
            <input className="input" type="number" min={1} max={100} value={draft.ai_top_n} onChange={(e) => patch("ai_top_n", parseInt(e.target.value || "15", 10))} />
          </Field>
          <Field label="Telegram focus">
            <input className="input" type="number" min={1} max={20} value={draft.telegram_top_focus} onChange={(e) => patch("telegram_top_focus", parseInt(e.target.value || "8", 10))} />
          </Field>
          <Field label="Telegram launch">
            <input className="input" type="number" min={1} max={20} value={draft.telegram_top_launch} onChange={(e) => patch("telegram_top_launch", parseInt(e.target.value || "4", 10))} />
          </Field>
          <Field label="Telegram accumulation">
            <input className="input" type="number" min={1} max={20} value={draft.telegram_top_accumulation} onChange={(e) => patch("telegram_top_accumulation", parseInt(e.target.value || "4", 10))} />
          </Field>
        </div>

        <div className="flex flex-wrap gap-2 mt-5">
          <button className="btn-primary" disabled={busy} onClick={() => save.mutate()}>
            Save settings
          </button>
          <button className="btn-primary" disabled={busy || !draft.enabled} onClick={() => install.mutate()}>
            Install / update task
          </button>
          <button className="btn-secondary" disabled={busy || !s?.task.installed} onClick={() => remove.mutate()}>
            Remove task
          </button>
          <button className="btn-secondary" disabled={busy} onClick={() => previewDigest.mutate()}>
            Preview Telegram
          </button>
          <button className="btn-secondary" disabled={busy || !s?.telegram.bot_token_set || !s?.telegram.chat_id_set} onClick={() => sendTest.mutate()}>
            Send test digest
          </button>
          <button className="btn-secondary" disabled={busy} onClick={() => smokeRun.mutate()}>
            Smoke dry-run
          </button>
        </div>
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">Status</h2>
        <div className="grid grid-cols-2 md:grid-cols-6 gap-3 text-xs mb-4">
          <Stat label="Telegram bot" value={s?.telegram.bot_token_set ? "SET" : "EMPTY"} />
          <Stat label="Telegram chat" value={s?.telegram.chat_id_set ? "SET" : "EMPTY"} />
          <Stat label="Task state" value={s?.task.status ?? (s?.task.installed ? "Installed" : "Missing")} />
          <Stat label="Next run" value={s?.task.next_run_time ?? "-"} />
          <Stat label="Last run" value={s?.task.last_run_time ?? "-"} />
          <Stat label="Last result" value={s?.task.last_result ?? "-"} />
          <Stat label="Last Telegram" value={lastTelegram} />
        </div>
        <div className="text-xs text-[var(--fg-muted)] mb-2">
          Telegram marker: {s?.telegram_marker.path ?? "none"} {s?.telegram_marker.error ? `(${s.telegram_marker.error})` : ""}
        </div>
        <div className="text-xs text-[var(--fg-muted)] mb-2">
          Latest automation log: {s?.latest_log ?? "none"}
        </div>
        <div className="bg-black/30 rounded p-3 font-mono text-[11px] leading-relaxed max-h-56 overflow-auto whitespace-pre-wrap">
          {preview || (s?.latest_log_tail?.length ? s.latest_log_tail.join("\n") : "(no automation output yet)")}
        </div>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Providers tab
// ---------------------------------------------------------------------------

function ProvidersTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const cfg = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const health = useQuery({
    queryKey: ["providers-health"],
    queryFn: api.providersHealth,
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: api.putConfig,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
      toast.show("Provideri spremljeni", "success");
    },
    onError: (e) => toast.show(`Greška: ${(e as Error).message}`, "error"),
  });

  const c = cfg.data as ConfigShape | undefined;
  if (!c) return <Loading />;
  const p = c.providers ?? {};

  const update = (field: string, value: string) =>
    save.mutate({ providers: { [field]: value || null } });

  return (
    <div className="space-y-6">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-1">Provider hijerarhija</h2>
        <p className="text-xs text-[var(--fg-muted)] mb-4">
          Primary = glavni source EOD podataka. Fallback se aktivira ako primary
          fail-a. Trenutna preporuka:{" "}
          <strong>alpaca</strong> primary, <strong>yfinance</strong> fallback,{" "}
          <strong>tiingo</strong> validation + tertiary fallback.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Field label="Primary data provider">
            <select
              className="select"
              value={p.primary_data_provider ?? "alpaca"}
              onChange={(e) => update("primary_data_provider", e.target.value)}
            >
              {PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Fallback provider">
            <select
              className="select"
              value={p.fallback_provider ?? "yfinance"}
              onChange={(e) => update("fallback_provider", e.target.value)}
            >
              {PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Tertiary fallback">
            <select
              className="select"
              value={p.tertiary_fallback_provider ?? "tiingo"}
              onChange={(e) =>
                update("tertiary_fallback_provider", e.target.value)
              }
            >
              {PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Validation provider (cross-check top 30)">
            <select
              className="select"
              value={p.secondary_validation_provider ?? "tiingo"}
              onChange={(e) =>
                update("secondary_validation_provider", e.target.value)
              }
            >
              {PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Sector / industry provider">
            <select
              className="select"
              value={p.sector_provider ?? "fmp"}
              onChange={(e) => update("sector_provider", e.target.value)}
            >
              {PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Broker (IBKR)">
            <select
              className="select"
              value={p.broker_provider ?? "ibkr"}
              onChange={(e) => update("broker_provider", e.target.value)}
            >
              <option value="ibkr">ibkr</option>
              <option value="alpaca">alpaca</option>
            </select>
          </Field>
        </div>
        {save.isPending && (
          <p className="text-xs text-[var(--fg-muted)] mt-3">Spremam...</p>
        )}
        {save.isSuccess && !save.isPending && (
          <p className="text-xs text-emerald-400 mt-3">Spremljeno.</p>
        )}
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-base font-medium">Health check</h2>
          <button
            onClick={() => health.refetch()}
            className="text-xs text-[var(--fg-muted)] hover:text-[var(--fg)] border border-[var(--border)] rounded px-2 py-0.5"
          >
            ↻ refresh
          </button>
        </div>
        {health.isLoading && <Loading />}
        {health.data && <HealthList data={health.data} />}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// AI tab
// ---------------------------------------------------------------------------

function AITab() {
  const qc = useQueryClient();
  const toast = useToast();
  const cfg = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const health = useQuery({
    queryKey: ["ai-health"],
    queryFn: api.aiHealth,
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: api.putConfig,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
      toast.show("AI postavke spremljene", "success");
    },
    onError: (e) => toast.show(`Greška: ${(e as Error).message}`, "error"),
  });

  const c = cfg.data as ConfigShape | undefined;
  if (!c) return <Loading />;
  const a = c.ai_ranker ?? {};

  const update = (patch: Record<string, unknown>) =>
    save.mutate({ ai_ranker: patch });

  return (
    <div className="space-y-6">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">AI ranker</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Field label="Provider">
            <select
              className="select"
              value={a.provider ?? "claude"}
              onChange={(e) => {
                const newProvider = e.target.value;
                const defaultModel = AI_DEFAULT_MODELS[newProvider];
                // Auto-switch model when provider changes, unless user has a
                // non-default custom model set for the current provider.
                const isDefaultModel =
                  a.model === AI_DEFAULT_MODELS[a.provider ?? "claude"];
                update(
                  isDefaultModel
                    ? { provider: newProvider, model: defaultModel }
                    : { provider: newProvider }
                );
              }}
            >
              {AI_PROVIDER_OPTIONS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Model">
            <input
              className="input"
              value={a.model ?? ""}
              onChange={(e) => update({ model: e.target.value })}
              placeholder="claude-haiku-4-5-20251001 / mistral-small-latest / llama-3.3-70b-versatile"
            />
          </Field>
          <Field label="Max AI candidates">
            <input
              type="number"
              min={1}
              max={60}
              className="input"
              value={a.max_candidates ?? 15}
              onChange={(e) => update({ max_candidates: parseInt(e.target.value || "15", 10) })}
            />
          </Field>
          <Field label="Temperature">
            <input
              type="number"
              step="0.1"
              min={0}
              max={2}
              className="input"
              value={a.temperature ?? 0.2}
              onChange={(e) => update({ temperature: parseFloat(e.target.value) })}
            />
          </Field>
          <Field label="Enabled">
            <label className="flex items-center gap-2 mt-2">
              <input
                type="checkbox"
                checked={a.enabled ?? true}
                onChange={(e) => update({ enabled: e.target.checked })}
              />
              <span className="text-sm">AI ranker aktivan po default-u</span>
            </label>
          </Field>
          <Field label="Compact input">
            <label className="flex items-center gap-2 mt-2">
              <input
                type="checkbox"
                checked={a.compact_input ?? true}
                onChange={(e) => update({ compact_input: e.target.checked })}
              />
              <span className="text-sm">Focus List payload za free AI</span>
            </label>
          </Field>
          <Field label="Groq timeout (s)">
            <input
              type="number"
              min={5}
              max={120}
              className="input"
              value={a.groq_timeout_seconds ?? 45}
              onChange={(e) => update({ groq_timeout_seconds: parseFloat(e.target.value) })}
            />
          </Field>
          <Field label="Mistral timeout (s)">
            <input
              type="number"
              min={5}
              max={120}
              className="input"
              value={a.mistral_timeout_seconds ?? 60}
              onChange={(e) => update({ mistral_timeout_seconds: parseFloat(e.target.value) })}
            />
          </Field>
        </div>

        {/* Fallback chain editor */}
        <div className="mt-5 pt-4 border-t border-[var(--border)]">
          <div className="flex items-center justify-between mb-1">
            <h3 className="text-sm font-medium">Fallback redoslijed</h3>
            <button
              className="text-xs border border-[var(--border)] rounded px-2 py-0.5 text-[var(--fg-muted)] hover:text-[var(--fg)]"
              onClick={() =>
                update({
                  fallback_chain: [
                    ...(a.fallback_chain ?? []),
                    { provider: "groq", model: AI_DEFAULT_MODELS.groq },
                  ],
                })
              }
            >
              + dodaj
            </button>
          </div>
          <p className="text-xs text-[var(--fg-faint)] mb-3">
            Ako primarni AI padne (kvota, nestane novca, greška), ranker
            automatski prelazi na sljedeći u listi. Ollama (lokalno) je dobar
            zadnji backstop.
          </p>
          <div className="space-y-2">
            {(a.fallback_chain ?? []).length === 0 && (
              <p className="text-xs text-[var(--fg-faint)]">Nema fallback providera.</p>
            )}
            {(a.fallback_chain ?? []).map((entry, i) => (
              <div key={i} className="flex items-center gap-2">
                <span className="text-[11px] text-[var(--fg-faint)] w-4 text-right">{i + 1}.</span>
                <select
                  className="select"
                  value={entry.provider}
                  onChange={(e) => {
                    const chain = [...(a.fallback_chain ?? [])];
                    chain[i] = {
                      provider: e.target.value,
                      model: AI_DEFAULT_MODELS[e.target.value] ?? entry.model,
                    };
                    update({ fallback_chain: chain });
                  }}
                >
                  {AI_PROVIDER_OPTIONS.filter((o) => o !== "none").map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
                <input
                  className="input flex-1"
                  value={entry.model}
                  onChange={(e) => {
                    const chain = [...(a.fallback_chain ?? [])];
                    chain[i] = { ...chain[i], model: e.target.value };
                    update({ fallback_chain: chain });
                  }}
                />
                <button
                  className="text-xs text-[var(--red)] hover:underline px-1"
                  onClick={() => {
                    const chain = (a.fallback_chain ?? []).filter((_, j) => j !== i);
                    update({ fallback_chain: chain });
                  }}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-base font-medium">AI health check</h2>
          <button
            onClick={() => health.refetch()}
            className="text-xs text-[var(--fg-muted)] hover:text-[var(--fg)] border border-[var(--border)] rounded px-2 py-0.5"
          >
            ↻ refresh (~5s)
          </button>
        </div>
        {health.isLoading && <Loading />}
        {health.data && <HealthList data={health.data} />}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// API keys tab
// ---------------------------------------------------------------------------

const KEY_INFO: Record<string, { label: string; signup: string }> = {
  ANTHROPIC_API_KEY: { label: "Claude (Anthropic)", signup: "console.anthropic.com" },
  OPENAI_API_KEY: { label: "OpenAI", signup: "platform.openai.com" },
  MISTRAL_API_KEY: { label: "Mistral (free)", signup: "console.mistral.ai" },
  GROQ_API_KEY: { label: "Groq (free)", signup: "console.groq.com" },
  TIINGO_API_KEY: { label: "Tiingo", signup: "tiingo.com" },
  FMP_API_KEY: { label: "FMP", signup: "financialmodelingprep.com" },
  FRED_API_KEY: { label: "FRED (HY spread, free)", signup: "fredaccount.stlouisfed.org/apikeys" },
  ALPACA_API_KEY: { label: "Alpaca key", signup: "alpaca.markets" },
  ALPACA_SECRET_KEY: { label: "Alpaca secret", signup: "alpaca.markets" },
  TELEGRAM_BOT_TOKEN: { label: "Telegram bot token", signup: "telegram BotFather" },
  TELEGRAM_CHAT_ID: { label: "Telegram chat ID", signup: "telegram" },
};

function KeysTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["env-status"], queryFn: api.envStatus });
  const save = useMutation({
    mutationFn: api.putEnv,
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ["env-status"] });
      toast.show(`API ključevi spremljeni: ${data.updated.join(", ")}`, "success");
    },
    onError: (e) => toast.show(`Greška: ${(e as Error).message}`, "error"),
  });

  const [drafts, setDrafts] = useState<Record<string, string>>({});

  if (!status.data) return <Loading />;

  const submit = () => {
    const payload: Record<string, string> = {};
    for (const [k, v] of Object.entries(drafts)) {
      if (v.trim()) payload[k] = v.trim();
    }
    if (Object.keys(payload).length > 0) {
      save.mutate(payload, { onSuccess: () => setDrafts({}) });
    }
  };

  return (
    <div className="space-y-4">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-2">.env API keys</h2>
        <p className="text-xs text-[var(--fg-muted)] mb-4">
          Vrijednosti se nikad ne čitaju natrag — vidiš samo SET/EMPTY. Da
          obrišeš ključ, upiši novi (nije moguće obrisati iz UI-a iz sigurnosnih
          razloga).
        </p>
        <div className="space-y-3">
          {Object.entries(KEY_INFO).map(([key, info]) => {
            const isSet = status.data?.[key];
            return (
              <div
                key={key}
                className="grid grid-cols-12 gap-3 items-center pb-3 border-b border-[var(--border)] last:border-0"
              >
                <div className="col-span-4">
                  <div className="text-sm">{info.label}</div>
                  <div className="text-[10px] text-[var(--fg-faint)] font-mono">
                    {key}
                  </div>
                </div>
                <div className="col-span-2">
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded font-mono ${
                      isSet
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {isSet ? "SET" : "EMPTY"}
                  </span>
                </div>
                <div className="col-span-5">
                  <input
                    type="password"
                    className="input"
                    placeholder={isSet ? "(set — change here)" : "(empty)"}
                    value={drafts[key] ?? ""}
                    onChange={(e) =>
                      setDrafts({ ...drafts, [key]: e.target.value })
                    }
                  />
                </div>
                <div className="col-span-1 text-right text-[10px] text-[var(--fg-faint)]">
                  {info.signup}
                </div>
              </div>
            );
          })}
        </div>
        <div className="flex items-center justify-between mt-4">
          <p className="text-xs text-[var(--fg-muted)]">
            Restart backenda nije potreban — `.env` se čita pri svakom AI
            pozivu.
          </p>
          <button
            className="btn-primary"
            disabled={save.isPending || Object.keys(drafts).length === 0}
            onClick={submit}
          >
            {save.isPending ? "Spremam..." : "Spremi izmjene"}
          </button>
        </div>
        {save.isSuccess && !save.isPending && (
          <p className="text-xs text-emerald-400 mt-2">
            Spremljeno: {save.data?.updated.join(", ")}
          </p>
        )}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Setups tab
// ---------------------------------------------------------------------------

function SetupsTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const cfg = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const save = useMutation({
    mutationFn: api.putConfig,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
      toast.show("Setup postavke spremljene", "success");
    },
    onError: (e) => toast.show(`Greška: ${(e as Error).message}`, "error"),
  });

  const c = cfg.data as ConfigShape | undefined;
  if (!c) return <Loading />;

  const setups = c.setups ?? {};
  const toggle = (name: string, enabled: boolean) =>
    save.mutate({ setups: { [name]: { enabled } } });

  return (
    <div className="space-y-4">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">Setup detektori</h2>
        <p className="text-xs text-[var(--fg-muted)] mb-4">
          Uključi/isključi pojedine setup obrasce. Za detaljnije podešavanje
          pragova edita direktno <code>config/config.yaml</code>.
        </p>
        <div className="space-y-2">
          {[
            ["glb", "Green Line Breakout (Eric Wish)"],
            ["minervini", "Minervini Trend Template"],
            ["tight_breakout", "Tight Breakout / VCP"],
            ["weinstein", "Weinstein Stage 2"],
            ["high_rs", "High RS at 52w high"],
            ["ema_cross", "10/20 EMA Cross (Stamatoudis)"],
            ["guppy", "Guppy / RWB (Eric Wish)"],
            ["rwb_squeeze_thrust", "RWB Squeeze Thrust"],
            ["ema_stack_launch", "EMA Stack Launch"],
            ["accumulation", "Accumulation Footprint"],
            ["long_base_launch", "Long Base Launch"],
            ["crash_base_stage1", "Crash Base Stage 1"],
          ].map(([key, label]) => (
            <label
              key={key}
              className="flex items-center gap-3 p-3 border border-[var(--border)] rounded cursor-pointer hover:bg-[var(--bg-elev-2)]"
            >
              <input
                type="checkbox"
                checked={setups[key]?.enabled ?? true}
                onChange={(e) => toggle(key, e.target.checked)}
              />
              <span className="text-sm flex-1">{label}</span>
              <span className="text-[10px] text-[var(--fg-faint)] font-mono">
                {key}
              </span>
            </label>
          ))}
        </div>
      </section>

      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <h2 className="text-base font-medium mb-3">Prefilter pragovi</h2>
        <PrefilterEditor cfg={c} onSave={(patch) => save.mutate({ prefilter: patch })} />
      </section>
    </div>
  );
}

function PrefilterEditor({
  cfg,
  onSave,
}: {
  cfg: ConfigShape;
  onSave: (patch: Record<string, unknown>) => void;
}) {
  const p = cfg.prefilter ?? {};
  const [drafts, setDrafts] = useState<{ [k: string]: string }>({});
  const get = (k: keyof typeof p, fallback: number) =>
    drafts[k] !== undefined ? drafts[k] : String(p[k] ?? fallback);
  const num = (s: string) => (s === "" ? undefined : parseFloat(s));

  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <Field label="Min price ($)">
        <input
          className="input"
          value={get("min_price", 5)}
          onChange={(e) =>
            setDrafts({ ...drafts, min_price: e.target.value })
          }
        />
      </Field>
      <Field label="Min $ volume 50d">
        <input
          className="input"
          value={get("min_avg_dollar_volume_50d", 5_000_000)}
          onChange={(e) =>
            setDrafts({ ...drafts, min_avg_dollar_volume_50d: e.target.value })
          }
        />
      </Field>
      <Field label="Max distance to 52w high (%)">
        <input
          className="input"
          value={get("max_distance_to_52w_high_pct", 30)}
          onChange={(e) =>
            setDrafts({ ...drafts, max_distance_to_52w_high_pct: e.target.value })
          }
        />
      </Field>
      <div className="md:col-span-3">
        <button
          className="btn-primary"
          disabled={Object.keys(drafts).length === 0}
          onClick={() => {
            const patch: Record<string, unknown> = {};
            for (const [k, v] of Object.entries(drafts)) {
              const n = num(v);
              if (n !== undefined && !Number.isNaN(n)) patch[k] = n;
            }
            onSave(patch);
            setDrafts({});
          }}
        >
          Spremi pragove
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Scoring tab
// ---------------------------------------------------------------------------

const DEFAULT_SCORE_WEIGHTS = SCORE_PRESETS[0].weights;

function normalizeWeights(input?: Partial<Record<ScoreWeightKey, number>>): Record<ScoreWeightKey, number> {
  const out = { ...DEFAULT_SCORE_WEIGHTS };
  for (const item of SCORE_COMPONENTS) {
    const value = input?.[item.key];
    if (typeof value === "number" && Number.isFinite(value)) out[item.key] = value;
  }
  return out;
}

function ScoringTab() {
  const qc = useQueryClient();
  const toast = useToast();
  const cfg = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const [draftOverride, setDraftOverride] = useState<Record<ScoreWeightKey, number> | null>(null);
  const c = cfg.data as ConfigShape | undefined;
  const serverWeights = useMemo(() => normalizeWeights(c?.scoring?.weights), [c?.scoring?.weights]);
  const draft = draftOverride ?? serverWeights;

  const save = useMutation({
    mutationFn: () => api.putConfig({ scoring: { weights: draft } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
      toast.show("Scoring weights saved", "success");
    },
    onError: (e) => toast.show((e as Error).message, "error"),
  });
  const total = weightTotal(draft);
  const totalPct = Math.round(total * 1000) / 10;
  const overLimit = total > 1.000001;
  const preset = SCORE_PRESETS.find((p) => weightsMatch(p.weights, draft));

  const setWeight = (key: ScoreWeightKey, pct: number) => {
    const next = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0)) / 100;
    setDraftOverride((prev) => ({ ...(prev ?? draft), [key]: Math.round(next * 10000) / 10000 }));
  };

  if (!cfg.data) return <Loading />;

  return (
    <div className="space-y-6">
      <section className="bg-[var(--bg-elev)] border border-[var(--border)] rounded-lg p-5">
        <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-medium">Score weighting</h2>
            <p className="mt-1 text-xs text-[var(--fg-muted)]">
              Presets are shortcuts. You can still tune every component manually; total weight cannot exceed 100%.
            </p>
          </div>
          <div className={`rounded border px-3 py-1.5 text-xs ${overLimit ? "border-rose-500/40 bg-rose-500/10 text-rose-200" : "border-[var(--border)] bg-[var(--surface-2)] text-[var(--fg-muted)]"}`}>
            Total <span className="font-mono font-semibold">{totalPct.toFixed(1)}%</span>
            {!overLimit && total < 1 && <span className="ml-2 text-[var(--fg-faint)]">unused {(100 - totalPct).toFixed(1)}%</span>}
          </div>
        </div>

        <div className="mb-5 flex flex-wrap gap-2">
          {SCORE_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => setDraftOverride({ ...p.weights })}
              className={`rounded border px-3 py-1.5 text-xs transition-colors ${
                preset?.id === p.id
                  ? "border-[var(--accent)]/50 bg-[var(--accent-bg)] text-[var(--accent-strong)]"
                  : "border-[var(--border)] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="space-y-3">
          {SCORE_COMPONENTS.map((item) => {
            const pct = Math.round((draft[item.key] ?? 0) * 1000) / 10;
            return (
              <div key={item.key} className="grid gap-2 rounded border border-[var(--border)] bg-[var(--surface-1)] p-3 md:grid-cols-[170px_1fr_86px] md:items-center">
                <div>
                  <div className="text-sm font-medium text-[var(--fg)]" title={item.text}>{item.label}</div>
                  <div className="text-[11px] leading-snug text-[var(--fg-faint)]">{item.text}</div>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  value={pct}
                  onChange={(e) => setWeight(item.key, Number(e.target.value))}
                  className="w-full"
                />
                <div className="flex items-center gap-1">
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step={1}
                    className="input text-right"
                    value={Number.isInteger(pct) ? String(pct.toFixed(0)) : String(pct)}
                    onChange={(e) => setWeight(item.key, Number(e.target.value))}
                  />
                  <span className="text-xs text-[var(--fg-faint)]">%</span>
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-[var(--fg-muted)]">
            Current preset: <span className="font-semibold text-[var(--fg)]">{preset?.label ?? "Custom"}</span>
          </p>
          <button
            className="btn-primary"
            disabled={overLimit || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving..." : "Save weights"}
          </button>
        </div>
      </section>

    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared atoms
// ---------------------------------------------------------------------------

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-[11px] uppercase tracking-wide text-[var(--fg-faint)]">
        {label}
      </span>
      {children}
    </label>
  );
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="border border-[var(--border)] rounded p-2">
      <div className="text-[10px] uppercase text-[var(--fg-faint)] tracking-wide">
        {label}
      </div>
      <div className="font-mono text-xs truncate">{String(value)}</div>
    </div>
  );
}

function Loading() {
  return <div className="text-sm text-[var(--fg-muted)]">Učitavam...</div>;
}

function HealthList({ data }: { data: ProviderHealthMap }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
      {Object.entries(data).map(([name, info]) => (
        <div
          key={name}
          className="flex items-center gap-3 p-2.5 border border-[var(--border)] rounded"
        >
          <span
            className={`inline-block w-2 h-2 rounded-full ${
              info.healthy ? "bg-emerald-400" : "bg-rose-400"
            }`}
          />
          <span className="text-sm font-medium w-20">{name}</span>
          <span className="text-xs text-[var(--fg-muted)] truncate flex-1">
            {info.detail}
          </span>
        </div>
      ))}
    </div>
  );
}
