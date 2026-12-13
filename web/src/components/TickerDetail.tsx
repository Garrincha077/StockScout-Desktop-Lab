"use client";

import { TickerStageDetails } from "./TickerStageDetails";
import { useMemo, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { toWeekly, computeRsLine } from "@/lib/chart";
import { ArrowLeft, ArrowRight, Sparkles, Radar, Bell, Layers, Zap, Trash2, MousePointer2, TrendingUp, Minus, Maximize2, Minimize2, SlidersHorizontal } from "lucide-react";
import { useAlerts } from "@/lib/alerts";
import { useDrawings } from "@/lib/drawings";
import { api, IS_SNAPSHOT_PREVIEW } from "@/lib/api";
import { TickerChart } from "./TickerChart";
import { ChartDrawingLayer, type DrawTool } from "./ChartDrawingLayer";
import { Badge, actionabilityVariant, type Variant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { WatchStar } from "./table/cells";
import { Card, CardHeader } from "./ui/Card";
import { Skeleton } from "./ui/Skeleton";
import { ErrorState } from "./ui/ErrorState";
import { fmtDollarVol, fmtPct, fmtPrice, fmtScore, fmtShares, METRIC_TOOLTIPS, setupLabel } from "@/lib/format";
import { useKeyboardNav } from "@/lib/useKeyboardNav";
import { usePersistentState } from "@/lib/usePersistentState";
import { CHART_DESKTOP_QUERY, CHART_LABELS_KEY, resolveChartLabelMode, type ChartLabelMode } from "@/lib/chartLabels";
import { isStructuralLevelInChartRange } from "@/lib/tradePlan";
import { Modal } from "./ui/Modal";
import { RiskRewardCalculator } from "./RiskRewardCalculator";
import { SetupBreakdownTable } from "./SetupBreakdownTable";
import { TradeReadinessCard } from "./TradeReadinessCard";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { MAClusterResearchCard } from "./MAClusterResearchCard";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { cn } from "@/lib/ui";
import { buildDetailHref, returnHrefLabel, sanitizeReturnHref } from "@/lib/navigation";
import { buildSuggestedAlerts, type SuggestedAlertDefinition } from "@/lib/suggestedAlerts";
import type { AlertsStore, PriceAlert, ScreenAlert } from "@/lib/alerts";
import { PersonalReviewCard } from "./PersonalReviewCard";
import { PrivateFundamentalsCard } from "./PrivateFundamentals";
import { useNamedWatchlists } from "@/lib/namedWatchlists";
import { readReviewQueue, reviewNeighbors } from "@/lib/personalReview";
import { useChartFullscreen } from "@/lib/useChartFullscreen";
import { MobileDetailSection } from "./MobileDetailSection";
import type { OhlcvBar } from "@/lib/types";

const EMPTY_BARS: OhlcvBar[] = [];
const finiteFeature = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : null;

const ENTRY_STYLE_COLOR: Record<string, string> = {
  breakout: "var(--green)",
  anticipation: "var(--accent-strong)",
  wait_for_pullback: "var(--yellow)",
  avoid_for_now: "var(--red)",
  insufficient_data: "var(--fg-faint)",
};

const VERDICT_VARIANT: Record<string, Variant> = {
  actionable: "green",
  watch: "blue",
  avoid: "red",
  extended: "yellow",
  insufficient_data: "neutral",
  reject_false_positive: "red",
  reject_extended: "yellow",
  reject_insufficient_data: "neutral",
};

type ChartRange = "1y" | "3y" | "5y" | "10y" | "20y" | "max";

// 0 means "everything the store has" — which since the Stooq import can be
// 16k bars (IBM back to 1962), hence the server-side aggregation below.
const CHART_RANGE_DAYS: Record<ChartRange, number> = {
  "1y": 252,
  "3y": 900,
  "5y": 1260,
  "10y": 2520,
  "20y": 5040,
  max: 0,
};

// Long ranges are aggregated by the API rather than shipped as daily bars:
// 20 years of dailies is ~5,000 bars per request, doubled when the RS overlay
// fetches SPY alongside.
const CHART_RANGE_INTERVAL: Record<ChartRange, "d" | "w" | "m"> = {
  "1y": "d",
  "3y": "d",
  "5y": "d",
  "10y": "w",
  "20y": "w",
  max: "m",
};

const CHART_RANGE_SEGMENTS: Segment<ChartRange>[] = [
  { id: "1y", label: "1Y" },
  { id: "3y", label: "3Y" },
  { id: "5y", label: "5Y" },
  { id: "10y", label: "10Y" },
  { id: "20y", label: "20Y" },
  { id: "max", label: "Max" },
];

const DRAW_TOOLS: { id: DrawTool; icon: typeof MousePointer2; title: string }[] = [
  { id: "cursor", icon: MousePointer2, title: "Cursor — select & drag drawings" },
  { id: "trendline", icon: TrendingUp, title: "Trend line — click two points (or click-drag)" },
  { id: "ray", icon: TrendingUp, title: "Ray — click two points" },
  { id: "horizontal", icon: Minus, title: "Horizontal line — click a price level" },
  { id: "vertical", icon: Minus, title: "Vertical line — click a bar" },
  { id: "rectangle", icon: MousePointer2, title: "Rectangle — drag a zone" },
  { id: "channel", icon: TrendingUp, title: "Parallel channel — drag a line" },
  { id: "fib", icon: TrendingUp, title: "Fib retracement — drag high/low" },
  { id: "text", icon: MousePointer2, title: "Text label — click chart" },
  { id: "measure", icon: TrendingUp, title: "Measure move — drag two points" },
];

function subscribeDesktopChart(callback: () => void) {
  const media = window.matchMedia(CHART_DESKTOP_QUERY);
  media.addEventListener("change", callback);
  return () => media.removeEventListener("change", callback);
}
const desktopChartSnapshot = () => window.matchMedia(CHART_DESKTOP_QUERY).matches;
const serverDesktopChartSnapshot = () => false;
function subscribeDesktopDetail(callback: () => void) {
  const media = window.matchMedia("(min-width: 1024px)");
  media.addEventListener("change", callback);
  return () => media.removeEventListener("change", callback);
}
const desktopDetailSnapshot = () => window.matchMedia("(min-width: 1024px)").matches;

type ChartLevel = { name: string; price: number; color: string; rangeGuarded: boolean };

export function TickerDetail({ date, ticker }: { date: string; ticker: string }) {
  const searchParams = useSearchParams();
  const detailQ = useQuery({ queryKey: ["detail", date, ticker], queryFn: () => api.detail(date, ticker), retry: false });
  const hasExtendedWeekly = detailQ.data?.chart_history?.has_extended_weekly === true;
  const [storedChartRange, setChartRange] = usePersistentState<ChartRange>("scout:chart:range:v2", "5y");
  const [logScale, setLogScale] = usePersistentState("scout:chart:log", false);
  const [weekly, setWeekly] = usePersistentState("scout:chart:weekly:v2", true);
  const chartRange = IS_SNAPSHOT_PREVIEW && (storedChartRange === "20y" || storedChartRange === "10y" && (!weekly || !hasExtendedWeekly)) ? "5y" : storedChartRange;
  const [showRs, setShowRs] = usePersistentState("scout:chart:rs", false);
  const [drawTool, setDrawTool] = useState<DrawTool>("cursor");
  const [labelPreference, setLabelPreference] = usePersistentState<ChartLabelMode>(CHART_LABELS_KEY, "auto");
  const desktopChart = useSyncExternalStore(subscribeDesktopChart, desktopChartSnapshot, serverDesktopChartSnapshot);
  const desktopDetail = useSyncExternalStore(subscribeDesktopDetail, desktopDetailSnapshot, serverDesktopChartSnapshot);
  const resolvedLabelMode = resolveChartLabelMode(labelPreference, desktopChart);
  const [levelsOpen, setLevelsOpen] = useState(false);
  const [drawToolsOpen, setDrawToolsOpen] = useState(false);
  const [chartOptionsOpen, setChartOptionsOpen] = useState(false);
  const [chartFullscreen, setChartFullscreen] = useState(() => searchParams.get("chart") === "full");
  const [mobileEditing, setMobileEditing] = useState(false);
  const chartPanelRef = useRef<HTMLDivElement>(null);
  function closeChartFullscreen() {
    setChartFullscreen(false);
    const url = new URL(window.location.href);
    if (url.searchParams.get("chart") === "full") {
      url.searchParams.delete("chart");
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    }
  }
  useChartFullscreen(chartFullscreen, detailQ.isSuccess, chartPanelRef, closeChartFullscreen);
  const activeDrawTool = DRAW_TOOLS.find((tool) => tool.id === drawTool) ?? DRAW_TOOLS[0];
  const ActiveDrawIcon = activeDrawTool.icon;
  const chartDays = chartRange === "max" || chartRange === "10y" && weekly && hasExtendedWeekly ? 0 : CHART_RANGE_DAYS[chartRange];
  const chartInterval = chartRange === "max" ? weekly ? "w" : "d" : CHART_RANGE_INTERVAL[chartRange];
  const tickerUpper = ticker.toUpperCase();
  const { store: alertStore, savePrice, saveScreen, remove: removeAlert } = useAlerts();
  const { drawings: myDrawings, removeDrawing } = useDrawings(tickerUpper);
  const drawingAlerts = (alertStore?.drawing ?? []).filter((a) => a.ticker === tickerUpper && a.enabled);
  const ohlcvQ = useQuery({
    queryKey: ["ohlcv", date, ticker, chartDays, chartInterval],
    queryFn: () => api.ohlcv(date, ticker, chartDays, chartInterval),
    retry: false,
  });
  // Benchmark (SPY) bars for the RS line — only fetched when the overlay is on.
  const spyQ = useQuery({
    queryKey: ["ohlcv", date, "SPY", chartDays, chartInterval],
    queryFn: () => api.ohlcv(date, "SPY", chartDays, chartInterval),
    enabled: showRs,
    retry: false,
  });
  const siblingsQ = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  const backHref = sanitizeReturnHref(date, searchParams.get("from"));
  function detailHref(nextTicker: string) {
    const href = buildDetailHref(date, nextTicker, backHref);
    return chartFullscreen ? `${href}${href.includes("?") ? "&" : "?"}chart=full` : href;
  }
  const { active } = useNamedWatchlists();
  const queueQ = useQuery({ queryKey: ["review-queue", date, backHref], queryFn: () => readReviewQueue(date, backHref), retry: false, staleTime: 0 });
  const siblingTickers = queueQ.data?.length ? queueQ.data : backHref.includes("/watchlist") ? active?.tickers ?? [] : (siblingsQ.data ?? []).map((c) => c.ticker.toUpperCase());
  const neighbors = reviewNeighbors(siblingTickers, ticker);
  useKeyboardNav({
    tickers: siblingTickers,
    currentTicker: ticker,
    date,
    backHref,
    detailHref,
  });

  // UI dialogs/fullscreen must not rebuild chart data or reset its price scale.
  const rawBars = ohlcvQ.data ?? EMPTY_BARS;
  const bars = useMemo(() => weekly ? toWeekly(rawBars) : rawBars, [rawBars, weekly]);
  const rawSpyBars = spyQ.data ?? EMPTY_BARS;
  const spyBars = useMemo(() => weekly ? toWeekly(rawSpyBars) : rawSpyBars, [rawSpyBars, weekly]);
  const rsLineData = useMemo(() => showRs ? computeRsLine(bars, spyBars) : undefined, [showRs, bars, spyBars]);
  const accumulationOverlay = useMemo(() => {
    const current = detailQ.data;
    if (!current) return null;
    if (current.row.accumulation_score != null) {
      const raw = current.setups?.accumulation_base?.raw_features ?? {};
      return { phase: current.row.accumulation_phase, baseHigh: finiteFeature(raw.base_high), baseLow: finiteFeature(raw.base_low), baseStartBarsAgo: finiteFeature(raw.base_start_bars_ago), dryupAfterAccumulation: current.row.dryup_after_accumulation };
    }
    if (current.row.long_base_score != null) {
      const raw = current.setups?.long_base_launch?.raw_features ?? {};
      const ago = finiteFeature(raw.base_start_bars_ago);
      return { phase: current.row.long_base_phase, baseHigh: finiteFeature(raw.base_high), baseLow: finiteFeature(raw.base_low), baseStartBarsAgo: ago == null ? null : ago * 5, dryupAfterAccumulation: current.row.dryup_near_pivot };
    }
    return null;
  }, [detailQ.data]);

  if (detailQ.isLoading) return <DetailSkeleton />;
  if (detailQ.error)
    return (
      <div className="p-6">
        <ErrorState title={`Couldn't load ${ticker}`} message={String(detailQ.error)} onRetry={() => detailQ.refetch()} />
      </div>
    );

  const { row, reasons, setups, ai } = detailQ.data!;
  const detailQuality = detailQ.data?.data_quality;
  const tradePlan = row.trade_plan;
  const triggerReference = tradePlan?.trigger_reference_level ?? null;
  const structuralInvalidation = tradePlan?.structural_invalidation_level ?? null;
  const tacticalStop = tradePlan?.status === "entry_ready" ? tradePlan.tactical_stop_level : null;
  const suggestedAlerts = buildSuggestedAlerts(row);
  const swingOnly = row.actionability === "swing_only";
  const stageOnly = row.actionability === "stage_only" || swingOnly;
  const swing = detailQ.data?.swing_context;
  const rwbSetup = setups?.rwb_squeeze_thrust;
  const emaStackSetup = setups?.ema_stack_launch;
  const num = (v: unknown) => (typeof v === "number" && isFinite(v) ? v : null);
  const maClusterSetup = setups?.ma_cluster_volume_breakout;
  const maClusterRaw = maClusterSetup?.raw_features ?? {};
  const weeklySupportLevel = num(maClusterRaw.weekly_structural_support_level);
  const weeklyStructuralStopLevel = num(maClusterRaw.weekly_structural_stop_level);

  const chartLevels = [
    { name: "Ulazni trigger", price: triggerReference, color: "#18b06b", rangeGuarded: false },
    { name: "Tactical stop", price: tacticalStop, color: "#e15050", rangeGuarded: false },
    { name: "Strukturna invalidacija", price: structuralInvalidation, color: "#d89614", rangeGuarded: true },
    ...(weekly ? [
      { name: "Weekly support", price: weeklySupportLevel, color: "#4f8cff", rangeGuarded: true },
      { name: "Weekly structural stop", price: weeklyStructuralStopLevel, color: "#e15050", rangeGuarded: true },
    ] : [
      { name: "Base high", price: accumulationOverlay?.baseHigh, color: "#4f8cff", rangeGuarded: true },
      { name: "Base low", price: accumulationOverlay?.baseLow, color: "#d89614", rangeGuarded: true },
    ]),
  ].filter((level): level is ChartLevel => typeof level.price === "number" && Number.isFinite(level.price));

  return (
    <div data-ticker-detail className="flex flex-col lg:h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      {/* Header */}
      <div data-detail-mobile-header className="border-b border-[var(--border)] bg-[var(--surface-0)] px-2 py-1.5 lg:hidden">
        <div className="flex min-h-11 min-w-0 items-center gap-1">
          <Link prefetch={false} href={backHref} aria-label={`Back to ${returnHrefLabel(backHref)}`} title={returnHrefLabel(backHref)} className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded text-[var(--fg-muted)]"><ArrowLeft className="h-4 w-4" /></Link>
          <div className="min-w-0 flex-1"><span className="font-mono text-xl font-semibold tracking-tight">{row.ticker}</span><span className="ml-2 font-mono text-sm text-[var(--fg-muted)] tnum">{fmtPrice(row.price)}</span></div>
          <WatchStar ticker={row.ticker} className="h-11 w-11 shrink-0" />
          <nav aria-label="Review list navigation" className="flex shrink-0 items-center gap-1">
            {neighbors.previous ? <Link prefetch={false} aria-label={`Previous ticker ${neighbors.previous}`} href={detailHref(neighbors.previous)} className="inline-flex h-11 w-11 items-center justify-center rounded border border-[var(--border)]"><ArrowLeft className="h-4 w-4" /></Link> : null}
            {neighbors.next ? <Link prefetch={false} aria-label={`Next ticker ${neighbors.next}`} href={detailHref(neighbors.next)} className="inline-flex h-11 w-11 items-center justify-center rounded border border-[var(--border)]"><ArrowRight className="h-4 w-4" /></Link> : null}
          </nav>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-1.5 px-1 pb-1">
          <Badge variant={actionabilityVariant(row.actionability)}>{row.actionability.replace(/_/g, " ")}</Badge>
          <TradeStatusBadge tradePlan={tradePlan} size="sm" />
          {neighbors.index >= 0 ? <span className="ml-auto font-mono text-[10px] text-[var(--fg-faint)]">{neighbors.index + 1} / {neighbors.count}</span> : null}
        </div>
        {stageOnly ? <p className="px-1 pt-1 text-xs text-[var(--fg-muted)]">{swingOnly ? "Unscored Swing research · no weekly trade plan." : "Stage-only · not a ranked candidate this session."}</p> : null}
        {detailQuality?.prices?.status && detailQuality.prices.status !== "fresh" ? <p role="status" className="px-1 pt-1 text-xs text-[var(--yellow)]">Price source: {detailQuality.prices.status} · {detailQuality.prices.observed_at ?? "unknown date"}</p> : null}
      </div>
      <div className="hidden px-4 sm:px-6 py-4 border-b border-[var(--border)] bg-[var(--surface-0)] lg:block">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Link prefetch={false} href={backHref} className="inline-flex min-h-10 items-center gap-1 text-xs text-[var(--fg-muted)] hover:text-[var(--fg)]">
            <ArrowLeft className="h-3.5 w-3.5" /> {returnHrefLabel(backHref)}
          </Link>
          <nav aria-label="Review list navigation" className="ml-auto flex items-center gap-2 text-xs">
            {neighbors.previous ? <Link prefetch={false} aria-label={`Previous ticker ${neighbors.previous}`} href={detailHref(neighbors.previous)} className="inline-flex min-h-10 items-center gap-1 rounded border border-[var(--border)] px-2"><ArrowLeft className="h-3.5 w-3.5" />Previous</Link> : null}
            {neighbors.index >= 0 ? <span className="text-[var(--fg-faint)]">{neighbors.index + 1} / {neighbors.count}</span> : null}
            {neighbors.next ? <Link prefetch={false} aria-label={`Next ticker ${neighbors.next}`} href={detailHref(neighbors.next)} className="inline-flex min-h-10 items-center gap-1 rounded border border-[var(--border)] px-2">Next<ArrowRight className="h-3.5 w-3.5" /></Link> : null}
          </nav>
        </div>
        <div className="flex items-start gap-4 flex-wrap">
          <WatchStar ticker={row.ticker} className="mt-1.5 h-6 w-6" />
          <div className="flex items-baseline gap-3 flex-wrap">
            <span className="text-3xl font-semibold font-mono tracking-tight">{row.ticker}</span>
            <span className="text-xl font-mono text-[var(--fg-muted)] tnum">{fmtPrice(row.price)}</span>
            <span
              className="text-sm font-mono tnum"
              style={{ color: row.distance_to_52w_high_pct != null && row.distance_to_52w_high_pct > -2 ? "var(--green)" : "var(--fg-muted)" }}
            >
              {fmtPct(row.distance_to_52w_high_pct)} from 52w high
            </span>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Badge variant={actionabilityVariant(row.actionability)}>{row.actionability.replace(/_/g, " ")}</Badge>
            <TradeStatusBadge tradePlan={tradePlan} size="md" />
            {row.sector && <Badge variant="neutral">{row.sector}</Badge>}
          </div>
          <div className="ml-auto"><SignalBadges row={row} /></div>
        </div>
        {row.actionability_reason && (
          <div className="mt-2 text-xs text-[var(--fg-faint)] font-mono">{row.actionability_reason}</div>
        )}
        {stageOnly && !swingOnly && (
          <div className="mt-2 text-xs text-[var(--fg-muted)]">Stage-only — classified in the full universe, not a scored candidate this run.</div>
        )}
        {swingOnly ? <p className="mt-2 text-xs text-[var(--fg-muted)]">Unscored Swing research · this stock is outside the weekly ranked candidates. No weekly score or trade plan is available.</p> : null}
        {detailQuality?.prices?.status && detailQuality.prices.status !== "fresh" ? <p role="status" className="mt-2 text-xs text-[var(--yellow)]">Price source: {detailQuality.prices.status} · last observation {detailQuality.prices.observed_at ?? "unknown"}. Review this date before using the displayed entry or risk levels.</p> : null}
        {detailQuality ? <details className="mt-2 text-xs text-[var(--fg-muted)]"><summary className="cursor-pointer py-1">Source dates and data quality</summary><dl className="mt-2 grid gap-2 sm:grid-cols-3">{Object.entries(detailQuality).map(([key, item]) => <div key={key}><dt className="capitalize">{key}</dt><dd>{item.status.replace(/_/g, " ")} · {item.observed_at ?? "date unknown"}{item.event_date ? ` · event ${item.event_date}` : ""}</dd></div>)}</dl></details> : null}
        {detailQ.data?.tracking ? <p className="mt-2 text-xs text-[var(--fg-faint)]">Candidate first seen {detailQ.data.tracking.first_seen} · last observed {detailQ.data.tracking.last_seen} · {detailQ.data.tracking.consecutive_sessions} consecutive candidate sessions at that observation · phase recorded since {detailQ.data.tracking.phase_started}. This is scan history, not the start date of the market trend.</p> : null}
      </div>

      <div className="shrink-0 px-3 lg:px-6"><TickerStageDetails key={date + ticker} date={date} ticker={ticker} /></div>

      {/* Body */}
      <div data-detail-body className="p-2 sm:p-4 lg:flex-1 lg:min-h-0 lg:overflow-hidden lg:p-6">
        <div className="grid grid-cols-1 gap-4 lg:h-full lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_minmax(340px,400px)] lg:items-start">
          {/* Chart */}
          <section data-detail-chart-slot className="order-1 h-[clamp(400px,65dvh,640px)] min-w-0 lg:h-full lg:min-h-0">
          <div ref={chartPanelRef} data-detail-chart-frame data-chart-fullscreen={chartFullscreen ? "true" : "false"} role={chartFullscreen ? "dialog" : undefined} aria-modal={chartFullscreen || undefined} aria-label={chartFullscreen ? `${row.ticker} fullscreen chart` : undefined} tabIndex={chartFullscreen ? -1 : undefined} className={cn("h-full min-h-0", chartFullscreen && "fixed inset-0 z-[90] h-[100dvh] bg-[var(--surface-0)] p-1 [padding-top:env(safe-area-inset-top)] [padding-bottom:env(safe-area-inset-bottom)]")}>
          <Card className={cn("h-full min-h-0 p-1.5 lg:p-3", chartFullscreen && "rounded-none border-0")}>
            <div className="flex h-full min-h-0 flex-col">
              {chartFullscreen ? <div className="mb-1 flex min-h-11 items-center gap-2 border-b border-[var(--border)] px-1"><span className="min-w-0 flex-1 font-mono text-sm font-semibold">{row.ticker} <span className="font-normal text-[var(--fg-muted)]">{fmtPrice(row.price)}</span></span><TradeStatusBadge tradePlan={tradePlan} size="sm" />{neighbors.previous ? <Link prefetch={false} aria-label={`Previous ticker ${neighbors.previous}`} href={detailHref(neighbors.previous)} className="inline-flex h-11 w-11 items-center justify-center"><ArrowLeft className="h-4 w-4" /></Link> : null}{neighbors.next ? <Link prefetch={false} aria-label={`Next ticker ${neighbors.next}`} href={detailHref(neighbors.next)} className="inline-flex h-11 w-11 items-center justify-center"><ArrowRight className="h-4 w-4" /></Link> : null}</div> : null}
              <div className={cn("mb-1 flex min-w-0 items-center gap-1.5", chartFullscreen ? "flex" : "lg:hidden")} role="group" aria-label="Mobile chart controls">
                <button type="button" aria-pressed={weekly} aria-label="Weekly structure" title="Weekly structure" onClick={() => { setWeekly(true); setChartRange(hasExtendedWeekly ? "10y" : "5y"); }} className={cn("h-11 min-w-11 rounded border px-2 text-xs", weekly ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>W</button>
                <button type="button" aria-pressed={!weekly} aria-label="Daily timing" title="Daily timing" onClick={() => { setWeekly(false); setChartRange("1y"); }} className={cn("h-11 min-w-11 rounded border px-2 text-xs", !weekly ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>D</button>
                <select aria-label="Chart range" value={chartRange} onChange={e => setChartRange(e.target.value as ChartRange)} className="h-11 min-w-0 flex-1 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 text-xs">
                  {(IS_SNAPSHOT_PREVIEW ? CHART_RANGE_SEGMENTS.filter(range => range.id !== "20y" && (range.id !== "10y" || weekly && hasExtendedWeekly)) : CHART_RANGE_SEGMENTS).map(range => <option key={range.id} value={range.id}>{range.id === "max" && IS_SNAPSHOT_PREVIEW ? "All" : range.label}</option>)}
                </select>
                <button type="button" aria-label="Chart options" aria-haspopup="dialog" onClick={() => setChartOptionsOpen(true)} className="inline-flex h-11 shrink-0 items-center gap-1 rounded border border-[var(--border)] px-2 text-xs"><SlidersHorizontal className="h-3.5 w-3.5" />Opcije{mobileEditing && <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" />}</button>
                <button type="button" aria-label={chartFullscreen ? "Exit fullscreen chart" : "Open fullscreen chart"} data-exit-chart-fullscreen={chartFullscreen || undefined} title={chartFullscreen ? "Exit fullscreen chart" : "Fullscreen chart"} onClick={() => chartFullscreen ? closeChartFullscreen() : setChartFullscreen(true)} className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded border border-[var(--border)]">{chartFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}</button>
              </div>
              <div className={cn("mb-2 flex-wrap items-center justify-between gap-2", chartFullscreen ? "hidden" : "hidden lg:flex")}>
                <span className="text-xs font-mono text-[var(--fg-faint)]">{bars.length > 0 ? `${bars.length} ${weekly ? "weekly" : "daily"} bars · ${bars[0].time} – ${bars.at(-1)?.time}` : "Price history"}</span>
                <div className="flex flex-wrap gap-2" role="group" aria-label="Chart review context"><button type="button" aria-pressed={weekly} onClick={() => { setWeekly(true); setChartRange(hasExtendedWeekly ? "10y" : "5y"); }} className={cn("min-h-10 rounded border px-3 text-xs", weekly ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>Weekly structure</button><button type="button" aria-pressed={!weekly} onClick={() => { setWeekly(false); setChartRange("1y"); }} className={cn("min-h-10 rounded border px-3 text-xs", !weekly ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>Daily timing</button></div>
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setWeekly((v) => !v)}
                    aria-pressed={weekly}
                    title="Toggle weekly candles"
                    className={cn(
                      "min-h-10 rounded px-2 py-1 text-xs font-mono transition-colors",
                      weekly
                        ? "bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                        : "border border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
                    )}
                  >
                    {weekly ? "W" : "D"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowRs((v) => !v)}
                    aria-pressed={showRs}
                    title="Toggle relative-strength line vs SPY"
                    className={cn(
                      "rounded px-2 py-1 text-xs font-mono transition-colors",
                      showRs
                        ? "bg-[#2dd4bf] text-black"
                        : "border border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
                    )}
                  >
                    RS
                  </button>
                  <button
                    type="button"
                    onClick={() => setLogScale((v) => !v)}
                    aria-pressed={logScale}
                    title="Toggle logarithmic price scale"
                    className={cn(
                      "rounded px-2 py-1 text-xs font-mono transition-colors",
                      logScale
                        ? "bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                        : "border border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
                    )}
                  >
                    LOG
                  </button>
                  <button type="button" aria-label="Chart drawing tools" aria-haspopup="dialog" onClick={() => setDrawToolsOpen(true)} className={cn("inline-flex min-h-11 items-center gap-1.5 rounded border px-2 text-xs md:hidden", drawTool === "cursor" ? "border-[var(--border)] text-[var(--fg-muted)]" : "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]")}><ActiveDrawIcon className="h-3.5 w-3.5" />Alati<span className="max-w-24 truncate text-[10px]">· {activeDrawTool.title.split(" — ")[0]}</span></button>
                  <div className="hidden max-w-full flex-wrap items-center gap-0.5 rounded border border-[var(--border)] p-0.5 md:flex" role="group" aria-label="Drawing tools saved in this browser" title="Drawings are saved only in this browser">
                    {DRAW_TOOLS.map(({ id, icon: Icon, title }) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setDrawTool(id)}
                        aria-pressed={drawTool === id}
                        title={title}
                        className={cn(
                          "inline-flex min-h-9 min-w-9 items-center justify-center rounded-[var(--radius-sm)] p-1 transition-colors",
                          drawTool === id
                            ? "bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                            : "text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-3)]"
                        )}
                      >
                        <Icon className="h-3.5 w-3.5" />
                      </button>
                    ))}
                  </div>
                  <button type="button" aria-label="Chart levels and labels" aria-haspopup="dialog" onClick={() => setLevelsOpen(true)} className="inline-flex min-h-11 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-xs text-[var(--fg-muted)]"><Layers className="h-3.5 w-3.5" />Razine</button>
                  <SegmentedControl segments={IS_SNAPSHOT_PREVIEW ? CHART_RANGE_SEGMENTS.filter((range) => range.id !== "20y" && (range.id !== "10y" || weekly && hasExtendedWeekly)).map((range) => range.id === "max" ? { ...range, label: "All" } : range) : CHART_RANGE_SEGMENTS} value={chartRange} onChange={setChartRange} />
                  {IS_SNAPSHOT_PREVIEW && <span className="px-1 text-[10px] text-[var(--fg-faint)]">Snapshot cap: {weekly && hasExtendedWeekly ? "10Y weekly" : "5Y"}. New listings may have less.</span>}
                </div>
              </div>
              {showRs && spyQ.error ? <p role="status" className="mb-2 text-xs text-[var(--yellow)]">SPY comparison unavailable; RS overlay cannot be shown. <button type="button" onClick={() => spyQ.refetch()} className="underline">Retry benchmark</button></p> : null}
              <div data-detail-chart-plot className="min-h-0 flex-1">
            {bars.length > 0 ? (
              <TickerChart
                bars={bars}
                interactionMode={desktopDetail || chartFullscreen ? "chart" : "page"}
                compactVolume={!desktopDetail}
                labelMode={resolvedLabelMode}
                triggerLevel={triggerReference}
                tacticalStopLevel={tacticalStop}
                structuralInvalidationLevel={structuralInvalidation}
                weeklyMode={weekly}
                weeklySupportLevel={weeklySupportLevel}
                weeklyStructuralStopLevel={weeklyStructuralStopLevel}
                logScale={logScale}
                rsLine={rsLineData}
                emaCrossBarsSince={
                  weekly
                    ? null
                    : ((detailQ.data?.setups?.ema_cross?.raw_features?.["daily_bars_since_ema_cross_up"] as number | null | undefined) ?? null)
                }
                accumulationOverlay={weekly ? null : accumulationOverlay}
                renderOverlay={(chartApi) => (
                  <ChartDrawingLayer
                    api={chartApi}
                    ticker={tickerUpper}
                    bars={bars}
                    tool={drawTool}
                    onSetTool={setDrawTool}
                    editable={desktopDetail || chartFullscreen || mobileEditing}
                  />
                )}
              />
            ) : (
              <div className="grid h-full min-h-[200px] place-items-center text-sm text-[var(--fg-muted)]">{ohlcvQ.error ? <ErrorState title="Chart data unavailable" message="The selected snapshot could not provide this price history. Your saved drawings and review remain in this browser." onRetry={() => ohlcvQ.refetch()} /> : ohlcvQ.isLoading ? "Loading chart…" : "No price bars available in this snapshot."}</div>
            )}
              </div>
              <div className={cn("mt-1 flex items-center justify-between gap-2 px-1 text-[10px] text-[var(--fg-faint)]", chartFullscreen ? "hidden" : "lg:hidden")}><span>{bars.length ? `${bars[0].time} – ${bars.at(-1)?.time}` : "Price history"}{mobileEditing ? ` · ${activeDrawTool.title.split(" — ")[0]}` : " · swipe up/down to scroll"}</span>{mobileEditing ? <button type="button" onClick={() => { setMobileEditing(false); setDrawTool("cursor"); }} className="min-h-11 shrink-0 rounded border border-[var(--border)] px-2 text-xs">Završi uređivanje</button> : null}</div>
              {myDrawings.length > 0 && (
                <div className={cn("mt-2 flex-wrap items-center gap-1.5 text-[11px]", chartFullscreen ? "hidden" : "hidden lg:flex")}>
                  <span className="text-[var(--fg-faint)]">Drawings · this browser:</span>
                  {myDrawings.map((d) => {
                    const activeAlert = drawingAlerts.find((a) => a.drawing_id === d.id);
                    return (
                      <span
                        key={d.id}
                        title={
                          activeAlert
                            ? `Personal condition — ${activeAlert.operator.replace(/_/g, " ")}; manual checks in Alerts`
                            : "Drawing only — open the drawing menu to save a personal condition"
                        }
                        className={cn(
                          "inline-flex items-center gap-1 rounded-[var(--radius-sm)] border px-1.5 py-0.5",
                          activeAlert
                            ? "border-[var(--border)] bg-[var(--surface-1)]"
                            : "border-dashed border-[var(--border)] bg-transparent text-[var(--fg-faint)]"
                        )}
                      >
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{
                            background: !activeAlert
                              ? "var(--fg-faint)"
                              : activeAlert.operator === "crossing_up"
                                ? "var(--green)"
                                : activeAlert.operator === "crossing_down"
                                  ? "var(--red)"
                                  : "#d89614",
                          }}
                        />
                        {d.type}
                        {activeAlert && <span className="text-[var(--fg-muted)]">· {activeAlert.operator.replace(/_/g, " ")}</span>}
                        <button
                          type="button"
                          onClick={() => d.id && removeDrawing(d.id)}
                          title="Delete this drawing"
                          className="text-[var(--fg-faint)] hover:text-[var(--red)]"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </span>
                    );
                  })}
                </div>
              )}
            </div>
          </Card>
          </div>
          </section>

          {/* Right rail */}
          <div className="order-2 min-w-0 space-y-4 lg:h-full lg:min-h-0 lg:overflow-y-auto lg:pr-1">
            <div data-detail-summary className="rounded border border-[var(--border)] bg-[var(--surface-1)] p-3 lg:hidden">
              <div className="grid grid-cols-3 gap-x-3 gap-y-3 text-xs">
                <Stat label="RS">{row.rs_rating != null ? Math.round(row.rs_rating) : "—"}</Stat>
                <Stat label={swingOnly ? "YTD" : "Score"}>{swingOnly ? fmtPct(swing?.ytdReturnPct) : stageOnly ? "—" : fmtScore(row.score)}</Stat>
                <Stat label={swingOnly ? "RVOL20" : "RVOL"}>{(swingOnly ? swing?.rvol20 : row.rvol_today) != null ? `${(swingOnly ? swing!.rvol20! : row.rvol_today!).toFixed(2)}×` : "—"}</Stat>
                <Stat label="Trigger">{fmtPrice(triggerReference)}</Stat><Stat label="Invalidacija">{fmtPrice(structuralInvalidation)}</Stat><Stat label="Stop">{fmtPrice(tacticalStop)}</Stat>
              </div>
            </div>
            <MobileDetailSection id="ticker-trade-plan" title="Trade plan" summary={<TradeStatusBadge tradePlan={tradePlan} size="sm" />}>
            <TradeReadinessCard tradePlan={tradePlan} bars={bars} />
            {!swingOnly ? <Card><div className="p-4"><RiskRewardCalculator tradePlan={tradePlan} /></div></Card> : null}
            </MobileDetailSection>
            <MobileDetailSection id="ticker-notes-alerts" title="Bilješke i alerti" summary={suggestedAlerts.length ? `${suggestedAlerts.length} predloženih uvjeta · samo u pregledniku` : "Osobni pregled · samo u pregledniku"}>
            <PersonalReviewCard key={tickerUpper} ticker={tickerUpper} date={date} />
            {suggestedAlerts.length > 0 ? <SuggestedAlertsPanel alerts={suggestedAlerts} store={alertStore} onSavePrice={savePrice} onSaveScreen={saveScreen} onRemove={removeAlert} /> : null}
            </MobileDetailSection>
            <MobileDetailSection id="ticker-fundamentals" title="Fundamentali" summary="Growth · Value · izvori i datumi">
            <PrivateFundamentalsCard key={`fundamentals:${tickerUpper}`} ticker={tickerUpper} date={date} />
            </MobileDetailSection>
            <MobileDetailSection id="ticker-technical" title="Setup i tehnika" summary={setupLabel(row.primary_setup)}>

            {(row.ma_cluster_research != null || row.ma_cluster_score != null || row.primary_setup === "ma_cluster_volume_breakout") && (
              <MAClusterResearchCard profile={row.ma_cluster_research} />
            )}

            {/* AI verdict */}
            {ai ? (
              <Card>
                <CardHeader
                  title={<span className="inline-flex items-center gap-1.5"><Sparkles className="h-3.5 w-3.5" /> AI Verdict {ai.overall_rank != null && <span className="text-[var(--accent-strong)]">#{ai.overall_rank}</span>}</span>}
                />
                <div className="p-4 space-y-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    {ai.verdict && <Badge variant={VERDICT_VARIANT[ai.verdict] ?? "neutral"}>{ai.verdict.replace(/_/g, " ")}</Badge>}
                    {ai.ideal_entry_style && (
                      <span className="text-xs font-mono" style={{ color: ENTRY_STYLE_COLOR[ai.ideal_entry_style] ?? "var(--fg)" }}>
                        {ai.ideal_entry_style.replace(/_/g, " ")}
                      </span>
                    )}
                    {ai.confidence_level && <span className="text-xs text-[var(--fg-faint)]">confidence: <span className="text-[var(--fg-muted)]">{ai.confidence_level}</span></span>}
                  </div>
                  {ai.short_comment && <p className="text-[13px] leading-relaxed">{ai.short_comment}</p>}
                  {(ai.institutional_read || ai.confirmation_signal || ai.thesis_breaker) && (
                    <div className="space-y-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2 text-xs">
                      {ai.institutional_read && (
                        <FootprintLine label="Inst read">{ai.institutional_read}</FootprintLine>
                      )}
                      {ai.confirmation_signal && (
                        <FootprintLine label="Confirm">{ai.confirmation_signal}</FootprintLine>
                      )}
                      {ai.thesis_breaker && (
                        <FootprintLine label="Wrong if">{ai.thesis_breaker}</FootprintLine>
                      )}
                    </div>
                  )}
                  {ai.bullish_factors.length > 0 && (
                    <FactorList title="Bullish" tone="var(--green)" sign="+" items={ai.bullish_factors} />
                  )}
                  {ai.warning_factors.length > 0 && (
                    <FactorList title="Warnings" tone="var(--yellow)" sign="!" items={ai.warning_factors} />
                  )}
                  {ai.risk_reward && (
                    <div className="flex gap-4 text-xs pt-1">
                      <span title="AI-generated legacy level; not used by the position-sizing calculator">AI stop (nije za sizing): <span className="font-mono text-[var(--red)]">{fmtPrice(ai.risk_reward.stop_level as number)}</span></span>
                      <span>Target: <span className="font-mono text-[var(--green)]">{fmtPrice(ai.risk_reward.first_target as number)}</span></span>
                      <span>R:R: <span className="font-mono">{ai.risk_reward.ratio != null ? (ai.risk_reward.ratio as number).toFixed(2) : "—"}</span></span>
                    </div>
                  )}
                </div>
              </Card>
            ) : (
              !stageOnly && (
                <Card><div className="p-4 text-xs text-[var(--fg-faint)]">Not in AI top-N for this run.</div></Card>
              )
            )}

            {/* Key stats */}
            {swing ? <Card><CardHeader title="Swing · EOD metrics" /><div className="grid grid-cols-2 gap-x-4 gap-y-2.5 p-4 text-xs">
              <Stat label="Session">{swing.asOf ?? "Unavailable"}</Stat><Stat label="Security">{swing.securityType}</Stat>
              <Stat label="Daily return">{fmtPct(swing.return1dPct)}</Stat><Stat label="Opening gap">{fmtPct(swing.gapPct)}</Stat>
              <Stat label="RVOL20" title="Current volume / average volume of the previous 20 completed sessions">{swing.rvol20 == null ? "—" : `${swing.rvol20.toFixed(2)}×`}</Stat>
              <Stat label="Average $20" title="Mean close × volume of previous 20 completed sessions">{fmtDollarVol(swing.avgDollarVolume20)}</Stat>
              <Stat label="YTD">{fmtPct(swing.ytdReturnPct)}</Stat><Stat label="New 52-week high">{swing.new52WeekHigh == null ? "—" : swing.new52WeekHigh ? "Yes" : "No"}</Stat>
              <Stat label="StockScout Beta252 vs SPY" title="252 aligned daily returns versus SPY. No shorter fallback.">{swing.beta252SPY == null ? "—" : swing.beta252SPY.toFixed(2)}</Stat>
            </div>{Object.keys(swing.quality.unavailableMetrics ?? {}).length ? <details className="px-4 pb-4 text-xs text-[var(--fg-muted)]"><summary className="min-h-11 cursor-pointer py-3">Unavailable metrics</summary>{Object.entries(swing.quality.unavailableMetrics ?? {}).map(([key, value]) => <p key={key}>{key}: {value}</p>)}</details> : null}</Card> : null}
            {!swingOnly ? <Card>
              <CardHeader title="Key stats" />
              <div className="grid grid-cols-2 gap-x-4 gap-y-2.5 p-4 text-xs">
                <Stat label="Score">{fmtScore(row.score)}</Stat>
                <Stat label="RS Rating" title={METRIC_TOOLTIPS.rs_rating}>{row.rs_rating != null ? Math.round(row.rs_rating) : "—"}</Stat>
                <Stat label="Primary setup">{setupLabel(row.primary_setup)}</Stat>
                <Stat label="Accum score" title={METRIC_TOOLTIPS.accumulation_score}>{fmtScore(row.accumulation_score)}</Stat>
                <Stat label="Long base" title={METRIC_TOOLTIPS.long_base}>{fmtScore(row.long_base_score)}</Stat>
                <Stat label="RWB squeeze" title={METRIC_TOOLTIPS.rwb_squeeze}>{fmtScore(row.rwb_squeeze_score)}</Stat>
                <Stat label="EMA launch" title={METRIC_TOOLTIPS.ema_stack_launch}>{fmtScore(row.ema_stack_launch_score)}</Stat>
                <Stat label="Launch 30W">{row.launch_30w_slope_state ? `${row.launch_30w_slope_state} ${fmtPct(row.launch_30w_slope_pct)}` : "--"}</Stat>
                <Stat label="Accum (U/D)" title={METRIC_TOOLTIPS.up_down_vol}>{row.up_down_vol_ratio_50d != null ? row.up_down_vol_ratio_50d.toFixed(2) : "—"}</Stat>
                <Stat label="Phase">{(row.long_base_phase ?? row.accumulation_phase)?.replace(/_/g, " ") ?? "—"}</Stat>
                <Stat label="Demand/Supply" title={METRIC_TOOLTIPS.demand_supply}>{row.demand_supply_ratio != null ? row.demand_supply_ratio.toFixed(2) : "—"}</Stat>
                <Stat label="RS 3m">{fmtPct(row.rs_score_3m)}</Stat>
                <Stat label="RS 6m">{fmtPct(row.rs_score_6m)}</Stat>
                <Stat label="ADR %" title="20-day average daily range % (volatility)">{fmtPct(row.adr_pct)}</Stat>
                <Stat label="Return 1m">{fmtPct(row.ret_1m_pct)}</Stat>
                <Stat label="Return 3m">{fmtPct(row.ret_3m_pct)}</Stat>
                <Stat label="Return 6m">{fmtPct(row.ret_6m_pct)}</Stat>
                <Stat label="RVOL" title="Latest volume vs 50-day average">{row.rvol_today != null ? row.rvol_today.toFixed(2) : "—"}</Stat>
                <Stat label="$ Vol 50d">{fmtDollarVol(row.avg_dollar_volume_50d)}</Stat>
                <Stat label="Float" title={METRIC_TOOLTIPS.float_shares}>{fmtShares(row.float_shares)}</Stat>
                <Stat label="Short % float" title={METRIC_TOOLTIPS.short_pct_float}>{row.short_pct_float != null ? `${row.short_pct_float.toFixed(1)}%` : "—"}</Stat>
                <Stat label="Next earnings">{row.next_earnings_date ?? "—"}</Stat>
                <Stat label="Ulazni trigger">{fmtPrice(triggerReference)}</Stat>
                <Stat label="Strukturna invalidacija">{fmtPrice(structuralInvalidation)}</Stat>
              </div>
            </Card> : null}


            {rwbSetup && row.rwb_squeeze_score != null && (
              <Card>
                <CardHeader
                  title={<span className="inline-flex items-center gap-1.5" title={METRIC_TOOLTIPS.rwb_squeeze}><Zap className="h-3.5 w-3.5" /> RWB Squeeze Thrust</span>}
                />
                <div className="p-4 space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
                    <Stat label="Score" title={METRIC_TOOLTIPS.rwb_squeeze}>{fmtScore(row.rwb_squeeze_score)}</Stat>
                    <Stat label="Phase">{row.rwb_squeeze_phase?.replace(/_/g, " ") ?? "--"}</Stat>
                    <Stat label="RWB state">{row.weekly_rwb_state ?? "--"}</Stat>
                    <Stat label="Band width" title={METRIC_TOOLTIPS.rwb_band_width}>{fmtPct(row.weekly_rwb_band_width_pct)}</Stat>
                    <Stat label="Short width">{fmtPct(row.weekly_short_group_width_pct)}</Stat>
                    <Stat label="Long width">{fmtPct(row.weekly_long_group_width_pct)}</Stat>
                    <Stat label="RWB spread">{fmtPct(row.weekly_rwb_spread_pct)}</Stat>
                    <Stat label="30W slope">{fmtPct(row.weekly_30w_slope_pct)}</Stat>
                    <Stat label="Above band">{row.price_above_rwb_band ? "yes" : "no"}</Stat>
                    <Stat label="Thrust rel vol" title={METRIC_TOOLTIPS.rwb_thrust}>{row.rwb_thrust_rel_volume != null ? row.rwb_thrust_rel_volume.toFixed(2) : "--"}</Stat>
                    <Stat label="Close location">{row.rwb_thrust_close_location != null ? row.rwb_thrust_close_location.toFixed(2) : "--"}</Stat>
                    <Stat label="Prior attempts" title={METRIC_TOOLTIPS.rwb_prior_attempts}>{row.prior_rwb_thrust_attempts ?? "--"}</Stat>
                    <Stat label="Trendline">{row.weekly_trendline_breakout ? "yes" : "no"}</Stat>
                    <Stat label="Extension">{fmtPct(row.rwb_extension_above_band_pct)}</Stat>
                  </div>
                  <p className="leading-relaxed text-[var(--fg-muted)]">
                    {rwbNarrative(row.rwb_squeeze_phase, row.rwb_thrust_rel_volume, row.prior_rwb_thrust_attempts)}
                  </p>
                  <div className="space-y-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2">
                    <FootprintLine label="Confirm">
                      {triggerReference != null
                        ? `Close above ${fmtPrice(triggerReference)} with high weekly relative volume, strong close location, and RS follow-through.`
                        : "High-volume weekly close above the RWB band with RS follow-through."}
                    </FootprintLine>
                    <FootprintLine label="Invalidation">
                      {structuralInvalidation != null
                        ? `Close below the structural invalidation at ${fmtPrice(structuralInvalidation)} or a failed thrust back under the EMA band.`
                        : "Failed thrust back under the EMA band or loss of the 30-week SMA context."}
                    </FootprintLine>
                  </div>
                </div>
              </Card>
            )}

            {emaStackSetup && row.ema_stack_launch_score != null && (
              <Card>
                <CardHeader
                  title={<span className="inline-flex items-center gap-1.5" title={METRIC_TOOLTIPS.ema_stack_launch}><Zap className="h-3.5 w-3.5" /> EMA Stack Launch</span>}
                />
                <div className="p-4 space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
                    <Stat label="Score" title={METRIC_TOOLTIPS.ema_stack_launch}>{fmtScore(row.ema_stack_launch_score)}</Stat>
                    <Stat label="Phase">{row.ema_stack_phase?.replace(/_/g, " ") ?? "--"}</Stat>
                    <Stat label="Coil date" title={METRIC_TOOLTIPS.ema_stack_coil}>{row.recent_coil_date ?? "--"}</Stat>
                    <Stat label="Coil score">{fmtScore(row.recent_coil_score)}</Stat>
                    <Stat label="Long comp">{fmtScore(row.long_ema_compression_score)}</Stat>
                    <Stat label="Short comp">{fmtScore(row.short_ema_compression_score)}</Stat>
                    <Stat label="Relationship">{fmtScore(row.ema_stack_relationship_score)}</Stat>
                    <Stat label="Thrust" title={METRIC_TOOLTIPS.ema_stack_thrust}>{fmtScore(row.ema_stack_thrust_score)}</Stat>
                    <Stat label="Stack width">{fmtPct(row.weekly_stack_width_pct)}</Stat>
                    <Stat label="Short width">{fmtPct(row.weekly_short_ema_width_pct)}</Stat>
                    <Stat label="Long width">{fmtPct(row.weekly_long_ema_width_pct)}</Stat>
                    <Stat label="30W slope">{row.launch_30w_slope_state ? `${row.launch_30w_slope_state} ${fmtPct(row.launch_30w_slope_pct)}` : "--"}</Stat>
                    <Stat label="Rel vol">{row.current_thrust_rel_volume != null ? row.current_thrust_rel_volume.toFixed(2) : "--"}</Stat>
                    <Stat label="Prior pressure">{fmtScore(row.prior_pressure_score)}</Stat>
                    <Stat label="Extension">{fmtPct(row.extension_above_stack_pct)}</Stat>
                  </div>
                  <p className="leading-relaxed text-[var(--fg-muted)]">
                    {emaStackNarrative(row.ema_stack_phase, row.recent_coil_bars_ago, row.current_thrust_rel_volume)}
                  </p>
                  <div className="space-y-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2">
                    <FootprintLine label="Confirm">
                      {triggerReference != null
                        ? `Weekly close above ${fmtPrice(triggerReference)} or follow-through that holds the reclaimed EMA stack.`
                        : "Weekly high-volume close through the EMA stack, then follow-through that holds the reclaimed zone."}
                    </FootprintLine>
                    <FootprintLine label="Invalidation">
                      {structuralInvalidation != null
                        ? `Close below the structural invalidation at ${fmtPrice(structuralInvalidation)} or a failed ignition back under the coil zone.`
                        : "Failed ignition back under the coil zone or a high-volume reversal through support."}
                    </FootprintLine>
                  </div>
                </div>
              </Card>
            )}

            {row.accumulation_score != null && (
              <Card>
                <CardHeader
                  title={<span className="inline-flex items-center gap-1.5"><Radar className="h-3.5 w-3.5" /> Accumulation Footprint</span>}
                />
                <div className="p-4 space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
                    <Stat label="Footprint" title={METRIC_TOOLTIPS.footprint}>{fmtScore(row.institutional_footprint_score)}</Stat>
                    <Stat label="Base quality" title={METRIC_TOOLTIPS.base_quality}>{fmtScore(row.base_quality_score)}</Stat>
                    <Stat label="SMA compression" title={METRIC_TOOLTIPS.sma_compression}>{fmtPct(row.sma_compression_pct)}</Stat>
                    <Stat label="Vol events">{row.support_volume_events ?? "—"}</Stat>
                    <Stat label="Base length">{row.base_length_bars != null ? `${row.base_length_bars} bars` : "—"}</Stat>
                    <Stat label="Base depth">{fmtPct(row.base_depth_pct)}</Stat>
                    <Stat label="Dry-up">{row.dryup_after_accumulation ? "yes" : "no"}</Stat>
                    <Stat label="Focus score">{fmtScore(row.focus_score)}</Stat>
                  </div>
                  <p className="leading-relaxed text-[var(--fg-muted)]">
                    {footprintNarrative(row.accumulation_phase, row.support_volume_events, row.dryup_after_accumulation)}
                  </p>
                  <div className="space-y-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2">
                    <FootprintLine label="Confirm">
                      {triggerReference != null
                        ? `Close above ${fmtPrice(triggerReference)} with expanding volume, or RS making a fresh high before price.`
                        : "Close through the base pivot with expanding volume, or RS making a fresh high before price."}
                    </FootprintLine>
                    <FootprintLine label="Invalidation">
                      {structuralInvalidation != null
                        ? `Close below the structural invalidation at ${fmtPrice(structuralInvalidation)} or repeated high-volume supply inside the base.`
                        : "Close below base support or repeated high-volume supply inside the base."}
                    </FootprintLine>
                  </div>
                </div>
              </Card>
            )}

            {row.long_base_score != null && (
              <Card>
                <CardHeader
                  title={<span className="inline-flex items-center gap-1.5" title={METRIC_TOOLTIPS.long_base}><Layers className="h-3.5 w-3.5" /> Long Base Launch</span>}
                />
                <div className="p-4 space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
                    <Stat label="Score" title={METRIC_TOOLTIPS.long_base}>{fmtScore(row.long_base_score)}</Stat>
                    <Stat label="Phase">{row.long_base_phase?.replace(/_/g, " ") ?? "—"}</Stat>
                    <Stat label="Demand spikes">{row.demand_spike_count ?? "—"}</Stat>
                    <Stat label="Quiet pullbacks">{row.low_volume_pullback_count ?? "—"}</Stat>
                    <Stat label="Demand/Supply" title={METRIC_TOOLTIPS.demand_supply}>{row.demand_supply_ratio != null ? row.demand_supply_ratio.toFixed(2) : "—"}</Stat>
                    <Stat label="Dry-up near pivot" title={METRIC_TOOLTIPS.dryup_near_pivot}>{row.dryup_near_pivot ? "yes" : "no"}</Stat>
                    <Stat label="Weekly base">{row.weekly_base_length_bars != null ? `${row.weekly_base_length_bars} wks` : "—"}</Stat>
                    <Stat label="Monthly base">{row.monthly_base_length_bars != null ? `${row.monthly_base_length_bars} mos` : "—"}</Stat>
                    <Stat label="Support hold">{row.support_hold_after_demand ? "yes" : "no"}</Stat>
                    <Stat label="Guppy state">{row.guppy_compression_state?.replace(/_/g, " ") ?? "—"}</Stat>
                    <Stat label="RS turning">{row.rs_turning_up ? "yes" : "no"}</Stat>
                  </div>
                  <p className="leading-relaxed text-[var(--fg-muted)]">
                    {longBaseNarrative(row.long_base_phase, row.demand_spike_count, row.low_volume_pullback_count, row.dryup_near_pivot)}
                  </p>
                  <div className="space-y-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2">
                    <FootprintLine label="Confirm">
                      {triggerReference != null
                        ? `Close above ${fmtPrice(triggerReference)} with weekly volume expansion and RS confirmation.`
                        : "Close above the weekly base pivot with volume expansion and RS confirmation."}
                    </FootprintLine>
                    <FootprintLine label="Invalidation">
                      {structuralInvalidation != null
                        ? `Close below the structural invalidation at ${fmtPrice(structuralInvalidation)} or a high-volume breakdown back into the base.`
                        : "Close below weekly base support or a high-volume breakdown back into the base."}
                    </FootprintLine>
                  </div>
                </div>
              </Card>
            )}


            {Object.keys(setups ?? {}).length > 0 && (
              <Card><div className="p-4"><SetupBreakdownTable setups={setups} /></div></Card>
            )}

            {reasons.length > 0 && (
              <Card>
                <CardHeader title="Score reasons" />
                <ul className="p-4 text-xs space-y-1 text-[var(--fg-muted)]">
                  {reasons.map((r, i) => <li key={i}>· {r.text}</li>)}
                </ul>
              </Card>
            )}
            </MobileDetailSection>
            <div className="lg:hidden"><MobileDetailSection id="ticker-sources" title="Izvori i povijest" summary={detailQuality?.prices?.observed_at ?? date.slice(0, 10)}>
              <div className="flex flex-wrap items-center gap-2 text-xs"><span>{row.sector ?? "Sector unavailable"}</span><span>{fmtPct(row.distance_to_52w_high_pct)} from 52w high</span><SignalBadges row={row} /></div>
              {row.actionability_reason ? <p className="text-xs text-[var(--fg-muted)]">{row.actionability_reason}</p> : null}
              {detailQuality ? <dl className="space-y-2 text-xs">{Object.entries(detailQuality).map(([key, item]) => <div key={key}><dt className="capitalize text-[var(--fg-muted)]">{key}</dt><dd>{item.status.replace(/_/g, " ")} · {item.observed_at ?? "date unknown"}{item.event_date ? ` · event ${item.event_date}` : ""}</dd></div>)}</dl> : null}
              {detailQ.data?.tracking ? <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Candidate first seen {detailQ.data.tracking.first_seen} · last observed {detailQ.data.tracking.last_seen} · {detailQ.data.tracking.consecutive_sessions} consecutive candidate sessions · phase recorded since {detailQ.data.tracking.phase_started}. This is scan history, not the start date of the market trend.</p> : null}
            </MobileDetailSection></div>
          </div>
        </div>
      </div>
      <Modal open={chartOptionsOpen} onClose={() => setChartOptionsOpen(false)} title="Opcije grafa" width="sm">
        <div className="grid grid-cols-2 gap-2">
          <button type="button" title="Toggle relative-strength line vs SPY" aria-pressed={showRs} onClick={() => setShowRs(v => !v)} className={cn("min-h-11 rounded border px-3 text-sm", showRs ? "border-[var(--accent)] text-[var(--accent-strong)]" : "border-[var(--border)]")}>RS</button>
          <button type="button" title="Toggle logarithmic price scale" aria-pressed={logScale} onClick={() => setLogScale(v => !v)} className={cn("min-h-11 rounded border px-3 text-sm", logScale ? "border-[var(--accent)] text-[var(--accent-strong)]" : "border-[var(--border)]")}>LOG</button>
          <button type="button" aria-label="Chart levels and labels" onClick={() => { setChartOptionsOpen(false); setLevelsOpen(true); }} className="inline-flex min-h-11 items-center justify-center gap-2 rounded border border-[var(--border)] px-3 text-sm"><Layers className="h-4 w-4" />Razine</button>
          <button type="button" aria-label="Chart drawing tools" onClick={() => { setChartOptionsOpen(false); setDrawToolsOpen(true); }} className="inline-flex min-h-11 items-center justify-center gap-2 rounded border border-[var(--border)] px-3 text-sm"><ActiveDrawIcon className="h-4 w-4" />Alati</button>
        </div>
        <button type="button" aria-pressed={mobileEditing} onClick={() => { setMobileEditing(v => !v); setDrawTool("cursor"); }} className={cn("mt-3 min-h-11 w-full rounded border px-3 text-sm", mobileEditing ? "border-[var(--accent)] text-[var(--accent-strong)]" : "border-[var(--border)]")}>{mobileEditing ? "Završi uređivanje crteža" : "Uredi postojeće crteže"}</button>
        <p className="mt-3 text-xs leading-relaxed text-[var(--fg-muted)]">{chartFullscreen ? "Na punom ekranu povlačenje pomiče graf." : "Gore/dolje skrola stranicu; lijevo/desno pomiče graf."} Dva prsta zumiraju. Crteži ostaju u ovom pregledniku.</p>
        {myDrawings.length > 0 ? <div className="mt-4 space-y-2 border-t border-[var(--border)] pt-3"><h3 className="text-xs font-semibold">Spremljeni crteži · {myDrawings.length}</h3>{myDrawings.map(d => <div key={d.id} className="flex min-h-11 items-center justify-between gap-3 text-xs"><span>{d.type}{drawingAlerts.some(a => a.drawing_id === d.id) ? " · osobni alert" : ""}</span><button type="button" aria-label={`Delete ${d.type} drawing`} onClick={() => d.id && removeDrawing(d.id)} className="inline-flex h-11 w-11 items-center justify-center rounded border border-[var(--border)] text-[var(--red)]"><Trash2 className="h-4 w-4" /></button></div>)}</div> : null}
      </Modal>
      <Modal open={levelsOpen} onClose={() => setLevelsOpen(false)} title="Razine grafa" width="sm">
        <fieldset>
          <legend className="mb-2 text-xs font-medium">Chart labels</legend>
          <div className="grid grid-cols-3 gap-1" role="group" aria-label="Chart label display">
            {(["auto", "compact", "full"] as const).map((mode) => <button key={mode} type="button" aria-pressed={labelPreference === mode} onClick={() => setLabelPreference(mode)} className={cn("min-h-11 rounded border px-2 text-xs", labelPreference === mode ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>{mode[0].toUpperCase() + mode.slice(1)}</button>)}
          </div>
          <p className="mt-2 text-xs leading-relaxed text-[var(--fg-muted)]">Auto uses Compact below 768 px and Full on larger screens. Compact keeps colored lines and price badges; the full names remain here. Saved only in this browser.</p>
        </fieldset>
        <dl className="mt-4 divide-y divide-[var(--border)]">
          {chartLevels.map((level) => <div key={level.name} className="flex items-start justify-between gap-3 py-3 text-xs"><dt className="min-w-0"><span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ background: level.color }} />{level.name}{level.rangeGuarded && !isStructuralLevelInChartRange(level.price, bars) ? <span className="mt-1 block text-[10px] text-[var(--fg-faint)]">Outside chart range; retained as context.</span> : null}</dt><dd className="min-w-0 break-all text-right font-mono tnum">${String(level.price)}</dd></div>)}
        </dl>
        {chartLevels.length === 0 ? <p className="mt-4 text-xs text-[var(--fg-muted)]">No setup price levels are available for this snapshot.</p> : null}
      </Modal>
      <Modal open={drawToolsOpen} onClose={() => setDrawToolsOpen(false)} title="Alati za crtanje" width="sm">
        <p className="mb-3 text-xs text-[var(--fg-muted)]">Select a tool, then draw on the chart. Drawings stay in this browser.</p>
        <div className="grid gap-1" role="group" aria-label="Drawing tools saved in this browser">
          {DRAW_TOOLS.map(({ id, icon: Icon, title }) => <button key={id} type="button" aria-pressed={drawTool === id} onClick={() => { setDrawTool(id); setMobileEditing(true); setDrawToolsOpen(false); }} className={cn("flex min-h-11 items-center gap-3 rounded border px-3 py-2 text-left text-xs", drawTool === id ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}><Icon className="h-4 w-4 shrink-0" /><span>{title}</span></button>)}
        </div>
      </Modal>
    </div>
  );
}

function footprintNarrative(
  phase: string | null,
  supportEvents: number | null,
  dryup: boolean | null
) {
  const eventText = supportEvents != null ? `${supportEvents} high-volume demand day${supportEvents === 1 ? "" : "s"}` : "repeated demand days";
  if (phase === "breakout_ready") {
    return `Price is near the pivot after ${eventText}. Confirm with volume expansion and respect the invalidation line.`;
  }
  if (phase === "transitioning") {
    return `The base is trying to leave Stage 1: ${eventText}, improving trend alignment, and early momentum confirmation are showing up before the obvious breakout.`;
  }
  if (phase === "tightening") {
    return dryup
      ? "Supply is drying up after prior demand footprints. This is the quiet part of the base where a small volume expansion can matter."
      : "Price and moving averages are compressing. Wait for demand to return or for a clean pivot test.";
  }
  if (phase === "accumulating") {
    return `Institutions appear to be leaving footprints inside the base: ${eventText}. The setup still needs tightening or a transition trigger.`;
  }
  return "Early base candidate. Keep it on radar until demand footprints, dry-up, and trend transition line up.";
}

function longBaseNarrative(
  phase: string | null,
  demandSpikes: number | null,
  quietPullbacks: number | null,
  dryupNearPivot: boolean | null
) {
  const demandText = demandSpikes != null ? `${demandSpikes} demand spike${demandSpikes === 1 ? "" : "s"}` : "demand spikes";
  const pullbackText = quietPullbacks != null ? `${quietPullbacks} quiet pullback${quietPullbacks === 1 ? "" : "s"}` : "quiet pullbacks";
  if (phase === "launching") {
    return `The long base is resolving upward after ${demandText} and ${pullbackText}. This still needs clean weekly confirmation rather than chasing extension.`;
  }
  if (phase === "compression") {
    return dryupNearPivot
      ? "Demand appeared earlier, pullbacks stayed quiet, and supply is drying up near the pivot. This is watchlist territory before the launch trigger."
      : "The weekly base is compressed, but wait for volume to dry up near the pivot or for demand to return.";
  }
  if (phase === "drying_up") {
    return "Supply is quieting after prior demand footprints. The next clue is whether volume expands upward through the weekly resistance zone.";
  }
  if (phase === "accumulating") {
    return `Institutions may be building a position: ${demandText}, ${pullbackText}, and support behavior are present, but the launch trigger is not complete.`;
  }
  return "Long-base structure is present, but the evidence is still early or incomplete.";
}

function rwbNarrative(
  phase: string | null,
  relVolume: number | null,
  priorAttempts: number | null
) {
  const rv = relVolume != null ? `${relVolume.toFixed(2)}x relative volume` : "relative volume confirmation";
  const attempts = priorAttempts != null && priorAttempts > 0
    ? ` with ${priorAttempts} prior high-volume attempt${priorAttempts === 1 ? "" : "s"}`
    : "";
  if (phase === "trendline_breakout") {
    return `RWB bands were tight, the 30-week context is acceptable, and price thrust is also clearing weekly resistance${attempts}.`;
  }
  if (phase === "confirmed") {
    return `Price is pushing above the tight RWB band on ${rv}, with follow-through or RS evidence supporting the move${attempts}.`;
  }
  if (phase === "thrusting") {
    return `The squeeze is resolving upward on ${rv}. Treat it as fresh evidence, then check whether RS and the weekly close confirm.`;
  }
  if (phase === "watch_squeeze") {
    return `The RWB band is compressed near a flat/rising 30-week SMA. It is watch-only until a high-volume weekly thrust appears${attempts}.`;
  }
  if (phase === "extended") {
    return "The thrust already moved too far above the RWB band. Wait for a new base or a controlled reset.";
  }
  return "RWB compression context is present, but the thrust evidence is incomplete.";
}

function emaStackNarrative(
  phase: string | null,
  coilBarsAgo: number | null,
  relVolume: number | null
) {
  const coil = coilBarsAgo != null ? `best coil ${coilBarsAgo} week${coilBarsAgo === 1 ? "" : "s"} ago` : "recent EMA coil";
  const rv = relVolume != null ? `${relVolume.toFixed(2)}x weekly relative volume` : "volume confirmation";
  if (phase === "stack_thrust") {
    return `High-volume thrust is clearing the EMA stack after ${coil}. Check that follow-through holds the reclaimed zone.`;
  }
  if (phase === "early_ignition") {
    return `Ignition is starting on ${rv}, but it may still need a clean close above the full stack or recent high.`;
  }
  if (phase === "follow_through") {
    return `The launch is in follow-through mode after ${coil}. Rank it, but avoid chasing if extension is high.`;
  }
  if (phase === "extended_leader") {
    return "The launch worked, but price is already extended from the coil/EMA stack. Keep it ranked for leadership, not blind chase.";
  }
  if (phase === "coil_watch") {
    return `The setup is watch-only: ${coil}, but no high-volume ignition has confirmed yet.`;
  }
  return "EMA stack launch evidence is incomplete.";
}

function SuggestedAlertsPanel({
  alerts,
  store,
  onSavePrice,
  onSaveScreen,
  onRemove,
}: {
  alerts: SuggestedAlertDefinition[];
  store?: AlertsStore;
  onSavePrice: (alert: PriceAlert) => Promise<PriceAlert>;
  onSaveScreen: (alert: ScreenAlert) => Promise<ScreenAlert>;
  onRemove: (kind: "price" | "screen", id: string) => Promise<void>;
}) {
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [error, setError] = useState("");

  const save = async (def: SuggestedAlertDefinition, enabled = true) => {
    setPendingId(def.id);
    setError("");
    try {
      if (def.kind === "price") {
        const existing = store?.price.find((a) => a.id === def.id);
        await onSavePrice({ ...def.alert, ...existing, enabled });
      } else {
        const existing = store?.screen.find((a) => a.id === def.id);
        await onSaveScreen({ ...def.alert, ...existing, enabled });
      }
    } catch { setError("Could not save condition. Browser storage may be unavailable or full."); } finally {
      setPendingId(null);
    }
  };

  const remove = async (def: SuggestedAlertDefinition) => {
    setPendingId(def.id);
    try {
      await onRemove(def.kind, def.id);
    } catch { setError("Could not remove condition from this browser."); } finally {
      setPendingId(null);
    }
  };

  return (
    <Card>
      <CardHeader title={<span className="inline-flex items-center gap-1.5"><Bell className="h-3.5 w-3.5" /> Suggested personal conditions</span>} />
      <div className="space-y-2 p-4 text-xs">
        <p className="text-[var(--fg-muted)]">
          Save a condition in this browser, then use Check this snapshot in Alerts. Conditions do not send notifications or monitor live prices.
        </p>
        {error ? <p role="alert" className="text-[var(--red)]">{error}</p> : null}
        {alerts.map((def) => {
          const existing = def.kind === "price"
            ? store?.price.find((a) => a.id === def.id)
            : store?.screen.find((a) => a.id === def.id);
          const busy = pendingId === def.id;
          return (
            <div key={def.id} className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] p-2">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-medium text-[var(--fg)]">{def.label}</span>
                    <Badge variant={existing?.enabled ? "green" : existing ? "yellow" : "neutral"} size="sm">
                      {existing?.enabled ? "Saved" : existing ? "Paused" : def.kind}
                    </Badge>
                  </div>
                  <div className="mt-0.5 leading-snug text-[var(--fg-muted)]">{def.description.replace(/^Fires (?:after a scan )?when /, "Checks whether ").replace(/^Fires after a scan /, "Checks ").replace(/^Fires on /, "Checks ")}</div>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  {existing?.enabled ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => save(def, false)}
                      className="rounded border border-[var(--border)] px-2 py-1 text-[11px] text-[var(--fg-muted)] hover:text-[var(--fg)] disabled:opacity-40"
                    >
                      Disable
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => save(def, true)}
                      className="rounded bg-[var(--accent)] px-2 py-1 text-[11px] font-semibold text-[var(--accent-fg,#fff)] disabled:opacity-40"
                    >
                      {existing ? "Resume" : "Save condition"}
                    </button>
                  )}
                  {existing && (
                    <button
                      type="button"
                      disabled={busy}
                      title="Delete suggested alert"
                      onClick={() => remove(def)}
                      className="rounded p-1 text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)] disabled:opacity-40"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function FactorList({ title, tone, sign, items }: { title: string; tone: string; sign: string; items: string[] }) {
  return (
    <div>
      <div className="text-[11px] uppercase tracking-wider mb-1" style={{ color: tone }}>{title}</div>
      <ul className="text-xs space-y-1">
        {items.map((b, i) => (
          <li key={i} className="flex gap-2"><span style={{ color: tone }}>{sign}</span><span>{b}</span></li>
        ))}
      </ul>
    </div>
  );
}

function Stat({ label, children, title }: { label: string; children: React.ReactNode; title?: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-[var(--fg-faint)]" title={title}>{label}</span>
      <span className="font-mono tnum text-right text-[var(--fg)]">{children}</span>
    </div>
  );
}

function FootprintLine({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[84px_1fr] gap-2">
      <span className="text-[var(--fg-faint)]">{label}</span>
      <span className="leading-snug text-[var(--fg-muted)]">{children}</span>
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div className="p-6 space-y-4 animate-fade-in">
      <Skeleton className="h-10 w-64" />
      <div className={cn("grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-4")}>
        <Skeleton className="h-[360px] rounded-[var(--radius-lg)]" />
        <div className="space-y-4">
          <Skeleton className="h-40 rounded-[var(--radius-lg)]" />
          <Skeleton className="h-56 rounded-[var(--radius-lg)]" />
        </div>
      </div>
    </div>
  );
}
