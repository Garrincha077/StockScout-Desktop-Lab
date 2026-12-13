"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { runHref } from "@/lib/runs";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Bell, Download, Plus, Star, SlidersHorizontal, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { useAlerts } from "@/lib/alerts";
import type { CandidateRow } from "@/lib/types";
import type { SwingRow } from "@/lib/swing";
import { fmtPct, fmtPrice } from "@/lib/format";
import { Badge, actionabilityVariant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { DataTable, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor } from "./table/cells";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { Modal } from "./ui/Modal";
import { PersonalWorkspaceBackup } from "./PersonalWorkspaceBackup";
import { useWatchlist } from "@/lib/watchlist";
import { MobileListControls } from "./MobileListControls";
import { useNamedWatchlists } from "@/lib/namedWatchlists";
import { WatchlistsManager } from "./WatchlistsManager";
import { usePersistentState } from "@/lib/usePersistentState";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersonalReviews } from "@/lib/usePersonalReviews";
import { REVIEW_LABELS, saveReviewQueue, validTicker, type ReviewStatus } from "@/lib/personalReview";

const VIEW_SEGMENTS: Segment<"table" | "gallery">[] = [
  { id: "table", label: "Table" },
  { id: "gallery", label: "Grid" },
];

/** Merge a starred ticker that's stage-only (not a candidate) into a partial row. */
function fromStage(s: {
  ticker: string;
  price?: number | null;
  dist_52w_high?: number | null;
  rs_rating?: number | null;
  dollar_vol?: number | null;
  sector?: string | null;
  crash_base_score?: number | null;
  crash_base_phase?: string | null;
  drawdown_5y_pct?: number | null;
  base_age_weeks?: number | null;
  resistance_attempt_count?: number | null;
  trendline_attempt_count?: number | null;
  trendline_breakout_5y?: boolean | null;
  weekly_breakout_rvol?: number | null;
  daily_rvol_headsup?: boolean | null;
  special_alert_level?: string | null;
}): CandidateRow {
  return {
    ticker: s.ticker,
    primary_setup: null,
    score: null,
    price: s.price ?? null,
    distance_to_52w_high_pct: s.dist_52w_high ?? null,
    rs_score_6m: null,
    rs_score_3m: null,
    rs_score_weighted: null,
    rs_rating: s.rs_rating ?? null,
    rs_line_at_52w_high: null,
    rs_line_52w_distance_pct: null,
    rs_new_high_before_price: null,
    mansfield_rs: null,
    avg_dollar_volume_50d: s.dollar_vol ?? null,
    actionability: "stage_only",
    actionability_reason: "",
    sector: s.sector ?? null,
    industry: null,
    data_status: "OK",
    m_and_a_confidence: "none",
    trade_status: "insufficient_data",
    trigger_state: "unavailable",
    entry_risk_pct: null,
    extension_atr: null,
    distance_to_trigger_pct: null,
    distance_to_trigger_atr: null,
    trigger_level: null,
    invalidation_level: null,
    insider_buying: null,
    float_shares: null,
    short_pct_float: null,
    next_earnings_date: null,
    pocket_pivot: null,
    up_down_vol_ratio_50d: null,
    accumulation_score: null,
    accumulation_phase: null,
    institutional_footprint_score: null,
    base_quality_score: null,
    sma_compression_pct: null,
    support_volume_events: null,
    dryup_after_accumulation: null,
    base_length_bars: null,
    base_depth_pct: null,
    long_base_score: null,
    long_base_phase: null,
    demand_spike_count: null,
    low_volume_pullback_count: null,
    demand_supply_ratio: null,
    dryup_near_pivot: null,
    weekly_base_length_bars: null,
    monthly_base_length_bars: null,
    support_hold_after_demand: null,
    guppy_compression_state: null,
    rs_turning_up: null,
    crash_base_score: s.crash_base_score ?? null,
    crash_base_phase: s.crash_base_phase ?? null,
    drawdown_5y_pct: s.drawdown_5y_pct ?? null,
    base_age_weeks: s.base_age_weeks ?? null,
    resistance_attempt_count: s.resistance_attempt_count ?? null,
    trendline_attempt_count: s.trendline_attempt_count ?? null,
    trendline_breakout_5y: s.trendline_breakout_5y ?? null,
    weekly_breakout_rvol: s.weekly_breakout_rvol ?? null,
    daily_rvol_headsup: s.daily_rvol_headsup ?? null,
    special_alert_level: s.special_alert_level ?? null,
    rwb_squeeze_score: null,
    rwb_squeeze_phase: null,
    weekly_rwb_state: null,
    weekly_rwb_band_width_pct: null,
    weekly_short_group_width_pct: null,
    weekly_long_group_width_pct: null,
    weekly_rwb_spread_pct: null,
    weekly_30w_slope_pct: null,
    price_above_rwb_band: null,
    rwb_thrust_rel_volume: null,
    rwb_thrust_close_location: null,
    prior_rwb_thrust_attempts: null,
    weekly_trendline_breakout: null,
    rwb_extension_above_band_pct: null,
    launch_30w_slope_pct: null,
    launch_30w_slope_state: null,
    ema_stack_launch_score: null,
    ema_stack_phase: null,
    recent_coil_date: null,
    recent_coil_bars_ago: null,
    recent_coil_score: null,
    long_ema_compression_score: null,
    short_ema_compression_score: null,
    ema_stack_relationship_score: null,
    ema_stack_thrust_score: null,
    prior_pressure_score: null,
    weekly_stack_width_pct: null,
    weekly_short_ema_width_pct: null,
    weekly_long_ema_width_pct: null,
    current_thrust_rel_volume: null,
    current_thrust_close_location: null,
    price_above_stack_top: null,
    prior_stack_thrust_attempts: null,
    extension_above_stack_pct: null,
    focus_score: null,
    alert_suggestions: [],
  };
}

function fromSwing(row: SwingRow): CandidateRow {
  return { ...fromStage({ ticker: row.ticker, price: row.close }),
    actionability: "swing_only", actionability_reason: "Unscored Swing research from the full stock universe.",
    trade_plan: null, ret_1d_pct: row.return1dPct };
}

export function WatchlistView({ date }: { date: string }) {
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const { tickers, count } = useWatchlist();
  const { store: alertStore } = useAlerts();
  const { lists, activeId, active, setActive, create, rename, remove, addTickers, updateItem } = useNamedWatchlists();
  const [mgrOpen, setMgrOpen] = useState(false);
  const [tickerInput, setTickerInput] = useState("");
  const [message, setMessage] = useState("");
  const [reviewFilter, setReviewFilter] = useState<ReviewStatus | "all" | "unreviewed">("all");
  const { reviews } = usePersonalReviews();
  const [itemEditor, setItemEditor] = useState<{ ticker: string; note: string; tags: string; listId: string } | null>(null);
  const [view, setView] = usePersistentState<"table" | "gallery">("scout:watchlist:view", "table");
  const candQ = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date), retry: false });
  const stagesQ = useQuery({ queryKey: ["stages", date], queryFn: () => api.stages(date), retry: false });
  const swingQ = useQuery({ queryKey: ["swing", date], queryFn: () => api.swing(date), retry: false, enabled: tickers.length > 0 });

  const allRows = useMemo(() => {
    const candByT = new Map((candQ.data ?? []).map((c) => [c.ticker.toUpperCase(), c]));
    const stageByT = new Map((stagesQ.data ?? []).map((s) => [s.ticker.toUpperCase(), s]));
    const swingByT = new Map((swingQ.data?.rows ?? []).filter((s) => s.quality.status === "fresh" && s.asOf === date.slice(0, 10)).map((s) => [s.ticker, s]));
    return tickers
      .map((t) => candByT.get(t) ?? (stageByT.has(t) ? fromStage(stageByT.get(t)!) : swingByT.has(t) ? fromSwing(swingByT.get(t)!) : null))
      .filter((r): r is CandidateRow => r != null);
  }, [tickers, candQ.data, stagesQ.data, swingQ.data, date]);
  const reviewByTicker = useMemo(() => new Map(reviews.map((r) => [r.ticker, r])), [reviews]);
  const rows = allRows.filter((row) => reviewFilter === "all" || (reviewFilter === "unreviewed" ? !reviewByTicker.get(row.ticker)?.status : reviewByTicker.get(row.ticker)?.status === reviewFilter));
  const missingTickers = tickers.filter((ticker) => !allRows.some((row) => row.ticker === ticker));

  const activeItems = useMemo(() => {
    const m = new Map<string, { note?: string; tags?: string[]; section_id?: string }>();
    for (const item of active?.items ?? []) m.set(item.ticker.toUpperCase(), item);
    return m;
  }, [active]);

  const alertCounts = useMemo(() => {
    const m = new Map<string, number>();
    const inc = (ticker?: string | null) => {
      if (!ticker) return;
      const t = ticker.toUpperCase();
      m.set(t, (m.get(t) ?? 0) + 1);
    };
    for (const a of alertStore?.price ?? []) if (a.enabled) inc(a.ticker);
    for (const a of alertStore?.drawing ?? []) if (a.enabled) inc(a.ticker);
    return m;
  }, [alertStore]);

  const parseTickerInput = (raw: string) =>
    Array.from(new Set(raw.split(/[\s,;]+/).map((t) => t.trim().toUpperCase()).filter(Boolean)));

  const addFromInput = async () => {
    const parsed = parseTickerInput(tickerInput);
    if (parsed.length === 0) return;
    if (!parsed.every(validTicker)) { setMessage("Use ticker symbols separated by commas or spaces. One or more symbols are invalid."); return; }
    try { const id = activeId ?? await create("My Watchlist"); await addTickers(id, parsed); setTickerInput(""); setMessage(`${parsed.length} ticker(s) saved in this browser.`); }
    catch { setMessage("Could not save tickers. Browser storage may be unavailable or full."); }
  };

  const exportActive = () => {
    if (!active) return;
    const text = active.tickers.join("\n");
    const blob = new Blob([text], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${active.name.replace(/\s+/g, "-").toLowerCase()}-watchlist.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const columns = useMemo<ColumnDef<CandidateRow, unknown>[]>(
    () => [
      {
        accessorKey: "ticker",
        header: "Ticker",
        meta: { pin: true } as ScoutColumnMeta,
        cell: ({ row, table }) => (
          <div className="flex items-center gap-2">
            <WatchStar ticker={row.original.ticker} />
            <Link prefetch={false} href={buildDetailHref(date, row.original.ticker, returnHref)} onClick={(e) => { e.stopPropagation(); saveReviewQueue(date, returnHref, table.getRowModel().rows.map((r) => r.original.ticker)); }} className="font-mono font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)]">
              {row.original.ticker}
            </Link>
          </div>
        ),
      },
      { accessorKey: "price", header: "Price", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPrice(getValue() as number) },
      {
        accessorKey: "distance_to_52w_high_pct",
        header: "Δ52w",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span style={{ color: v != null && v > -2 ? "var(--green)" : undefined }}>{fmtPct(v)}</span>;
        },
      },
      {
        accessorKey: "rs_rating",
        header: "RS",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="font-semibold" style={{ color: rsRatingColor(v) }}>{v != null ? Math.round(v) : "—"}</span>;
        },
      },
      { id: "signals", header: "Signals", enableSorting: false, cell: ({ row }) => <SignalBadges row={row.original} compact max={4} /> },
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
      {
        id: "alerts",
        header: "Alerts",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ row }) => <span className="tnum text-[var(--fg-muted)]">{alertCounts.get(row.original.ticker.toUpperCase()) ?? 0}</span>,
      },
      {
        id: "personal_review", header: "My review", enableSorting: false,
        cell: ({ row }) => {
          const review = reviewByTicker.get(row.original.ticker);
          return <span title={review ? `Last saved for ${review.runId}` : "Opening a chart does not mark it reviewed"} className="text-xs text-[var(--fg-muted)]">{review?.status ? REVIEW_LABELS[review.status] : "Not reviewed"}{review && review.runId !== date ? " · earlier session" : ""}</span>;
        },
      },
      {
        id: "note",
        header: "Note",
        enableSorting: false,
        cell: ({ row }) => {
          const item = activeItems.get(row.original.ticker.toUpperCase());
          return (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                if (!activeId) return;
                setItemEditor({ ticker: row.original.ticker, note: item?.note ?? "", tags: (item?.tags ?? []).join(", "), listId: activeId });
              }}
              className="max-w-[220px] truncate text-left text-[12px] text-[var(--fg-muted)] hover:text-[var(--fg)]"
            >
              {item?.note || "Add note"}
            </button>
          );
        },
      },
      {
        id: "tags",
        header: "Tags",
        enableSorting: false,
        cell: ({ row }) => {
          const item = activeItems.get(row.original.ticker.toUpperCase());
          return (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                if (!activeId) return;
                setItemEditor({ ticker: row.original.ticker, note: item?.note ?? "", tags: (item?.tags ?? []).join(", "), listId: activeId });
              }}
              className="max-w-[160px] truncate text-left text-[12px] text-[var(--fg-muted)] hover:text-[var(--fg)]"
            >
              {(item?.tags ?? []).length > 0 ? item!.tags!.join(", ") : "Add tags"}
            </button>
          );
        },
      },
    ],
    [activeId, activeItems, alertCounts, date, returnHref, reviewByTicker]
  );

  const loading = candQ.isLoading || stagesQ.isLoading;

  return (
    <div className="flex flex-col overflow-hidden h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title={active?.name ?? "Watchlist"} count={rows.length} summary={`${view === "gallery" ? "Gallery" : "Table"} · ${reviewFilter === "all" ? "All reviews" : reviewFilter.replace(/_/g, " ")}`} activeCount={Number(reviewFilter !== "all")} controls={<>
      <p className="px-4 pt-2 text-xs text-[var(--fg-muted)] sm:px-6">Watchlists and your setup decisions stay in this browser. Use a workspace backup to move them to another device.</p>
      <div className="px-4 sm:px-6 py-4 flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2">
          <Star className="h-4 w-4 text-[var(--yellow)]" fill="currentColor" />
          <h2 className="text-sm font-semibold">{active?.name ?? "Watchlist"}</h2>
          <span className="text-[11px] text-[var(--fg-faint)] tnum">{count} saved</span>
        </div>
        {lists.length > 1 && (
          <SegmentedControl
            segments={lists.map((l) => ({ id: l.id, label: l.name, count: l.tickers.length }))}
            value={activeId ?? ""}
            onChange={setActive}
          />
        )}
        <div className="ml-auto">
          <SegmentedControl segments={VIEW_SEGMENTS} value={view} onChange={setView} />
        </div>
        <button
          type="button"
          onClick={() => setMgrOpen(true)}
          className="inline-flex items-center gap-1.5 rounded border border-[var(--border)] px-2.5 py-1.5 text-[12px] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
        >
          <SlidersHorizontal className="h-3.5 w-3.5" /> Manage
        </button>
        <div className="flex w-full flex-wrap items-center gap-2 lg:w-auto">
          <input
            value={tickerInput}
            onChange={(e) => setTickerInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && addFromInput()}
            placeholder="Add tickers..."
            className="h-8 min-w-[180px] rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 text-[12px] text-[var(--fg)]"
          />
          <button
            type="button"
            onClick={addFromInput}
            disabled={!tickerInput.trim()}
            className="inline-flex h-8 items-center gap-1 rounded border border-[var(--border)] px-2 text-[12px] text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" /> Add
          </button>
          <button
            type="button"
            onClick={() => {
              const raw = window.prompt("Paste tickers separated by comma, space, or newline");
              if (!raw || !activeId) return;
              const parsed = parseTickerInput(raw);
              if (!parsed.every(validTicker)) { setMessage("Import contains invalid ticker symbols. Nothing was added."); return; }
              addTickers(activeId, parsed).catch(() => setMessage("Could not import tickers in this browser."));
            }}
            disabled={!activeId}
            className="inline-flex h-8 items-center gap-1 rounded border border-[var(--border)] px-2 text-[12px] text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
          >
            <Upload className="h-3.5 w-3.5" /> Import
          </button>
          <button
            type="button"
            onClick={exportActive}
            disabled={!active}
            className="inline-flex h-8 items-center gap-1 rounded border border-[var(--border)] px-2 text-[12px] text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5" /> Export
          </button>
          <span className="inline-flex items-center gap-1 text-[11px] text-[var(--fg-faint)]">
            <Bell className="h-3 w-3" /> {Array.from(alertCounts.values()).reduce((a, b) => a + b, 0)} saved conditions
          </span>
        </div>
      </div>

      <PersonalWorkspaceBackup />
      <div className="flex flex-wrap items-center gap-2 px-4 pb-3 text-xs sm:px-6"><label htmlFor="watchlist-review-filter" className="text-[var(--fg-muted)]">Review queue</label><select id="watchlist-review-filter" value={reviewFilter} onChange={(e) => setReviewFilter(e.target.value as typeof reviewFilter)} className="min-h-10 max-w-full rounded border border-[var(--border)] bg-[var(--surface-1)] px-2"><option value="all">All saved tickers</option><option value="unreviewed">Not reviewed</option><option value="accepted">Keep for review</option><option value="wait">Wait / needs confirmation</option><option value="rejected">Passed setups</option></select><span className="text-[var(--fg-faint)]">{rows.length} shown</span></div>
      </>}>
      {message ? <p role="status" className="px-4 pb-3 text-xs text-[var(--fg-muted)] sm:px-6">{message}</p> : null}
      {!loading && !candQ.error && !stagesQ.error && missingTickers.length ? <p className="px-4 pb-3 text-xs text-[var(--yellow)] sm:px-6">Saved but unavailable in this snapshot: {missingTickers.join(", ")}. They remain in your watchlist.</p> : null}

      {loading && count > 0 ? (
        <TableSkeleton rows={Math.min(count, 10)} cols={6} />
      ) : candQ.error || stagesQ.error ? <ErrorState message="Could not load this snapshot's watchlist evidence. Your saved tickers are still in this browser." onRetry={() => { candQ.refetch(); stagesQ.refetch(); }} /> : count === 0 ? (
        <EmptyState
          icon={Star}
          title="Watchlista je prazna"
          action={<Link prefetch={false} href={runHref(date)} className="inline-flex min-h-11 items-center rounded border border-[var(--border)] px-4 text-sm text-[var(--accent-strong)]">Otvori Screener</Link>}
          hint="Dodirni zvjezdicu uz ticker da ga spremiš za praćenje u ovom pregledniku."
        />
      ) : (
        <DataTable<CandidateRow>
          chartGrid={{ date, scope: "watchlist", mode: view === "gallery" ? "grid" : "table", onModeChange: (mode) => setView(mode === "grid" ? "gallery" : "table") }}
          data={rows}
          columns={columns}
          initialSort={[{ id: "rs_rating", desc: true }]}
          enableSmartSort
          storageKey={`watchlist:${date}`}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          emptyState={<EmptyState icon={Star} title={reviewFilter !== "all" ? "No tickers in this review queue" : "No saved tickers in this run"} hint={reviewFilter !== "all" ? "Choose another review filter or save your decision on a ticker chart." : "Your saved tickers are kept, but aren't available in this snapshot."} />}
        />
      )}

      <WatchlistsManager
        open={mgrOpen}
        onClose={() => setMgrOpen(false)}
        lists={lists}
        activeId={activeId}
        onCreate={create}
        onRename={rename}
        onDelete={remove}
        onSetActive={setActive}
      />
      <Modal open={itemEditor !== null} onClose={() => setItemEditor(null)} title={`${itemEditor?.ticker ?? ""} · watchlist note`} width="sm">
        {itemEditor ? <form className="space-y-3 text-xs" onSubmit={async (e) => { e.preventDefault(); try { await updateItem(itemEditor.listId, itemEditor.ticker, { note: itemEditor.note, tags: [...new Set(itemEditor.tags.split(",").map((t) => t.trim()).filter(Boolean))] }); setItemEditor(null); setMessage("Watchlist note saved in this browser."); } catch { setMessage("Could not save watchlist note."); } }}><label className="block">Note<textarea rows={5} maxLength={10000} value={itemEditor.note} onChange={(e) => setItemEditor({ ...itemEditor, note: e.target.value })} className="mt-1 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] p-2" /></label><label className="block">Tags, separated by commas<input value={itemEditor.tags} maxLength={1000} onChange={(e) => setItemEditor({ ...itemEditor, tags: e.target.value })} className="mt-1 min-h-10 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label><button type="submit" className="min-h-10 rounded bg-[var(--accent)] px-3 text-[var(--accent-fg,#fff)]">Save note</button></form> : null}
      </Modal>
      </MobileListControls>
    </div>
  );
}
