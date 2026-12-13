"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef, SortingState, VisibilityState } from "@tanstack/react-table";
import { Globe, Filter, ListChecks, Rocket, Gauge, Activity, SlidersHorizontal, Columns3, Download, Save, X, BellPlus, Star } from "lucide-react";
import { useAlerts } from "@/lib/alerts";
import { api, IS_SNAPSHOT_PREVIEW } from "@/lib/api";
import { MobileListControls } from "./MobileListControls";
import type { CandidateRow, DiffEntry, TradeStatus } from "@/lib/types";
import { fmtDollarVol, fmtPct, fmtPrice, fmtScore, fmtShares, regimeSubLabel, regimeTooltip, setupLabel, setupTooltip } from "@/lib/format";
import { Badge, actionabilityVariant, diffVariant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { TickerSparkline } from "./TickerSparkline";
import { DataTable, readStoredTableState, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor, scoreHeatStyle } from "./table/cells";
import { KpiCard } from "./ui/Card";
import { KpiSkeleton, TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { Dropdown, type DropdownOption } from "./ui/Dropdown";
import { Modal } from "./ui/Modal";
import { FilterBuilder } from "./screener/FilterBuilder";
import { ColumnChooser } from "./screener/ColumnChooser";
import { ScreensManager } from "./screener/ScreensManager";
import { PresetChips } from "./screener/PresetChips";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { saveReviewQueue } from "@/lib/personalReview";
import { useRiskFilter, type RiskMode } from "@/lib/useRiskFilter";
import { cn } from "@/lib/ui";
import { FIELDS, type FieldDef } from "@/lib/screener/fields";
import { emptyGroup, matchRow, countConditions, isEmptyGroup, type FilterGroup, type Row } from "@/lib/screener/filters";
import { useSavedScreens } from "@/lib/screener/savedScreens";
import { useNamedWatchlists } from "@/lib/namedWatchlists";
import { toCsv, downloadText } from "@/lib/export";
import { isEntryReady } from "@/lib/tradePlan";
import { MarketStressDetails } from "./MarketStressDetails";
import { WEEKLY_BASE_REVIEW_DESCRIPTION } from "@/lib/weeklyBaseReview";
import { screenRuleFilter } from "@/lib/screener/screenRule";
import { useToast } from "./Toast";
import { usePersonalHy } from "@/lib/personalHy";
import { withPersonalHyStress } from "@/lib/personalMarketStress";

// Column ids rendered with bespoke cells in the base table — everything else in
// the field registry becomes an optional (default-hidden) column.
const BASE_COLUMN_IDS = new Set([
  "ticker", "primary_setup", "score", "price", "distance_to_52w_high_pct",
  "rs_rating", "rs_score_6m", "avg_dollar_volume_50d", "signals", "spark", "status",
]);

function formatField(f: FieldDef, v: unknown): ReactNode {
  if (v == null || v === "") return "—";
  if (f.type === "bool") return v ? "Yes" : "No";
  if (f.type === "enum") return String(v).replace(/_/g, " ");
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  switch (f.format) {
    case "price": return fmtPrice(n);
    case "pct": return fmtPct(n);
    case "score": return fmtScore(n);
    case "dollarVol": return fmtDollarVol(n);
    case "int": return f.key === "float_shares" ? fmtShares(n) : Math.round(n).toLocaleString();
    case "ratio": return n.toFixed(2);
    default: return String(v);
  }
}

type Bucket = "actionable_now" | "near_actionable" | "forming" | "watch" | "all";
type ReadinessLane = TradeStatus | "all";

const SETUPS = ["glb", "minervini", "tight_breakout", "weinstein", "high_rs", "ema_cross", "guppy", "rwb_squeeze_thrust", "ema_stack_launch", "accumulation_base", "long_base_launch", "crash_base_stage1"];
const REGIME_TONE: Record<string, "green" | "yellow" | "red" | "default"> = {
  confirmed_uptrend: "green",
  under_pressure: "yellow",
  correction: "red",
  unknown: "default",
};

export function CandidatesView({ date }: { date: string }) {
  const router = useRouter();
  const toast = useToast();
  const personalHy = usePersonalHy(date.slice(0, 10));
  const returnHref = useCurrentReturnHref();
  const requestedScreen = useSearchParams().get("screen");
  const appliedScreenRequest = useRef<string | null>(null);
  const candQ = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  // Small (17 rows on 2026-07-31) and needed for the "Only risky" count to be
  // right before the user clicks, so it is fetched with the run rather than on
  // demand. `api.excluded` existed and no component called it.
  const exclQ = useQuery({ queryKey: ["excluded", date], queryFn: () => api.excluded(date), retry: false });
  const diffQ = useQuery({ queryKey: ["diff", date], queryFn: () => api.diff(date), retry: false });
  const diffContextQ = useQuery({ queryKey: ["diff-context", date], queryFn: () => api.diffContext(date), retry: false });
  const statsQ = useQuery({ queryKey: ["run-stats", date], queryFn: () => api.runStats(date), retry: false });

  const [bucket, setBucket] = usePersistentState<Bucket>(`scout:view:${date}:screener:bucket`, "actionable_now");
  const [readinessLane, setReadinessLane] = usePersistentState<ReadinessLane>(`scout:view:${date}:screener:readiness`, "all");
  const [setupFilter, setSetupFilter] = usePersistentState<string>(`scout:view:${date}:screener:setup`, "all");

  // Default: optional (registry) columns hidden; base columns visible.
  const defaultVisibility = useMemo<VisibilityState>(
    () => Object.fromEntries(FIELDS.filter((f) => !BASE_COLUMN_IDS.has(f.key)).map((f) => [f.key, false])),
    []
  );
  const [filter, setFilter] = usePersistentState<FilterGroup>(`scout:screener:${date}:filter`, emptyGroup("ALL"));
  const [visibility, setVisibility] = usePersistentState<VisibilityState>(`scout:screener:${date}:cols`, defaultVisibility);
  const [filterOpen, setFilterOpen] = useState(false);
  const [colsOpen, setColsOpen] = useState(false);
  const [screensOpen, setScreensOpen] = useState(false);
  const { screens, save, remove } = useSavedScreens();
  const [activeScreenId, setActiveScreenId] = usePersistentState<string | null>(`scout:view:${date}:screener:activeScreen`, null);
  const { saveScreen: saveScreenAlert } = useAlerts();
  const { activeId, active, create: createWatchlist, addTickers } = useNamedWatchlists();
  const [alertSaved, setAlertSaved] = useState(false);
  const [watchlistAdded, setWatchlistAdded] = useState(false);
  const [displayedRows, setDisplayedRows] = useState<CandidateRow[] | null>(null);
  const [fundamentalView, setFundamentalView] = usePersistentState("scout:grid:screener:fundamentals", { show: false, growth: "", value: "" });
  const tableStorageKey = `screener:${date}`;
  const defaultSorting = useMemo<SortingState>(() => [{ id: "score", desc: true }], []);
  const [sorting, setSorting] = usePersistentState<SortingState>(`scout:view:${date}:screener:sorting`, readStoredTableState(tableStorageKey).sorting ?? defaultSorting);
  const [smartSort, setSmartSort] = usePersistentState(`scout:view:${date}:screener:smartSort`, readStoredTableState(tableStorageKey).smartSort ?? true);

  const saveAsAlert = async () => {
    if (isEmptyGroup(filter)) return;
    const name = window.prompt(IS_SNAPSHOT_PREVIEW ? "Name this rule (saved in this browser; checked automatically while the app is open):" : "Name this screen alert:", "Screen rule");
    if (!name) return;
    try {
      await saveScreenAlert({ name, filter: screenRuleFilter(filter, { bucket, setupFilter, readinessLane, riskMode: risk.mode, riskAvailable: risk.available }), enabled: true });
      setAlertSaved(true);
      window.setTimeout(() => setAlertSaved(false), 2500);
    } catch (error) {
      toast.show(error instanceof Error ? error.message : "Could not save this rule", "error");
    }
  };

  const rows = useMemo(() => candQ.data ?? [], [candQ.data]);
  const conditionCount = countConditions(filter);

  const diffMap = useMemo(() => {
    const m = new Map<string, DiffEntry>();
    (diffQ.data ?? []).forEach((d) => m.set(d.ticker.toUpperCase(), d));
    return m;
  }, [diffQ.data]);

  const excludedRows = useMemo(() => exclQ.data ?? [], [exclQ.data]);

  const counts = useMemo(() => {
    // "All" spans both files, so it matches the PREFILTER figure in the header
    // and the row count actually rendered when nothing is hidden. The four
    // named buckets stay candidate-only: an excluded name carries actionability
    // "excluded" and belongs to none of them.
    const c = {
      actionable_now: 0, near_actionable: 0, forming: 0, watch: 0,
      all: rows.length + excludedRows.length,
    };
    for (const r of rows) if (r.actionability in c) (c as Record<string, number>)[r.actionability]++;
    return c;
  }, [rows, excludedRows]);

  // Applied before every other filter: it is a policy about what belongs on the
  // screen at all, not another condition to combine. The bucket counts above
  // stay whole on purpose - they describe the run, and would otherwise shift
  // under the user when they flip this control.
  const risk = useRiskFilter(rows, excludedRows);
  const setRiskMode = risk.setMode;

  const filtered = useMemo(() => {
    let out = risk.visible;
    // "Only risky" asks what policy removed, which is a diagnostic question
    // rather than a screening one. Excluded names carry actionability
    // "excluded", so keeping the bucket filter here would hide precisely the
    // names the mode exists to show - the default bucket is actionable_now.
    if (bucket !== "all" && !(risk.available && risk.mode === "only")) out = out.filter((r) => r.actionability === bucket);
    if (readinessLane !== "all") out = out.filter((r) => r.trade_status === readinessLane);
    if (setupFilter !== "all") out = out.filter((r) => r.primary_setup === setupFilter);
    if (!isEmptyGroup(filter)) out = out.filter((r) => matchRow(r as Row, filter));
    return out;
  }, [risk.visible, risk.mode, risk.available, bucket, readinessLane, setupFilter, filter]);

  const riskSegments = useMemo<Segment<RiskMode>[]>(
    () => [
      { id: "hide", label: "Hide risky", title: "Leave out names carrying an M&A or data-quality verdict (the default)." },
      { id: "all", label: "All", title: "Show every candidate, flagged or not, including the ones excluded outright." },
      {
        id: "only",
        label: "Only risky",
        count: risk.riskyCount,
        tone: "red",
        title:
          "Show just the flagged names — both the elevated ones still in the run and the ones excluded outright — so a verdict can be checked rather than trusted. Ignores the bucket filter, since excluded names belong to no bucket.",
      },
    ],
    [risk.riskyCount]
  );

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
              {r.data_status !== "OK" && <Badge variant="yellow" size="sm">{r.data_status}</Badge>}
              {/* The table sorts by score, which knows nothing about the stage.
                  On 2026-07-31 that put 1B_mature_base names at ranks 28, 37
                  and 79 — the app's strongest negative reading (−1.03 in
                  sample, −2.35 held out) sitting near the top of the screen
                  looking like any other row. Removing them from the ordering
                  was measured and does not hold up out of sample, so the
                  ordering is left alone and the verdict is shown instead. */}
              {r.stage_note === "avoid" && (
                <Badge variant="red" size="sm" title="Measured on 2016+ held-out dates: this substage is negative in both blocks">
                  avoid
                </Badge>
              )}
              {r.stage_note === "favoured" && (
                <Badge variant="green" size="sm" title="Measured on 2016+ held-out dates: this substage is positive in both blocks">
                  favoured
                </Badge>
              )}
            </div>
          );
        },
      },
      { accessorKey: "primary_setup", header: "Setup", cell: ({ getValue }) => {
        const setup = getValue() as string | null;
        return <span className="text-[var(--fg-muted)]" title={setupTooltip(setup)}>{setupLabel(setup)}</span>;
      } },
      {
        accessorKey: "score",
        header: "Score",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number;
          return (
            <span className="inline-block rounded px-1.5 py-0.5 font-semibold tnum" style={scoreHeatStyle(v)}>
              {fmtScore(v)}
            </span>
          );
        },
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
      {
        accessorKey: "rs_score_6m",
        header: "RS 6m",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span style={{ color: v != null ? (v > 0 ? "var(--green)" : "var(--red)") : undefined }}>{fmtPct(v)}</span>;
        },
      },
      { accessorKey: "avg_dollar_volume_50d", header: "$Vol", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="text-[var(--fg-muted)]">{fmtDollarVol(getValue() as number)}</span> },
      {
        id: "signals",
        header: "Signals",
        enableSorting: false,
        cell: ({ row }) => <SignalBadges row={row.original} compact max={4} />,
      },
      {
        id: "spark",
        header: "60d",
        enableSorting: false,
        meta: { align: "center" } as ScoutColumnMeta,
        cell: ({ row }) => <TickerSparkline date={date} ticker={row.original.ticker} width={84} height={24} />,
      },
      {
        id: "status",
        header: "Status",
        enableSorting: false,
        cell: ({ row }) => {
          const r = row.original;
          const diff = diffMap.get(r.ticker.toUpperCase());
          return (
            <div className="flex items-center gap-1.5">
              <TradeStatusBadge tradePlan={r.trade_plan} compact />
              <Badge variant={actionabilityVariant(r.actionability)} title="Detector/setup state. Trade readiness is shown by the adjacent trade-plan badge.">
                {r.actionability.replace(/_/g, " ")}
              </Badge>
              {diff && diff.status !== "unchanged" && <Badge variant={diffVariant(diff.status)}>{diff.status}</Badge>}
            </div>
          );
        },
      },
      // Optional (default-hidden) columns generated from the field registry —
      // revealed via the Columns / data-panel chooser.
      ...FIELDS.filter((f) => !BASE_COLUMN_IDS.has(f.key)).map(
        (f): ColumnDef<CandidateRow, unknown> => ({
          accessorKey: f.key,
          header: f.label,
          meta: (f.type === "number" ? { align: "right" } : {}) as ScoutColumnMeta,
          enableSorting: f.type !== "bool",
          cell: ({ getValue }) => formatField(f, getValue()),
        })
      ),
    ],
    [date, diffMap, returnHref]
  );

  const segments: Segment<Bucket>[] = [
    { id: "actionable_now", label: "Actionable", count: counts.actionable_now, tone: "green" },
    { id: "near_actionable", label: "Near", count: counts.near_actionable, tone: "accent" },
    { id: "forming", label: "Forming", count: counts.forming, tone: "accent" },
    { id: "watch", label: "Watch", count: counts.watch },
    { id: "all", label: "All", count: counts.all },
  ];
  const setupOptions: DropdownOption<string>[] = [
    { value: "all", label: "All setups" },
    ...SETUPS.map((s) => ({ value: s, label: setupLabel(s), title: setupTooltip(s) })),
  ];
  const readinessOptions: DropdownOption<ReadinessLane>[] = [
    { value: "all", label: "All readiness" },
    { value: "entry_ready", label: "Entry ready" },
    { value: "trigger_pending", label: "Waiting trigger" },
    { value: "wait_for_retest", label: "Waiting retest" },
    { value: "not_tradeable", label: "Not tradeable" },
    { value: "insufficient_data", label: "Insufficient data" },
  ];

  // ---- stats for KPI row ----
  const stats = statsQ.data as Record<string, unknown> | undefined;
  const regime = stats?.regime as Record<string, unknown> | undefined;
  const regimeState = (regime?.state as string) ?? "unknown";
  const stress = withPersonalHyStress(regime?.stress as Record<string, unknown> | undefined, personalHy.reading, date.slice(0, 10));
  const stressLevel = stress?.level as number | undefined;
  const scanSec = (stats?.timings_seconds as Record<string, number> | undefined)?.scan;
  const universeSize = stats?.universe_size as number | undefined;
  const universePreNegcache = stats?.universe_pre_negcache as number | undefined;
  const negativeCacheExcluded = stats?.negative_cache_excluded as number | undefined;
  const scanUniverseSource = (stats?.scan_universe_source as string | undefined) || undefined;
  const scanDataMode = (stats?.scan_data_mode as string | undefined) || undefined;
  const universeUsesEligibleSubset = (
    scanUniverseSource === "eligible"
    || (universePreNegcache != null && universeSize != null && universePreNegcache > universeSize)
  );
  const universeSub = universeUsesEligibleSubset && universePreNegcache != null
    ? `eligible of ${universePreNegcache.toLocaleString()}`
    : scanUniverseSource
      ? scanUniverseSource.replace(/-/g, " ")
      : undefined;
  const universeTitle = [
    universeUsesEligibleSubset ? "Daily scan uses the liquidity-eligible subset." : "Daily scan uses the built universe.",
    universeSize != null ? `Scanned: ${universeSize.toLocaleString()}` : null,
    universePreNegcache != null ? `Full scan registry: ${universePreNegcache.toLocaleString()}` : null,
    negativeCacheExcluded != null ? `Liquidity-filtered out: ${negativeCacheExcluded.toLocaleString()}` : null,
    scanUniverseSource ? `Universe source: ${scanUniverseSource}` : null,
    scanDataMode ? `Data mode: ${scanDataMode}` : null,
  ]
    .filter(Boolean)
    .join("\n");

  // Market-stress drivers (shown in the card body + full breakdown on hover).
  const weeklyRsi = stress?.weekly_rsi as number | undefined;
  const vix = stress?.vix as number | undefined;
  const hySpread = stress?.hy_spread as number | undefined;
  const conditionsMet = (stress?.conditions_met as string[] | undefined) ?? [];
  const stressDrivers = [
    weeklyRsi != null ? `RSI ${Math.round(weeklyRsi)}` : null,
    vix != null ? `VIX ${vix.toFixed(0)}` : null,
    hySpread != null ? `HY ${hySpread.toFixed(1)}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  const stressTitle = [
    stressLevel != null ? `Stress ${stressLevel} — ${(stress?.label as string) ?? ""}` : null,
    conditionsMet.length ? `Triggered: ${conditionsMet.join(", ")}` : "No stress conditions tripped",
    weeklyRsi != null ? `Weekly RSI(14): ${weeklyRsi.toFixed(1)}` : null,
    vix != null ? `VIX: ${vix.toFixed(1)}` : null,
    hySpread != null ? `HY OAS spread: ${hySpread.toFixed(2)}%` : null,
    scanSec != null ? `Scan ${scanSec}s · ${(stats?.primary_provider as string) || "?"}` : null,
  ]
    .filter(Boolean)
    .join("\n");

  const rowClassName = (r: CandidateRow) => {
    const diff = diffMap.get(r.ticker.toUpperCase());
    if (diff?.status === "new") return "row-new";
    if (diff?.status === "promoted") return "row-promoted";
    if (diff?.status === "demoted") return "row-demoted";
    if (isEntryReady(r)) return "row-best";
    return undefined;
  };

  // ---- data panel / screens / export ----
  const visibleKeys = useMemo(() => {
    const keys = ["ticker", ...FIELDS.filter((f) => visibility[f.key] !== false).map((f) => f.key)];
    return Array.from(new Set(keys));
  }, [visibility]);

  const handleExport = () => {
    const keys = fundamentalView.show ? [...visibleKeys, "fundamental_growth", "fundamental_value"] : visibleKeys;
    downloadText(`scout_${date}_${bucket}.csv`, toCsv(displayedRows ?? filtered, keys));
  };

  const addShownToWatchlist = async () => {
    const tickers = Array.from(new Set((displayedRows ?? filtered).map((r) => r.ticker.toUpperCase()))).filter(Boolean);
    if (tickers.length === 0) return;
    if (tickers.length > 100 && !window.confirm(`Add ${tickers.length} shown tickers to ${active?.name ?? "watchlist"}?`)) return;
    const id = activeId ?? await createWatchlist("Screen Adds");
    await addTickers(id, tickers);
    setWatchlistAdded(true);
    window.setTimeout(() => setWatchlistAdded(false), 2500);
  };

  const saveScreenAs = (name: string) => {
    save({ name, filter, columns: visibleKeys, sorting, smartSort, bucket, setupFilter, readinessLane, riskMode: risk.mode });
  };

  const loadScreen = useCallback((id: string) => {
    if (!id) return;
    const s = screens.find((x) => x.id === id);
    if (!s) return;
    setFilter(s.filter);
    const next: VisibilityState = { ...defaultVisibility };
    if (s.columns.length > 0) {
      for (const f of FIELDS) next[f.key] = s.columns.includes(f.key);
    }
    setVisibility(next);
    setBucket(s.bucket ?? "all");
    setSetupFilter(s.setupFilter ?? "all");
    setReadinessLane(s.readinessLane ?? "all");
    setRiskMode(s.riskMode ?? "hide");
    setSorting(s.sorting.length ? s.sorting : defaultSorting);
    setSmartSort(s.smartSort ?? true);
  }, [screens, setFilter, defaultVisibility, setVisibility, setBucket, setSetupFilter, setReadinessLane, setRiskMode, setSorting, defaultSorting, setSmartSort]);

  useEffect(() => {
    const request = `${date}:${requestedScreen}`;
    if (!requestedScreen || appliedScreenRequest.current === request || !screens.some((screen) => screen.id === requestedScreen)) return;
    appliedScreenRequest.current = request;
    loadScreen(requestedScreen);
    setActiveScreenId(requestedScreen);
  }, [date, requestedScreen, screens, loadScreen, setActiveScreenId]);

  const builtinScreens = useMemo(() => screens.filter((s) => s.builtin), [screens]);

  const selectPreset = (id: string) => {
    loadScreen(id);
    setActiveScreenId(id);
  };

  const resetScreener = () => {
    setFundamentalView({ show: false, growth: "", value: "" });
    setFilter(emptyGroup("ALL"));
    setVisibility(defaultVisibility);
    setBucket("actionable_now");
    setReadinessLane("all");
    setSetupFilter("all");
    setSorting(defaultSorting);
    setSmartSort(true);
    risk.setMode("hide");
    setActiveScreenId(null);
  };

  return (
    <div className="flex flex-col overflow-hidden md:overflow-auto h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="Screener" count={filtered.length} summary={[screens.find((screen) => screen.id === activeScreenId)?.name, segments.find((segment) => segment.id === bucket)?.label].filter(Boolean).join(" · ")} activeCount={conditionCount + Number(setupFilter !== "all") + Number(readinessLane !== "all") + Number(risk.mode !== "all")} controls={<>
      {/* KPI row */}
      <div className="px-4 sm:px-6 pt-4">
        {statsQ.isLoading ? (
          <KpiSkeleton count={6} />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
            <KpiCard
              label={universeUsesEligibleSubset ? "Daily universe" : "Universe"}
              value={universeSize?.toLocaleString() ?? "—"}
              sub={universeSub}
              title={universeTitle || undefined}
              icon={Globe}
            />
            <KpiCard label="Prefilter" value={(stats?.prefilter_passed as number) ?? "—"} icon={Filter} />
            <KpiCard label="Candidates" value={rows.length} icon={ListChecks} tone="accent" />
            <KpiCard label="Entry ready" value={rows.filter(isEntryReady).length} icon={Rocket} tone="green" />
            <KpiCard
              label="Regime"
              value={<span className="capitalize">{regimeState.replace(/_/g, " ")}</span>}
              sub={regimeSubLabel(regime)}
              title={regimeTooltip(regime) || undefined}
              icon={Activity}
              tone={REGIME_TONE[regimeState] ?? "default"}
            />
            <KpiCard
              label="Mkt stress"
              value={stressLevel != null ? `${stressLevel} · ${stress?.data_status === "complete" && stress?.level_provisional !== true ? (stress?.label as string) ?? "" : "provisional"}` : "—"}
              sub={stressDrivers || (scanSec != null ? `scan ${scanSec}s` : undefined)}
              title={stressTitle || undefined}
              icon={Gauge}
              tone={stressLevel != null && stressLevel >= 2 ? "red" : stressLevel === 1 ? "yellow" : "default"}
            />
          </div>
        )}
      </div>

      <div className="space-y-2 px-4 pt-3 sm:px-6">
        {!statsQ.error && <MarketStressDetails stress={stress} date={date} />}
        {diffContextQ.data?.baseline_available === false && <p className="text-xs text-[var(--fg-muted)]">This is the first comparable session. New/upgraded labels start when a previous completed session is available.</p>}
        {diffContextQ.data?.baseline_available && <p className="text-xs text-[var(--fg-faint)]">Changes versus {diffContextQ.data.previous_run}</p>}
        {activeScreenId === "builtin_weekly_base_review" && <p className="text-xs leading-relaxed text-[var(--fg-muted)]">{WEEKLY_BASE_REVIEW_DESCRIPTION}</p>}
      </div>

      {/* Strategy presets */}
      {builtinScreens.length > 0 && (
        <div className="px-4 sm:px-6 pt-3">
          <button type="button" onClick={() => selectPreset("builtin_weekly_base_review")} aria-pressed={activeScreenId === "builtin_weekly_base_review"} className="mb-2 inline-flex min-h-11 items-center rounded-[var(--radius-md)] border border-[var(--accent)] bg-[var(--accent-bg)] px-3 text-xs font-medium text-[var(--accent-strong)]">Weekly Base Review</button>
          <details>
            <summary className="min-h-9 cursor-pointer text-xs text-[var(--fg-muted)]">All workflow and strategy presets{activeScreenId ? ` · ${screens.find((screen) => screen.id === activeScreenId)?.name ?? "Custom"}` : ""}</summary>
          <PresetChips
            screens={builtinScreens}
            activeId={activeScreenId}
            onSelect={selectPreset}
            onClear={resetScreener}
          />
          </details>
        </div>
      )}

      {/* Filter bar */}
      <div className="px-4 sm:px-6 py-3 flex items-center gap-2 flex-wrap">
          <SegmentedControl segments={segments} value={bucket} onChange={(value) => { setBucket(value); setActiveScreenId(null); }} />
        <Dropdown value={readinessLane} options={readinessOptions} onChange={(value) => { setReadinessLane(value); setActiveScreenId(null); }} />
        <Dropdown value={setupFilter} options={setupOptions} onChange={(value) => { setSetupFilter(value); setActiveScreenId(null); }} />
        {risk.available ? (
          <SegmentedControl segments={riskSegments} value={risk.mode} onChange={risk.setMode} />
        ) : (
          <span
            className="text-[11px] text-[var(--fg-faint)]"
            title="This run was promoted before risk levels were recorded, so there is nothing to filter on. Absent is not the same as clean."
          >
            no risk data
          </span>
        )}

        {/* Advanced filter */}
        <div className="inline-flex items-center">
          <button
            type="button"
            onClick={() => setFilterOpen(true)}
            className={cn(
              "inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[13px] transition-colors",
              conditionCount > 0
                ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]"
                : "border-[var(--border)] bg-[var(--surface-1)] text-[var(--fg)] hover:border-[var(--border-strong)]"
            )}
          >
            <SlidersHorizontal className="h-4 w-4" />
            Filter
            {conditionCount > 0 && (
              <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--accent)] px-1 text-[10px] font-semibold text-[var(--accent-fg,#fff)]">
                {conditionCount}
              </span>
            )}
          </button>
          {conditionCount > 0 && (
            <button
              type="button"
              title="Clear filter"
              onClick={() => { setFilter(emptyGroup("ALL")); setActiveScreenId(null); }}
            aria-label="Clear advanced filter"
            className="ml-1 grid h-9 w-9 place-items-center rounded text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)]"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Columns / data panel */}
        <button
          type="button"
          onClick={() => setColsOpen(true)}
          className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)]"
        >
          <Columns3 className="h-4 w-4" /> Columns
        </button>

        {/* Saved screens (load / save / delete) */}
        <button
          type="button"
          onClick={() => setScreensOpen(true)}
          title="Save, load, or delete screens"
          className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)]"
        >
          <Save className="h-4 w-4" /> Screens
          {screens.length > 0 && (
            <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--surface-3)] px-1 text-[10px] font-semibold text-[var(--fg-muted)]">
              {screens.length}
            </span>
          )}
        </button>

        {/* Save current filter as a post-scan Telegram alert */}
        <button
          type="button"
          onClick={saveAsAlert}
          disabled={conditionCount === 0}
          title={conditionCount === 0 ? "Build an advanced filter first, then save it as a rule" : IS_SNAPSHOT_PREVIEW ? "Save the current filters as a browser-local rule. Check matches manually in Alerts." : "Save this screen as an alert"}
          className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)] disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <BellPlus className="h-4 w-4" /> {alertSaved ? "Saved!" : "Save rule"}
        </button>

        <button
          type="button"
          onClick={addShownToWatchlist}
          disabled={filtered.length === 0}
          title={`Add current shown tickers to ${active?.name ?? "the active watchlist"}`}
          className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)] disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <Star className="h-4 w-4" /> {watchlistAdded ? "Added" : "Add shown"}
        </button>

        {/* CSV export */}
        <button type="button" onClick={resetScreener} className="inline-flex min-h-9 items-center gap-1 rounded px-2 text-xs text-[var(--fg-muted)] hover:text-[var(--fg)]"><X className="h-3.5 w-3.5" /> Reset view</button>
        <button
          type="button"
          onClick={handleExport}
          disabled={filtered.length === 0}
          title="Export the current view to CSV"
          className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)]"
        >
          <Download className="h-4 w-4" /> CSV
        </button>

        <span className="ml-auto text-[11px] text-[var(--fg-faint)] tnum">{filtered.length} shown</span>
      </div>

      </>}>
      {statsQ.error && <p role="status" className="shrink-0 px-3 py-1 text-xs text-[var(--yellow)]">Market context unavailable. <button type="button" onClick={() => statsQ.refetch()} className="min-h-11 underline">Retry context</button></p>}
      {exclQ.error && risk.mode !== "hide" && <p role="status" className="text-xs text-[var(--yellow)]">Excluded candidates could not load; this risk view is incomplete. <button type="button" className="min-h-9 underline" onClick={() => exclQ.refetch()}>Retry</button></p>}
      {/* Table */}
      <div className="flex min-h-0 md:min-h-[320px] flex-1 flex-col">
      {candQ.isLoading ? (
        <TableSkeleton rows={12} cols={8} />
      ) : candQ.error ? (
        <ErrorState message={String(candQ.error)} onRetry={() => candQ.refetch()} />
      ) : (
        <DataTable<CandidateRow>
          onOrderedRowsChange={setDisplayedRows}
          chartGrid={{ date, scope: "screener" }}
          data={filtered}
          columns={columns}
          initialSort={defaultSorting}
          enableSmartSort
          storageKey={tableStorageKey}
          sorting={sorting}
          onSortingChange={setSorting}
          smartSort={smartSort}
          onSmartSortChange={setSmartSort}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          rowClassName={rowClassName}
          columnVisibility={visibility}
          onColumnVisibilityChange={setVisibility}
          emptyState={<EmptyState title="No candidates in this view" hint="Try a different bucket, setup, or filter." />}
        />
      )}
      </div>

      {/* Advanced filter builder */}
      <Modal
        open={filterOpen}
        onClose={() => setFilterOpen(false)}
        title="Filter builder"
        width="xl"
        footer={
          <>
            <button
              type="button"
              onClick={() => { setFilter(emptyGroup("ALL")); setActiveScreenId(null); }}
              className="rounded border border-[var(--border)] px-3 py-1.5 text-[13px] text-[var(--fg-muted)] hover:text-[var(--fg)]"
            >
              Clear all
            </button>
            <button
              type="button"
              onClick={() => setFilterOpen(false)}
              className="rounded bg-[var(--accent)] px-3 py-1.5 text-[13px] font-semibold text-[var(--accent-fg,#fff)]"
            >
              Done · {filtered.length} match
            </button>
          </>
        }
      >
        <FilterBuilder value={filter} rows={rows} onChange={(value) => { setFilter(value); setActiveScreenId(null); }} />
      </Modal>

      {/* Column chooser / data panel */}
      <ColumnChooser
        open={colsOpen}
        onClose={() => setColsOpen(false)}
        visibility={visibility}
        onChange={setVisibility}
        onReset={() => setVisibility(defaultVisibility)}
      />

      {/* Saved screens manager */}
      <ScreensManager
        open={screensOpen}
        onClose={() => setScreensOpen(false)}
        screens={screens}
        onLoad={selectPreset}
        onDelete={remove}
        onSaveAs={saveScreenAs}
      />
      </MobileListControls>
    </div>
  );
}
