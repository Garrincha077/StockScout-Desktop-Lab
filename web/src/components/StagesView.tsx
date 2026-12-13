"use client";

import { useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowDown, ArrowLeftRight, ArrowUp } from "lucide-react";
import { api } from "@/lib/api";
import { MobileListControls } from "./MobileListControls";
import { StageMethodControl, useStageMethod } from "./StageMethodControl";
import { ComparisonStocks } from "./ComparisonStocks";
import { StageBreadthOverview, type StageSelection } from "./StageBreadthOverview";
import type { StageNumber, StageRow } from "@/lib/types";
import { fmtDollarVol, fmtPct, fmtPrice, fmtScore, METRIC_TOOLTIPS } from "@/lib/format";
import { DataTable, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor } from "./table/cells";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { cn } from "@/lib/ui";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { saveReviewQueue } from "@/lib/personalReview";

type StageFilter = "all" | "1" | "2" | "3" | "4" | "stage1_base" | "secular_recovery" | "stage2_confirmed" | "stage3_distribution" | "stage4_breakdown" | "stage4_weak_rally";

const STAGE_META: Record<number, { label: string; color: string; bg: string }> = {
  1: { label: "1 · Basing", color: "var(--accent-strong)", bg: "var(--blue-bg)" },
  2: { label: "2 · Advancing", color: "var(--green)", bg: "var(--green-bg)" },
  3: { label: "3 · Topping", color: "var(--yellow)", bg: "var(--yellow-bg)" },
  4: { label: "4 · Declining", color: "var(--red)", bg: "var(--red-bg)" },
};

const isStage2Confirmed = (row: StageRow) =>
  row.substage === "2A_confirmed_breakout"
  || (row.substage === "2A_fresh_breakout" && row.volume_confirms === true);

const isStage2Fresh = (row: StageRow) =>
  row.substage === "2A_fresh_breakout"
  || row.substage === "2A_confirmed_breakout"
  || row.substage === "2A_unconfirmed_breakout";

const isStage1Base = (row: StageRow) =>
  row.stage === 1
  && (
    row.stage_range_state === "inside_range"
    || ["1B", "1B_mature_base", "1C_pre_breakout"].includes(row.substage ?? "")
  );

const isSecularRecovery = (row: StageRow) =>
  row.stage === 1
  && row.substage === "1C_pre_breakout"
  && row.stage_origin === "from_decline"
  && row.long_term_context === "secular_recovery";

const isStage3Distribution = (row: StageRow) =>
  row.stage === 3
  && (
    row.stage_range_state === "inside_range"
    || ["3_distribution", "3A_early_distribution", "3B_confirmed_distribution"].includes(row.substage ?? "")
  );

const isStage4Breakdown = (row: StageRow) =>
  row.substage === "4A_breakdown" || row.substage === "4A_fresh_breakdown";

const biasLabel = (row: StageRow) => {
  if (row.stage === 2 && isStage2Confirmed(row)) return "Long Trigger";
  if (row.stage === 2 && isStage2Fresh(row)) return "Long Watch";
  if (row.stage === 2) return "Long";
  if (row.stage === 1 && row.stage_trade_bias === "long") return "Long Watch";
  if (row.stage === 4 && isStage4Breakdown(row)) return "Short Trigger";
  if (row.stage === 4 && row.substage === "4C_weak_rally") return "Short Rally";
  if (row.stage_trade_bias === "short") return "Short Watch";
  if (row.stage_trade_bias === "avoid") return "Avoid";
  return "Neutral";
};

const biasClass = (bias: string) =>
  bias.startsWith("Long")
    ? "text-[var(--green)] border-[var(--green)]/35 bg-[var(--green-bg)]"
    : bias.startsWith("Short")
      ? "text-[var(--red)] border-[var(--red)]/35 bg-[var(--red-bg)]"
      : bias === "Avoid"
        ? "text-[var(--yellow)] border-[var(--yellow)]/35 bg-[var(--yellow-bg)]"
        : "text-[var(--fg-muted)] border-[var(--border)]";

export function StagesView({ date }: { date: string }) {
  const params = useSearchParams();
  const pathname = usePathname();
  const { method, select } = useStageMethod();
  const stocks = params.get("view") === "stocks";
  const sector = params.get("sector") ?? undefined;
  const stageParam = params.get("stage") ?? "";
  const stage = /^[1-4]$/.test(stageParam) ? Number(stageParam) as StageNumber : undefined;
  const origin = params.get("origin");
  const disagreements = params.get("compare") === "s2";
  function openStocks(selection: StageSelection) {
    const next = new URLSearchParams({ view: "stocks", method });
    if (selection.sector !== undefined) {
      next.set("sector", selection.sector);
      next.set("origin", selection.sector);
      window.history.replaceState(null, "", pathname + "?" + new URLSearchParams({origin: selection.sector, method}));
    }
    if (selection.stage) next.set("stage", String(selection.stage));
    window.history.pushState(null, "", pathname + "?" + next);
  }
  function overview() {
    window.history.pushState(null, "", pathname + "?" + new URLSearchParams(origin !== null ? {origin, method} : {method}));
  }
  return <div className="flex min-h-0 flex-col h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
    <div className="shrink-0 flex flex-wrap items-center justify-between gap-1 px-3 py-2 border-b border-[var(--border)]">
      <StageMethodControl method={method} select={select} />
      <SegmentedControl segments={[{ id: "overview", label: "Pregled" }, { id: "stocks", label: "Dionice" }]}
        value={stocks ? "stocks" : "overview"} onChange={id => id === "overview" ? overview() : openStocks({})} />
    </div>
    {stocks && (disagreements || method !== "stockscout") ? <ComparisonStocks disagreements={disagreements} key={[date, method, sector, stage, disagreements].join(":")} date={date} method={method} sector={sector} stage={stage} clear={() => openStocks({})} />
      : stocks ? <StageStocks key={date + ":" + (sector ?? "*") + ":" + (stage ?? "*")} date={date} sector={sector} stage={stage} clear={() => openStocks({})} />
      : <div className="min-h-0 flex-1 overflow-y-auto"><StageBreadthOverview key={method} method={method} date={date} origin={origin} open={openStocks} /></div>}
  </div>;
}

function StageStocks({ date, sector, stage, clear }: { date: string; sector?: string; stage?: StageNumber; clear: () => void }) {
  const scoped = sector !== undefined || stage !== undefined;
  const scopeName = [sector === undefined ? null : sector || "Nepoznat sektor", stage ? "S" + stage : null].filter(Boolean).join(" · ");
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const q = useQuery({ queryKey: ["stages", date], queryFn: () => api.stages(date), retry: false });
  const [filter, setFilter] = usePersistentState<StageFilter>(`scout:view:${date}:stages:filter`, "all");
  const [transitionsOnly, setTransitionsOnly] = usePersistentState<boolean>(`scout:view:${date}:stages:transitions`, false);

  const rows = useMemo(() => q.data ?? [], [q.data]);
  const counts = useMemo(() => {
    const c: Record<number, number> = { 1: 0, 2: 0, 3: 0, 4: 0 };
    for (const r of rows) if (r.stage in c) c[r.stage]++;
    return c;
  }, [rows]);

  const filtered = useMemo(() => {
    if (scoped) return rows.filter(row =>
      (sector === undefined || (row.sector?.trim() || "") === sector) && (stage === undefined || row.stage === stage));
    let out = rows;
    if (filter === "1" || filter === "2" || filter === "3" || filter === "4") out = out.filter((r) => r.stage === Number(filter));
    if (filter === "stage1_base") out = out.filter(isStage1Base);
    if (filter === "secular_recovery") out = out.filter(isSecularRecovery);
    if (filter === "stage2_confirmed") out = out.filter(isStage2Confirmed);
    if (filter === "stage3_distribution") out = out.filter(isStage3Distribution);
    if (filter === "stage4_breakdown") out = out.filter(isStage4Breakdown);
    if (filter === "stage4_weak_rally") out = out.filter((r) => r.substage === "4C_weak_rally");
    if (transitionsOnly) out = out.filter((r) => r.transition);
    return out;
  }, [rows, filter, transitionsOnly, scoped, sector, stage]);

  const columns = useMemo<ColumnDef<StageRow, unknown>[]>(
    () => [
      {
        accessorKey: "ticker",
        header: "Ticker",
        meta: { pin: true } as ScoutColumnMeta,
        cell: ({ row }) => {
          const r = row.original;
          return (
            <div className="flex items-center gap-2">
              <WatchStar ticker={r.ticker} />
              <span className="font-mono font-semibold text-[var(--fg)]">{r.ticker}</span>
              {r.transition && <ArrowLeftRight className="h-3.5 w-3.5 text-[var(--accent-strong)]" />}
            </div>
          );
        },
      },
      {
        accessorKey: "stage",
        header: "Stage",
        cell: ({ getValue }) => {
          const s = getValue() as number;
          const m = STAGE_META[s];
          return (
            <span
              className="inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium border"
              style={{ borderColor: `${m?.color}55`, background: m?.bg, color: m?.color }}
            >
              {m?.label ?? s}
            </span>
          );
        },
      },
      {
        id: "bias",
        accessorFn: (r) => biasLabel(r),
        header: "Bias",
        cell: ({ row }) => {
          const bias = biasLabel(row.original);
          const Icon = bias.startsWith("Long") ? ArrowUp : bias.startsWith("Short") ? ArrowDown : ArrowLeftRight;
          return (
            <span className={cn("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium border", biasClass(bias))} title={METRIC_TOOLTIPS.stage_trade_bias}>
              <Icon className="h-3 w-3" /> {bias}
            </span>
          );
        },
      },
      {
        accessorKey: "stage_quality_score",
        // Not "Quality". It is confidence in the classification, and sorting on
        // it descending surfaces the worse names in five of seven substages.
        header: "Stage fit",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="font-semibold" title={METRIC_TOOLTIPS.stage_quality}>{v != null ? Math.round(v) : "-"}</span>;
        },
      },
      {
        accessorKey: "secular_recovery_score",
        header: "Recovery",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue, row }) => {
          const v = getValue() as number | null;
          if (v == null) return <span className="text-[var(--fg-faint)]">-</span>;
          return (
            <span
              className={isSecularRecovery(row.original) ? "font-semibold text-[var(--accent-strong)]" : "text-[var(--fg-muted)]"}
              title="Long-term post-decline Stage 1 recovery score"
            >
              {fmtScore(v)}
            </span>
          );
        },
      },
      {
        accessorKey: "stage_range_state",
        header: "Range State",
        cell: ({ getValue }) => <span className="text-xs text-[var(--fg-muted)]" title={METRIC_TOOLTIPS.stage_range_state}>{String(getValue() || "-").replace(/_/g, " ")}</span>,
      },
      { accessorKey: "substage", header: "Sub", cell: ({ getValue }) => <span className="font-mono text-xs text-[var(--fg-muted)]">{(getValue() as string) || "-"}</span> },
      { accessorKey: "price", header: "Price", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPrice(getValue() as number) },
      {
        accessorKey: "rs_rating",
        header: "RS",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="font-semibold" style={{ color: rsRatingColor(v) }}>{v != null ? Math.round(v) : "—"}</span>;
        },
      },
      { accessorKey: "ext_pct", header: "vs 30w", meta: { align: "right", thClass: "" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number) },
      { accessorKey: "price_slope_pct", header: "10w", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { accessorKey: "range_pos", header: "Range", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => {
        const v = getValue() as number | null;
        return v != null ? `${Math.round(v * 100)}%` : "-";
      } },
      {
        id: "touches",
        accessorFn: (r) => (r.support_touches ?? 0) + (r.resistance_touches ?? 0),
        header: "Touches",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ row }) => {
          const s = row.original.support_touches ?? 0;
          const r = row.original.resistance_touches ?? 0;
          return <span className="text-[var(--fg-muted)]" title={METRIC_TOOLTIPS.stage_range_touches}>{s}/{r}</span>;
        },
      },
      {
        accessorKey: "range_age_weeks",
        header: "Age",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="text-[var(--fg-muted)]">{v ? `${v}w` : "-"}</span>;
        },
      },
      {
        accessorKey: "short_quality_score",
        header: "Short Q",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className={v != null && v >= 60 ? "font-semibold text-[var(--red)]" : "text-[var(--fg-muted)]"} title={METRIC_TOOLTIPS.stage_short_quality}>{v != null ? Math.round(v) : "-"}</span>;
        },
      },
      {
        accessorKey: "ma_direction",
        header: "30w",
        enableSorting: false,
        meta: { align: "center" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const d = getValue() as string | null;
          const arrow = d === "rising" ? "↑" : d === "falling" ? "↓" : "→";
          return <span className="text-[var(--fg-faint)]" title={`30w SMA ${d ?? ""}`}>{arrow}</span>;
        },
      },
      {
        accessorKey: "mansfield_rs",
        header: "Mansfield",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span style={{ color: v != null ? (v >= 0 ? "var(--green)" : "var(--red)") : undefined }}>{v != null ? v.toFixed(1) : "—"}</span>;
        },
      },
      { accessorKey: "dist_52w_high", header: "Δ52w", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number) },
      { accessorKey: "weeks_since_breakout", header: "Wks", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="text-[var(--fg-muted)]">{(getValue() as number) ?? "—"}</span> },
      {
        accessorKey: "confidence",
        header: "Conf",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="text-[var(--fg-muted)]">{v != null ? `${Math.round(v * 100)}%` : "—"}</span>;
        },
      },
      { accessorKey: "dollar_vol", header: "$Vol", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="text-[var(--fg-muted)]">{fmtDollarVol(getValue() as number)}</span> },
    ],
    []
  );

  const total = rows.length || 1;
  const countWhere = (pred: (row: StageRow) => boolean) => rows.filter(pred).length;
  const segments: Segment<StageFilter>[] = [
    { id: "all", label: "All", count: rows.length },
    { id: "1", label: "Basing", count: counts[1], tone: "accent" },
    { id: "2", label: "Advancing", count: counts[2], tone: "green" },
    { id: "3", label: "Topping", count: counts[3], tone: "yellow" },
    { id: "4", label: "Declining", count: counts[4], tone: "red" },
    { id: "stage1_base", label: "Stage 1 Base", count: countWhere(isStage1Base), tone: "accent", title: "Stage 1 range/base: support-resistance box after a decline." },
    { id: "secular_recovery", label: "Secular Recovery", count: countWhere(isSecularRecovery), tone: "accent", title: "Late Stage 1 bases after a major long-term decline, near potential Stage 2 transition." },
    { id: "stage2_confirmed", label: "Stage 2 Breakout", count: countWhere(isStage2Confirmed), tone: "green", title: "Confirmed Stage 2: resistance breakout with volume expansion." },
    { id: "stage3_distribution", label: "Stage 3 Dist.", count: countWhere(isStage3Distribution), tone: "yellow", title: "Stage 3 distribution range after an advance." },
    { id: "stage4_breakdown", label: "Stage 4 Break", count: countWhere(isStage4Breakdown), tone: "red", title: "Fresh support break; volume is useful but not required." },
    { id: "stage4_weak_rally", label: "Weak Rally", count: countWhere((r) => r.substage === "4C_weak_rally"), tone: "red", title: "Stage 4 rally into falling/flat 30W or broken support." },
  ];

  return (
    <div className="min-h-0 flex-1 flex flex-col overflow-hidden md:overflow-auto">
      {scoped && <div className="flex items-center justify-between gap-2 px-3 py-2 text-sm">
        <strong>{scopeName} · {filtered.length} dionica</strong><button type="button" className="underline" onClick={() => { setFilter("all"); setTransitionsOnly(false); clear(); }}>Sve dionice</button>
      </div>}
      <MobileListControls title={scoped ? scopeName : "Stages"} count={filtered.length} summary={scoped ? undefined : segments.find((segment) => segment.id === filter)?.label} activeCount={scoped ? 0 : Number(filter !== "all") + Number(transitionsOnly)} controls={scoped ? null : <>
      {/* Distribution bar */}
      <div className="px-4 sm:px-6 pt-4 grid grid-cols-2 md:grid-cols-4 gap-3">
        {[1, 2, 3, 4].map((s) => {
          const m = STAGE_META[s];
          const n = counts[s] ?? 0;
          const pct = ((n / total) * 100).toFixed(0);
          return (
            <div key={s} className="rounded-[var(--radius-lg)] border px-4 py-3" style={{ borderColor: `${m.color}40`, background: m.bg }}>
              <div className="text-[10.5px] uppercase tracking-wider font-semibold" style={{ color: m.color }}>{m.label}</div>
              <div className="text-lg font-semibold tnum" style={{ color: m.color }}>
                {n} <span className="text-[11px] opacity-70">· {pct}%</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Filters */}
      <div className="px-4 sm:px-6 py-3 flex items-center gap-3 flex-wrap">
        <SegmentedControl segments={segments} value={filter} onChange={setFilter} />
        <button
          type="button"
          aria-pressed={transitionsOnly}
          onClick={() => setTransitionsOnly((v) => !v)}
          className={cn(
            "inline-flex items-center gap-1.5 h-9 px-3 rounded-[var(--radius-md)] border text-xs transition-colors",
            transitionsOnly
              ? "border-[var(--accent)] text-[var(--accent-strong)] bg-[var(--accent-bg)]"
              : "border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
          )}
        >
          <ArrowLeftRight className="h-3.5 w-3.5" /> Transitions
        </button>
        {(filter !== "all" || transitionsOnly) && <button type="button" onClick={() => { setFilter("all"); setTransitionsOnly(false); }} className="min-h-9 px-2 text-xs text-[var(--fg-muted)] underline">Clear filters</button>}
        <span className="ml-auto text-[11px] text-[var(--fg-faint)] tnum" title={METRIC_TOOLTIPS.stage}>
          {filtered.length} shown
        </span>
      </div>

      </>}>
      <div className="flex min-h-0 md:min-h-[320px] flex-1 flex-col">
      {q.isLoading ? (
        <TableSkeleton rows={12} cols={9} />
      ) : q.error ? (
        <ErrorState
          title="No stage data for this run"
          message="The stage snapshot could not load. Retry or choose another saved session."
          onRetry={() => q.refetch()}
        />
      ) : (
        <DataTable<StageRow>
          chartGrid={{ date, scope: "stages", fundamentalFilters: !scoped }}
          data={filtered}
          columns={columns}
          initialSort={[{ id: "rs_rating", desc: true }]}
          storageKey={`stages:${date}`}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          rowClassName={(r) => (r.transition || isSecularRecovery(r) ? "row-best" : undefined)}
          emptyState={<EmptyState title="No stocks in this stage" hint="Adjust the stage filter or clear Transitions." />}
        />
      )}
      </div>
      </MobileListControls>
    </div>
  );
}
