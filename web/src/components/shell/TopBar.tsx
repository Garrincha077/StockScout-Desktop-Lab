"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter, usePathname, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Menu, Activity, ChevronDown } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/ui";
import { changeRunHref, decodeRunId, displayRunLabel, runBaseDate } from "@/lib/runs";
import type { RunSummary } from "@/lib/types";
import { CommandSearch } from "./CommandSearch";
import { Modal } from "../ui/Modal";
import { MarketStressDetails } from "../MarketStressDetails";
import { usePersonalHy } from "@/lib/personalHy";
import { withPersonalHyStress } from "@/lib/personalMarketStress";

const REGIME_TONE: Record<string, string> = {
  confirmed_uptrend: "text-[var(--green)]",
  under_pressure: "text-[var(--yellow)]",
  correction: "text-[var(--red)]",
  unknown: "text-[var(--fg-faint)]",
};

function MarketStatusPill({ date }: { date: string }) {
  const [open, setOpen] = useState(false);
  const { reading } = usePersonalHy(date.slice(0, 10));
  const statsQ = useQuery({ queryKey: ["run-stats", date], queryFn: () => api.runStats(date), retry: false });
  const stats = statsQ.data as Record<string, unknown> | undefined;
  const regime = stats?.regime as Record<string, unknown> | undefined;
  const state = (regime?.state as string) ?? "unknown";
  const stress = withPersonalHyStress(regime?.stress as Record<string, unknown> | undefined, reading, date.slice(0, 10));
  const stressLevel = stress?.level as number | undefined;
  const guppy = (regime?.guppy_state as string) ?? undefined;
  const weeklyRsi = stress?.weekly_rsi as number | undefined;
  const vix = stress?.vix as number | undefined;
  const hySpread = stress?.hy_spread as number | undefined;
  const conditionsMet = (stress?.conditions_met as string[] | undefined) ?? [];
  const tooltip = [
    `Regime: ${state.replace(/_/g, " ")}`,
    guppy ? `Guppy: ${guppy}` : null,
    stressLevel != null ? `Stress ${stressLevel} — ${(stress?.label as string) ?? ""}` : null,
    conditionsMet.length ? `Triggered: ${conditionsMet.join(", ")}` : "No stress conditions tripped",
    weeklyRsi != null ? `Weekly RSI(14): ${weeklyRsi.toFixed(1)}` : null,
    vix != null ? `VIX: ${vix.toFixed(1)}` : null,
    hySpread != null ? `HY OAS spread: ${hySpread.toFixed(2)}%` : null,
  ]
    .filter(Boolean)
    .join("\n");
  const dotColor =
    state === "confirmed_uptrend" ? "var(--green)" : state === "correction" ? "var(--red)" : state === "under_pressure" ? "var(--yellow)" : "var(--fg-faint)";
  return (
    <><button type="button" aria-label="Open market stress and credit inputs" title={tooltip} onClick={() => setOpen(true)} className="flex items-center gap-2 h-11 w-11 justify-center sm:h-9 sm:w-auto rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] sm:px-3 text-xs">
      <Activity className="h-3.5 w-3.5 text-[var(--fg-faint)]" />
      <span className="hidden lg:inline text-[var(--fg-faint)] uppercase tracking-wider text-[10px]">Market</span>
      <span className="hidden sm:flex items-center gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full animate-pulse-dot" style={{ background: dotColor }} />
        <span className={cn("font-medium", REGIME_TONE[state] ?? "")}>{state.replace(/_/g, " ")}</span>
      </span>
      {stressLevel != null && stressLevel > 0 && (
        <span className="hidden sm:inline text-[var(--fg-faint)]">· stress {stressLevel}</span>
      )}
    </button><Modal open={open} onClose={() => setOpen(false)} title="Market context" width="lg">
      <p className="mb-3 text-sm">{state.replace(/_/g, " ")} · {displayRunLabel(date)}{stressLevel != null ? ` · stress ${stressLevel}: ${stress?.label ?? ""}` : ""}</p>
      {stress ? <MarketStressDetails stress={stress} date={date} /> : <p className="text-sm text-[var(--fg-muted)]">Market inputs are unavailable for this saved session.</p>}
    </Modal></>
  );
}

export function TopBar({
  date,
  runs,
  onMenuClick,
}: {
  date: string;
  runs: RunSummary[];
  onMenuClick: () => void;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const query = useSearchParams();
  const runId = decodeRunId(date);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const current = runs.find((r) => decodeRunId(r.run_id) === runId || decodeRunId(r.date) === runId);
  const label = current?.display_label ?? displayRunLabel(runId);
  const grouped = useMemo(() => {
    const map = new Map<string, RunSummary[]>();
    for (const run of runs.length ? runs : [{
      date: runId,
      run_id: runId,
      base_date: runBaseDate(runId),
      version: 0,
      is_original: true,
      display_label: displayRunLabel(runId),
      created_at: "",
      candidates_count: 0,
      excluded_count: 0,
      has_ai: false,
    }]) {
      const key = run.base_date || runBaseDate(run.run_id || run.date);
      map.set(key, [...(map.get(key) ?? []), run]);
    }
    return Array.from(map.entries());
  }, [runId, runs]);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onEsc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", onDoc);
    document.addEventListener("keydown", onEsc);
    return () => {
      document.removeEventListener("pointerdown", onDoc);
      document.removeEventListener("keydown", onEsc);
    };
  }, [open]);

  return (
    <header className="sticky top-0 z-30 flex items-center gap-2 sm:gap-3 h-[var(--topbar-h)] px-2 sm:px-4 border-b border-[var(--border)] bg-[color-mix(in_oklab,var(--surface-0)_88%,transparent)] backdrop-blur-md">
      <button onClick={onMenuClick} className="md:hidden shrink-0 grid h-11 w-11 place-items-center text-[var(--fg-muted)] hover:text-[var(--fg)]" aria-label="Open menu">
        <Menu className="h-5 w-5" />
      </button>

      <CommandSearch date={date} className="min-w-0 flex-1 sm:max-w-xs" />

      <div className="ml-auto flex min-w-0 shrink-0 items-center gap-2">
        <MarketStatusPill date={date} />
        <div ref={ref} className="relative">
          <button
            type="button"
            aria-label="Choose report session"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex h-11 sm:h-9 max-w-[140px] sm:max-w-[260px] items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-2 sm:px-3 font-mono text-[12px] sm:text-[13px] text-[var(--fg)] transition-colors hover:border-[var(--border-strong)]"
            title={current?.is_original === false ? "Versioned report" : "Original report"}
          >
            <span className="truncate">{label}</span>
            {current?.is_original === false && (
              <span className="rounded border border-[var(--accent)]/40 bg-[var(--accent-bg)] px-1.5 py-0.5 text-[10px] font-sans font-semibold text-[var(--accent-strong)]">
                version
              </span>
            )}
            <ChevronDown className={cn("h-4 w-4 text-[var(--fg-faint)] transition-transform", open && "rotate-180")} />
          </button>
          {open && (
            <div className="absolute right-0 z-50 mt-1.5 max-h-[360px] min-w-[280px] overflow-auto rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--surface-2)] p-1 shadow-[var(--shadow-lg)] animate-rise scrollbar-thin">
              {grouped.map(([baseDate, items]) => (
                <div key={baseDate} className="py-1">
                  <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--fg-faint)]">
                    {displayRunLabel(baseDate)}
                  </div>
                  {items.map((run) => {
                    const id = run.run_id || run.date;
                    const active = decodeRunId(id) === runId;
                    return (
                      <div
                        key={id}
                        className={cn(
                          "flex items-center gap-2 rounded-[var(--radius-sm)] px-2 py-1.5",
                          active ? "bg-[var(--surface-3)] text-[var(--fg)]" : "text-[var(--fg-muted)] hover:bg-[var(--surface-3)] hover:text-[var(--fg)]"
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setOpen(false);
                            router.push(changeRunHref(id, pathname, query.toString()));
                          }}
                          className="min-w-0 flex-1 text-left"
                        >
                          <span className="block truncate font-mono text-[13px]">{run.display_label ?? displayRunLabel(id)}</span>
                          <span className="block truncate text-[10px] text-[var(--fg-faint)]">
                            {run.is_original ? "original" : `version ${run.version}`} - {run.candidates_count} candidates
                          </span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
