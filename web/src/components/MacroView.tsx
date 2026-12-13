"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { TrendingUp } from "lucide-react";
import { api } from "@/lib/api";
import type { MacroReturnRow } from "@/lib/types";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { SourceDateNotice } from "./SourceDateNotice";
import { usePersistentState } from "@/lib/usePersistentState";
import { TreasuryCurve } from "./TreasuryCurve";

type Win = "1W" | "1M" | "3M" | "YTD" | "1Y";

const WINDOWS: Segment<Win>[] = [
  { id: "1W", label: "1W" },
  { id: "1M", label: "1M" },
  { id: "3M", label: "3M" },
  { id: "YTD", label: "YTD" },
  { id: "1Y", label: "1Y" },
];

// Asset-class colors per the reference legend.
const CLASS_COLOR: Record<string, string> = {
  Equities: "#3b82f6", // blue
  "Fixed Income": "#22c55e", // green
  Commodities: "#d4a017", // gold
  FX: "#9ca3af", // gray
  "Real Estate": "#1e3a8a", // dark blue
  Crypto: "#ef4444", // red
};

const CLASS_ORDER = ["Equities", "Fixed Income", "Commodities", "FX", "Real Estate", "Crypto"];

function classColor(c: string): string {
  return CLASS_COLOR[c] ?? "#9ca3af";
}

function Bar({ row, maxAbs }: { row: MacroReturnRow; maxAbs: number }) {
  const pct = row.return_pct;
  const widthPct = maxAbs > 0 ? (Math.abs(pct) / maxAbs) * 50 : 0;
  const positive = pct >= 0;
  const color = classColor(row.asset_class);
  const sign = positive ? "+" : "";

  return (
    <div className="flex items-center gap-2 py-2" aria-label={`${row.label} (${row.ticker}): ${sign}${pct.toFixed(1)} percent`}>
      <div className="w-28 shrink-0 text-[12px] text-[var(--fg-muted)] sm:w-40" title={`${row.label} (${row.ticker})`}>
        <div className="break-words leading-tight">{row.label}</div>
        <div className="mt-0.5 font-mono text-[10px] text-[var(--fg-faint)]">{row.ticker}</div>
      </div>
      {/* Diverging track: center = 0 */}
      <div aria-hidden="true" className="relative h-5 min-w-0 flex-1">
        <div className="absolute inset-y-0 left-1/2 w-px bg-[var(--border)]" />
        <div
          className="absolute inset-y-0.5 rounded-[3px]"
          style={
            positive
              ? { left: "50%", width: `${widthPct}%`, backgroundColor: color }
              : { right: "50%", width: `${widthPct}%`, backgroundColor: color, opacity: 0.85 }
          }
        />
      </div>
      <div
        className="w-16 shrink-0 text-right text-[12px] font-semibold tnum"
        style={{ color: positive ? "var(--green)" : "var(--red)" }}
      >
        {sign}
        {pct.toFixed(1)}%
      </div>
    </div>
  );
}

export function MacroView({ date }: { date: string }) {
  const [win, setWin] = usePersistentState<Win>("scout:view:macro:window", "1M");
  const q = useQuery({ queryKey: ["macro", date], queryFn: () => api.macroReturns(date) });

  const rows = useMemo<MacroReturnRow[]>(() => {
    const w = q.data?.windows?.[win] ?? [];
    return w.filter((row) => Number.isFinite(row.return_pct)).sort((a, b) => b.return_pct - a.return_pct);
  }, [q.data, win]);

  const maxAbs = useMemo(
    () => rows.reduce((m, r) => Math.max(m, Math.abs(r.return_pct)), 0),
    [rows]
  );

  const classesPresent = useMemo(
    () => [...new Set(rows.map((row) => row.asset_class))].sort((a, b) => (CLASS_ORDER.indexOf(a) === -1 ? CLASS_ORDER.length : CLASS_ORDER.indexOf(a)) - (CLASS_ORDER.indexOf(b) === -1 ? CLASS_ORDER.length : CLASS_ORDER.indexOf(b))),
    [rows]
  );

  return (
    <div className="flex flex-col h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <div className="px-4 sm:px-6 pt-4 pb-3 flex items-center gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-5 w-5 text-[var(--accent-strong)]" />
          <h1 className="text-[15px] font-semibold">Returns Leaderboard</h1>
          <span className="text-[11px] text-[var(--fg-faint)]">
            Cross-asset returns in USD{q.data?.as_of ? ` · ${q.data.as_of}` : ""}
          </span>
        </div>
        <div className="ml-auto">
          <SegmentedControl segments={WINDOWS} value={win} onChange={setWin} />
        </div>
      </div>

      {q.data && <div className="px-4 pb-3 sm:px-6"><SourceDateNotice source={q.data.as_of} selectedRun={date} label="Cross-asset returns" /><p className="mt-2 text-[11px] leading-relaxed text-[var(--fg-muted)]">Returns use the stored market proxies. An ETF proxy can differ from its underlying asset or spot index.</p></div>}

      {/* Legend */}
      {classesPresent.length > 0 && (
        <div className="px-4 sm:px-6 pb-2 flex flex-wrap gap-x-4 gap-y-1">
          {classesPresent.map((c) => (
            <span key={c} className="inline-flex items-center gap-1.5 text-[11px] text-[var(--fg-muted)]">
              <span className="h-2.5 w-2.5 rounded-[2px]" style={{ backgroundColor: classColor(c) }} />
              {c}
            </span>
          ))}
        </div>
      )}

      <div className="flex-1 overflow-auto scrollbar-thin px-4 sm:px-6 pb-6">

        {q.isLoading ? (
          <TableSkeleton rows={12} cols={2} />
        ) : q.error ? (
          <ErrorState message={String(q.error)} onRetry={() => q.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState
            title={`No ${win} returns in this session`}
            hint="Try another return window or saved session. Unavailable values are omitted rather than shown as zero."
            icon={TrendingUp}
          />
        ) : (
          <div className="space-y-0.5">
            {rows.map((r) => (
              <Bar key={r.ticker} row={r} maxAbs={maxAbs} />
            ))}
          </div>
        )}
        <TreasuryCurve date={date} />
      </div>
    </div>
  );
}
