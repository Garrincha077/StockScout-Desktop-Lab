"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Radar, Activity, ListFilter, Gauge } from "lucide-react";
import { api } from "@/lib/api";
import { MobileListControls } from "./MobileListControls";
import type { CandidateRow } from "@/lib/types";
import { fmtDollarVol, fmtPct, fmtPrice, fmtScore, METRIC_TOOLTIPS, setupLabel, setupTooltip } from "@/lib/format";
import { Badge, actionabilityVariant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { DataTable, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor, scoreHeatStyle } from "./table/cells";
import { KpiCard } from "./ui/Card";
import { KpiSkeleton, TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { Dropdown, type DropdownOption } from "./ui/Dropdown";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { saveReviewQueue } from "@/lib/personalReview";
import { hasAnyPhase, uniquePhases } from "@/lib/viewDataQuality";
import { displayRunLabel } from "@/lib/runs";

type PhaseFilter =
  | "focus"
  | "breakout_ready"
  | "launching"
  | "compression"
  | "drying_up"
  | "transitioning"
  | "tightening"
  | "accumulating"
  | "early_base"
  | "dead_base"
  | "early_ignition"
  | "stack_thrust"
  | "extended_leader"
  | "watch_squeeze"
  | "thrusting"
  | "trendline_breakout"
  | "confirmed"
  | "extended"
  | "all";

type Preset = "institutional" | "long_base" | "rwb_squeeze" | "tight_dryup" | "transition" | "all";

const PHASE_LABELS: Record<string, string> = {
  breakout_ready: "Breakout Ready",
  launching: "Launching",
  compression: "Compression",
  drying_up: "Drying Up",
  transitioning: "Transitioning",
  tightening: "Tightening",
  accumulating: "Accumulating",
  early_base: "Early Base",
  dead_base: "Dead Base",
  early_ignition: "Early Ignition",
  stack_thrust: "Stack Thrust",
  extended_leader: "Extended Leader",
  watch_squeeze: "RWB Watch",
  thrusting: "RWB Thrust",
  trendline_breakout: "Trendline",
  confirmed: "Confirmed",
  extended: "Extended",
};

const PHASE_TOOLTIPS: Record<string, string> = {
  focus: "Best accumulation/launch candidates: true edge phases, Focus List names, or high-footprint bases.",
  stack_thrust: "Release-grade edge: EMA stack/coil resolved upward with high-volume thrust.",
  early_ignition: "Explosive watch: promising ignition from compression, but still low-sample.",
  extended_leader: "Strong leader evidence, but usually too late for a fresh entry.",
  thrusting: "Explosive watch: high-volume RWB thrust, still calibration-watch until sample grows.",
  trendline_breakout: "RWB thrust plus weekly resistance/trendline break.",
  confirmed: "RWB thrust with follow-through or close near recent highs.",
  accumulating: "Long base or accumulation base with repeated demand and support behavior.",
  launching: "Long base resolving upward from demand footprints and quiet pullbacks.",
  breakout_ready: "Accumulation base is tight, near pivot, and ready for confirmation.",
  extended: "The setup is already extended above the EMA/base area. Treat as leader-watch, not fresh buy now.",
};

function hasLongBaseFootprint(row: CandidateRow) {
  return (
    (row.demand_spike_count ?? 0) >= 2
    && (row.low_volume_pullback_count ?? 0) >= 2
    && row.support_hold_after_demand === true
  );
}

function isEdgePhase(row: CandidateRow) {
  return (
    row.ema_stack_phase === "stack_thrust"
    || ["trendline_breakout", "confirmed"].includes(row.rwb_squeeze_phase ?? "")
    || row.accumulation_phase === "breakout_ready"
    || row.long_base_phase === "launching"
    || (row.long_base_phase === "accumulating" && hasLongBaseFootprint(row))
  );
}

function isExplosiveWatch(row: CandidateRow) {
  return row.ema_stack_phase === "early_ignition" || row.rwb_squeeze_phase === "thrusting";
}

function isExtendedLeader(row: CandidateRow) {
  return row.ema_stack_phase === "extended_leader" || row.long_base_phase === "extended" || row.rwb_squeeze_phase === "extended";
}

function isAccumulationFocus(row: CandidateRow, focusTickers: Set<string>) {
  return (
    focusTickers.has(row.ticker.toUpperCase())
    || isEdgePhase(row)
    || isExplosiveWatch(row)
    || (row.accumulation_score ?? 0) >= 70
    || ((row.long_base_score ?? 0) >= 70 && !isExtendedLeader(row))
  );
}

export function AccumulationView({ date }: { date: string }) {
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const q = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  const focusQ = useQuery({ queryKey: ["focus", date], queryFn: () => api.focus(date), retry: false });
  const [phase, setPhase] = usePersistentState<PhaseFilter>(`scout:view:${date}:accumulation:phase`, "focus");
  const [preset, setPreset] = usePersistentState<Preset>(`scout:view:${date}:accumulation:preset`, "institutional");
  const [minFootprint, setMinFootprint] = usePersistentState<string>(`scout:view:${date}:accumulation:minFootprint`, "50");

  const rows = useMemo(() => q.data ?? [], [q.data]);
  const focusTickers = useMemo(
    () => new Set((focusQ.data ?? []).map((r) => r.ticker.toUpperCase())),
    [focusQ.data]
  );

  const accumulationRows = useMemo(
    () => rows.filter((r) =>
      (r.accumulation_score ?? 0) > 0
      || (r.long_base_score ?? 0) > 0
      || (r.rwb_squeeze_score ?? 0) > 0
      || (r.ema_stack_launch_score ?? 0) > 0
      || r.primary_setup === "accumulation_base"
      || r.primary_setup === "long_base_launch"
      || r.primary_setup === "rwb_squeeze_thrust"
      || r.primary_setup === "ema_stack_launch"
    ),
    [rows]
  );

  const counts = useMemo(() => {
    const out: Record<PhaseFilter, number> = {
      focus: 0,
      breakout_ready: 0,
      launching: 0,
      compression: 0,
      drying_up: 0,
      transitioning: 0,
      tightening: 0,
      accumulating: 0,
      early_base: 0,
      dead_base: 0,
      early_ignition: 0,
      stack_thrust: 0,
      extended_leader: 0,
      watch_squeeze: 0,
      thrusting: 0,
      trendline_breakout: 0,
      confirmed: 0,
      extended: 0,
      all: accumulationRows.length,
    };
    for (const r of accumulationRows) {
      for (const p of uniquePhases(r.accumulation_phase, r.long_base_phase, r.rwb_squeeze_phase, r.ema_stack_phase)) {
        if (p in out) out[p as PhaseFilter] += 1;
      }
      if (isAccumulationFocus(r, focusTickers)) out.focus += 1;
    }
    return out;
  }, [accumulationRows, focusTickers]);
  const transitionCount = accumulationRows.filter((row) => hasAnyPhase([row.accumulation_phase, row.long_base_phase, row.rwb_squeeze_phase, row.ema_stack_phase], ["transitioning", "breakout_ready", "thrusting", "trendline_breakout", "confirmed"])).length;
  const clearFilters = () => { setPhase("all"); setPreset("all"); setMinFootprint("0"); };

  const filtered = useMemo(() => {
    let out = accumulationRows;
    if (phase === "focus") {
      out = out.filter((r) => isAccumulationFocus(r, focusTickers));
    } else if (phase !== "all") {
      out = out.filter((r) => r.accumulation_phase === phase || r.long_base_phase === phase || r.rwb_squeeze_phase === phase || r.ema_stack_phase === phase);
    }
    if (preset === "institutional") {
      out = out.filter((r) =>
        ((r.support_volume_events ?? 0) >= 2 && (r.institutional_footprint_score ?? 0) >= 50)
        || isEdgePhase(r)
        || isExplosiveWatch(r)
      );
    } else if (preset === "long_base") {
      out = out.filter((r) => (r.long_base_score ?? 0) > 0);
    } else if (preset === "rwb_squeeze") {
      out = out.filter((r) => (r.rwb_squeeze_score ?? 0) > 0);
    } else if (preset === "tight_dryup") {
      out = out.filter((r) => r.dryup_after_accumulation || r.dryup_near_pivot || ((r.sma_compression_pct ?? 99) <= 8 && (r.institutional_footprint_score ?? 0) >= 45));
    } else if (preset === "transition") {
      out = out.filter((r) =>
        r.accumulation_phase === "transitioning"
        || r.accumulation_phase === "breakout_ready"
        || r.long_base_phase === "launching"
        || r.long_base_phase === "compression"
        || ["early_ignition", "stack_thrust"].includes(r.ema_stack_phase ?? "")
        || ["thrusting", "trendline_breakout", "confirmed"].includes(r.rwb_squeeze_phase ?? "")
      );
    }
    const min = Number(minFootprint);
    if (Number.isFinite(min) && min > 0) {
      out = out.filter((r) => {
        const scoreForMin = preset === "long_base"
          ? r.long_base_score
          : preset === "rwb_squeeze"
            ? r.rwb_squeeze_score
            : Math.max(
              r.institutional_footprint_score ?? 0,
              r.accumulation_score ?? 0,
              r.long_base_score ?? 0,
              r.rwb_squeeze_score ?? 0,
              r.ema_stack_launch_score ?? 0
            );
        return (scoreForMin ?? 0) >= min;
      });
    }
    return out.slice().sort((a, b) => (b.focus_score ?? b.score ?? 0) - (a.focus_score ?? a.score ?? 0));
  }, [accumulationRows, focusTickers, minFootprint, phase, preset]);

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
        accessorKey: "accumulation_phase",
        header: "Phase",
        cell: ({ getValue, row }) => {
          const p = (row.original.ema_stack_phase as string | null) ?? (row.original.rwb_squeeze_phase as string | null) ?? (row.original.long_base_phase as string | null) ?? (getValue() as string | null) ?? "early_base";
          const variant = isEdgePhase(row.original) ? "green" : isExplosiveWatch(row.original) ? "yellow" : isExtendedLeader(row.original) ? "red" : "neutral";
          return <Badge variant={variant} title={PHASE_TOOLTIPS[p]}>{PHASE_LABELS[p] ?? p.replace(/_/g, " ")}</Badge>;
        },
      },
      {
        accessorKey: "accumulation_score",
        header: "Accum",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="inline-block rounded px-1.5 py-0.5 font-semibold tnum" style={scoreHeatStyle(v ?? 0)}>{fmtScore(v)}</span>;
        },
      },
      {
        accessorKey: "institutional_footprint_score",
        header: "Footprint",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => fmtScore(getValue() as number | null),
      },
      { accessorKey: "base_quality_score", header: "Base", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "long_base_score", header: () => <span title={METRIC_TOOLTIPS.long_base}>Long base</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "rwb_squeeze_score", header: () => <span title={METRIC_TOOLTIPS.rwb_squeeze}>RWB</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "weekly_rwb_band_width_pct", header: "RWB width", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { accessorKey: "demand_spike_count", header: "Demand", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      { accessorKey: "low_volume_pullback_count", header: "Quiet PB", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      { accessorKey: "sma_compression_pct", header: "SMA comp", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { accessorKey: "support_volume_events", header: "Vol events", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="tnum">{(getValue() as number | null) ?? "-"}</span> },
      {
        accessorKey: "dryup_after_accumulation",
        header: "Dry-up",
        enableSorting: false,
        cell: ({ getValue }) => getValue() ? <Badge variant="green">Yes</Badge> : <span className="text-[var(--fg-faint)]">-</span>,
      },
      {
        accessorKey: "dryup_near_pivot",
        header: "Pivot dry",
        enableSorting: false,
        cell: ({ getValue }) => getValue() ? <Badge variant="green">Yes</Badge> : <span className="text-[var(--fg-faint)]">-</span>,
      },
      {
        accessorKey: "up_down_vol_ratio_50d",
        header: "U/D",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span style={{ color: v != null && v >= 1.2 ? "var(--green)" : undefined }}>{v != null ? v.toFixed(2) : "-"}</span>;
        },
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
      { accessorKey: "avg_dollar_volume_50d", header: "$Vol", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="text-[var(--fg-muted)]">{fmtDollarVol(getValue() as number | null)}</span> },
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

  const segments: Segment<PhaseFilter>[] = [
    { id: "focus", label: "Focus", count: counts.focus, tone: "accent", title: PHASE_TOOLTIPS.focus },
    { id: "breakout_ready", label: "Ready", count: counts.breakout_ready, tone: "green", title: PHASE_TOOLTIPS.breakout_ready },
    { id: "stack_thrust", label: "Stack Thrust", count: counts.stack_thrust, tone: "green", title: PHASE_TOOLTIPS.stack_thrust },
    { id: "early_ignition", label: "Ignition", count: counts.early_ignition, tone: "yellow", title: PHASE_TOOLTIPS.early_ignition },
    { id: "launching", label: "Long Base", count: counts.launching, tone: "green", title: PHASE_TOOLTIPS.launching },
    { id: "thrusting", label: "RWB Thrust", count: counts.thrusting, tone: "yellow", title: PHASE_TOOLTIPS.thrusting },
    { id: "transitioning", label: "Transition", count: counts.transitioning, tone: "accent" },
    { id: "watch_squeeze", label: "RWB Watch", count: counts.watch_squeeze },
    { id: "compression", label: "Compress", count: counts.compression },
    { id: "drying_up", label: "Dry-up", count: counts.drying_up },
    { id: "tightening", label: "Tight", count: counts.tightening },
    { id: "accumulating", label: "Accum", count: counts.accumulating, title: PHASE_TOOLTIPS.accumulating },
    { id: "extended", label: "Too Late", count: counts.extended, tone: "red", title: PHASE_TOOLTIPS.extended },
    { id: "extended_leader", label: "Extended", count: counts.extended_leader, tone: "red", title: PHASE_TOOLTIPS.extended_leader },
    { id: "all", label: "All", count: counts.all },
  ];

  const presetOptions: DropdownOption<Preset>[] = [
    { value: "institutional", label: "Institutional Accumulation Base" },
    { value: "long_base", label: "Long Base Launch", title: METRIC_TOOLTIPS.long_base },
    { value: "rwb_squeeze", label: "RWB Squeeze Thrust", title: METRIC_TOOLTIPS.rwb_squeeze },
    { value: "tight_dryup", label: "Tight + dry-up" },
    { value: "transition", label: "Stage 1 -> 2" },
    { value: "all", label: "All accumulation" },
  ];
  const footprintOptions: DropdownOption<string>[] = [
    { value: "50", label: "Setup score >= 50" },
    { value: "70", label: "Setup score >= 70" },
    { value: "0", label: "Any setup score" },
  ];

  return (
    <div className="flex flex-col overflow-hidden md:overflow-auto h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="Accumulation Desk" count={filtered.length} summary={presetOptions.find((option) => option.value === preset)?.label} activeCount={Number(phase !== "all") + Number(preset !== "all") + Number(minFootprint !== "0")} controls={<>
      <div className="px-4 sm:px-6 pt-4">
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <h1 className="text-lg font-semibold tracking-tight">Accumulation Desk</h1>
          <span className="text-xs font-mono text-[var(--fg-faint)]">{displayRunLabel(date)}</span>
        </div>
        {q.isLoading ? (
          <KpiSkeleton count={4} />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <KpiCard label="Accum bases" value={accumulationRows.length} icon={Radar} tone="accent" />
            <KpiCard label="Focus" value={counts.focus} icon={Gauge} tone="green" />
            <KpiCard label="Transitions" value={transitionCount} sub="Unique stocks" icon={Activity} tone="accent" />
            <KpiCard label="Shown" value={filtered.length} icon={ListFilter} />
          </div>
        )}
      </div>

      <div className="px-4 sm:px-6 py-3 flex items-center gap-3 flex-wrap">
        <SegmentedControl segments={segments} value={phase} onChange={setPhase} />
        <Dropdown value={preset} options={presetOptions} onChange={setPreset} />
        <Dropdown value={minFootprint} options={footprintOptions} onChange={setMinFootprint} />
        <button type="button" onClick={clearFilters} className="min-h-9 px-2 text-xs text-[var(--fg-muted)] underline">Clear filters</button>
        <span className="ml-auto text-[11px] text-[var(--fg-faint)]" title={METRIC_TOOLTIPS.footprint}>
          NOK-style demand footprints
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
          chartGrid={{ date, scope: "accumulation" }}
          data={filtered}
          columns={columns}
          initialSort={[{ id: "accumulation_score", desc: true }]}
          enableSmartSort
          storageKey={`accumulation:${date}`}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          rowClassName={(r) => ((r.accumulation_score ?? 0) >= 70 || (r.rwb_squeeze_score ?? 0) >= 70 ? "row-best" : undefined)}
          emptyState={<EmptyState title="No accumulation bases here" hint="Lower the setup score or switch presets." action={<button type="button" onClick={clearFilters} className="min-h-11 px-3 text-xs text-[var(--accent-strong)] underline">Clear filters</button>} />}
        />
      )}
      </div>
      </MobileListControls>
    </div>
  );
}
