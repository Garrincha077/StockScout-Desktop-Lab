"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Activity, BellRing, ListFilter, Radar } from "lucide-react";
import { api } from "@/lib/api";
import { MobileListControls } from "./MobileListControls";
import type { CandidateRow } from "@/lib/types";
import { fmtPrice, fmtScore, METRIC_TOOLTIPS, setupLabel, setupTooltip } from "@/lib/format";
import { Badge, actionabilityVariant, type Variant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { DataTable, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor, scoreHeatStyle } from "./table/cells";
import { KpiCard } from "./ui/Card";
import { KpiSkeleton, TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { saveReviewQueue } from "@/lib/personalReview";
import { displayRunLabel } from "@/lib/runs";

type CrashFilter = "all" | "tier1" | "tier2" | "tier3" | "watch";

const ALERT_LABELS: Record<string, string> = {
  tier1_trendline_breakout: "Tier 1",
  tier2_daily_rvol_headsup: "Tier 2",
  tier3_low_volume_pullback: "Tier 3",
  watch: "Watch",
};

const PHASE_LABELS: Record<string, string> = {
  trendline_breakout: "Trendline",
  daily_rvol_headsup: "Daily RVOL",
  low_volume_pullback: "Low Pullback",
  drying_up: "Drying Up",
  weekly_rvol_accumulation: "Weekly RVOL",
  forming: "Forming",
  early_base: "Early Base",
};

function alertRank(row: CandidateRow) {
  if (row.special_alert_level === "tier1_trendline_breakout") return 3;
  if (row.special_alert_level === "tier2_daily_rvol_headsup") return 2;
  if (row.special_alert_level === "tier3_low_volume_pullback") return 1;
  return 0;
}

function alertVariant(level: string | null | undefined): Variant {
  if (level === "tier1_trendline_breakout") return "green";
  if (level === "tier2_daily_rvol_headsup") return "yellow";
  if (level === "tier3_low_volume_pullback") return "accent";
  return "neutral";
}

function alertLabel(level: string | null | undefined) {
  return ALERT_LABELS[level ?? ""] ?? "Watch";
}

function fmtAbsPct(v: number | null | undefined) {
  return v == null || !isFinite(v) ? "-" : `${v.toFixed(1)}%`;
}

function fmtMult(v: number | null | undefined) {
  return v == null || !isFinite(v) ? "-" : `${v.toFixed(2)}x`;
}

function attempts(row: CandidateRow) {
  return Math.max(row.resistance_attempt_count ?? 0, row.trendline_attempt_count ?? 0);
}

export function CrashBasesView({ date }: { date: string }) {
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const q = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  const [filter, setFilter] = usePersistentState<CrashFilter>(`scout:view:${date}:crash-bases:filter`, "all");

  const crashRows = useMemo(
    () => (q.data ?? []).filter((r) => (r.crash_base_score ?? 0) > 0 || r.primary_setup === "crash_base_stage1"),
    [q.data]
  );

  const counts = useMemo(() => {
    const out: Record<CrashFilter, number> = { all: crashRows.length, tier1: 0, tier2: 0, tier3: 0, watch: 0 };
    for (const r of crashRows) {
      if (r.special_alert_level === "tier1_trendline_breakout") out.tier1 += 1;
      else if (r.special_alert_level === "tier2_daily_rvol_headsup") out.tier2 += 1;
      else if (r.special_alert_level === "tier3_low_volume_pullback") out.tier3 += 1;
      else out.watch += 1;
    }
    return out;
  }, [crashRows]);

  const filtered = useMemo(() => {
    let out = crashRows;
    if (filter === "tier1") out = out.filter((r) => r.special_alert_level === "tier1_trendline_breakout");
    else if (filter === "tier2") out = out.filter((r) => r.special_alert_level === "tier2_daily_rvol_headsup");
    else if (filter === "tier3") out = out.filter((r) => r.special_alert_level === "tier3_low_volume_pullback");
    else if (filter === "watch") out = out.filter((r) => !["tier1_trendline_breakout", "tier2_daily_rvol_headsup", "tier3_low_volume_pullback"].includes(r.special_alert_level ?? ""));
    return out.slice().sort((a, b) =>
      alertRank(b) - alertRank(a)
      || (b.crash_base_score ?? 0) - (a.crash_base_score ?? 0)
      || attempts(b) - attempts(a)
      || (b.base_age_weeks ?? 0) - (a.base_age_weeks ?? 0)
    );
  }, [crashRows, filter]);

  const columns = useMemo<ColumnDef<CandidateRow, unknown>[]>(
    () => [
      {
        accessorKey: "ticker",
        header: "Ticker",
        meta: { pin: true } as ScoutColumnMeta,
        cell: ({ row, table }) => {
          const r = row.original;
          return (
            <div className="flex items-center gap-2">
              <WatchStar ticker={r.ticker} />
              <Link prefetch={false}
                href={buildDetailHref(date, r.ticker, returnHref)}
                onClick={(e) => { e.stopPropagation(); saveReviewQueue(date, returnHref, table.getRowModel().rows.map((entry) => entry.original.ticker)); }}
                className="font-mono font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)]"
              >
                {r.ticker}
              </Link>
              <SignalBadges row={r} compact max={2} />
            </div>
          );
        },
      },
      {
        accessorKey: "special_alert_level",
        header: "Alert",
        cell: ({ getValue }) => {
          const level = getValue() as string | null;
          return <Badge variant={alertVariant(level)}>{alertLabel(level)}</Badge>;
        },
      },
      {
        accessorKey: "crash_base_phase",
        header: "Phase",
        cell: ({ getValue }) => {
          const phase = (getValue() as string | null) ?? "forming";
          return <span className="font-medium">{PHASE_LABELS[phase] ?? phase.replace(/_/g, " ")}</span>;
        },
      },
      {
        accessorKey: "crash_base_score",
        header: () => <span title={METRIC_TOOLTIPS.crash_base}>Score</span>,
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="inline-block rounded px-1.5 py-0.5 font-semibold tnum" style={scoreHeatStyle(v ?? 0)}>{fmtScore(v)}</span>;
        },
      },
      { accessorKey: "drawdown_5y_pct", header: "DD 5y", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtAbsPct(getValue() as number | null) },
      { accessorKey: "base_age_weeks", header: "Base w", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      { accessorKey: "resistance_attempt_count", header: "Res tries", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      { accessorKey: "trendline_attempt_count", header: "TL tries", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      {
        accessorKey: "trendline_breakout_5y",
        header: "5y TL",
        enableSorting: false,
        cell: ({ getValue }) => getValue() ? <Badge variant="green">Break</Badge> : <span className="text-[var(--fg-faint)]">-</span>,
      },
      { accessorKey: "weekly_breakout_rvol", header: "W RVOL", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtMult(getValue() as number | null) },
      {
        accessorKey: "daily_rvol_headsup",
        header: "Daily",
        enableSorting: false,
        cell: ({ getValue }) => getValue() ? <Badge variant="yellow">RVOL</Badge> : <span className="text-[var(--fg-faint)]">-</span>,
      },
      {
        accessorKey: "rs_rating",
        header: "RS",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="font-semibold" style={{ color: rsRatingColor(v) }}>{v != null ? Math.round(v) : "-"}</span>;
        },
      },
      { accessorKey: "price", header: "Price", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPrice(getValue() as number | null) },
      {
        accessorKey: "primary_setup",
        header: "Setup",
        cell: ({ getValue }) => {
          const setup = getValue() as string | null;
          return <span className="text-[var(--fg-muted)]" title={setupTooltip(setup)}>{setupLabel(setup)}</span>;
        },
      },
      {
        id: "status",
        header: "Status",
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex items-center gap-1.5">
            <Badge variant={actionabilityVariant(row.original.actionability)}>{row.original.actionability.replace(/_/g, " ")}</Badge>
            <TradeStatusBadge tradePlan={row.original.trade_plan} compact />
          </div>
        ),
      },
    ],
    [date, returnHref]
  );

  const segments: Segment<CrashFilter>[] = [
    { id: "all", label: "All", count: counts.all },
    { id: "tier1", label: "Tier 1", count: counts.tier1, tone: "green" },
    { id: "tier2", label: "Tier 2", count: counts.tier2, tone: "yellow" },
    { id: "tier3", label: "Tier 3", count: counts.tier3, tone: "accent" },
    { id: "watch", label: "Watch", count: counts.watch },
  ];

  return (
    <div className="flex flex-col overflow-hidden md:overflow-auto h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="Crash Bases" count={filtered.length} summary={segments.find((segment) => segment.id === filter)?.label} activeCount={Number(filter !== "all")} controls={<>
      <div className="px-4 sm:px-6 pt-4">
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <h1 className="text-lg font-semibold tracking-tight">Crash Bases</h1>
          <span className="text-xs font-mono text-[var(--fg-faint)]">{displayRunLabel(date)}</span>
        </div>
        {q.isLoading ? (
          <KpiSkeleton count={4} />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <KpiCard label="Crash bases" value={crashRows.length} icon={Radar} tone="accent" />
            <KpiCard label="Tier 1" value={counts.tier1} icon={BellRing} tone="green" />
            <KpiCard label="Tier 2" value={counts.tier2} icon={Activity} tone="yellow" />
            <KpiCard label="Shown" value={filtered.length} icon={ListFilter} />
          </div>
        )}
      </div>

      <div className="px-4 sm:px-6 py-3 flex items-center gap-3 flex-wrap">
        <SegmentedControl segments={segments} value={filter} onChange={setFilter} />
        {filter !== "all" && <button type="button" onClick={() => setFilter("all")} className="min-h-9 px-2 text-xs text-[var(--fg-muted)] underline">Clear filter</button>}
        <span className="ml-auto text-[11px] text-[var(--fg-faint)]" title={METRIC_TOOLTIPS.crash_base}>
          Stage 1 after crash
        </span>
      </div>

      </>}>
      <div className="flex min-h-0 md:min-h-[320px] flex-1 flex-col">
      {q.isLoading ? (
        <TableSkeleton rows={12} cols={10} />
      ) : q.error ? (
        <ErrorState message={String(q.error)} onRetry={() => q.refetch()} />
      ) : (
        <DataTable<CandidateRow>
          chartGrid={{ date, scope: "crash-bases" }}
          data={filtered}
          columns={columns}
          initialSort={[{ id: "crash_base_score", desc: true }]}
          enableSmartSort
          storageKey={`crash-bases:${date}`}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          rowClassName={(r) => (alertRank(r) >= 2 || (r.crash_base_score ?? 0) >= 70 ? "row-best" : undefined)}
          emptyState={<EmptyState title="No crash bases here" hint="This saved session has no candidates matching the selected tier." action={filter !== "all" ? <button type="button" onClick={() => setFilter("all")} className="min-h-11 px-3 text-xs text-[var(--accent-strong)] underline">Show all crash bases</button> : undefined} />}
        />
      )}
      </div>
      </MobileListControls>
    </div>
  );
}
