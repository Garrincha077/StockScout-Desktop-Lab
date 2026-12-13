"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  type ColumnDef,
  type SortingFn,
  type SortingState,
  type VisibilityState,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ChevronUp, ChevronDown, ChevronsUpDown, RotateCcw } from "lucide-react";
import { cn } from "@/lib/ui";
import { createPortal } from "react-dom";
import { Modal } from "../ui/Modal";
import { useMobileListContext, usePhoneLayout } from "../MobileListControls";
import { usePersistentState } from "@/lib/usePersistentState";
import { useFundamentalMap } from "@/lib/usePrivateFundamentals";
import { ChartGrid, GridToggle, type GridRow } from "../ChartGrid";

/** Column meta: alignment + whether this is the pinned (frozen) column. */
export type ScoutColumnMeta = {
  align?: "right" | "center";
  pin?: boolean;
  thClass?: string;
  sortDescFirst?: boolean;
  smartBucket?: number | "log";
};

function defaultDescFirst(columnId: string, meta: ScoutColumnMeta) {
  if (meta.sortDescFirst != null) return meta.sortDescFirst;
  const id = columnId.toLowerCase();
  if (/(ticker|setup|sector|industry|phase|status|state|30w)/.test(id)) {
    return false;
  }
  if (/(width|compression|extension)/.test(id)) {
    return false;
  }
  return true;
}

function sameSorting(a: SortingState, b: SortingState) {
  if (a.length !== b.length) return false;
  return a.every((entry, idx) => entry.id === b[idx]?.id && entry.desc === b[idx]?.desc);
}

function isMissing(v: unknown) {
  return v == null || v === "" || (typeof v === "number" && !isFinite(v));
}

function numberValue(v: unknown) {
  if (typeof v === "number" && isFinite(v)) return v;
  if (typeof v === "string") {
    const n = Number(v.replace(/[$,%]/g, ""));
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function smartBucketSize(columnId: string, meta: ScoutColumnMeta) {
  if (meta.smartBucket === "log") return "log" as const;
  if (typeof meta.smartBucket === "number") return meta.smartBucket;

  const id = columnId.toLowerCase();
  if (/(dollar|\$vol|volume|vol$|avg_dollar)/.test(id)) return "log" as const;
  if (/(rel_volume|rel_vol|volume_ratio|ratio)/.test(id)) return 0.25;
  if (/(width|compression|spread|slope|extension|depth|distance|pct|percent|ext)/.test(id)) return 2;
  if (/(rs_rating|rating|score|focus|pressure)/.test(id)) return 5;
  if (/(price|trigger|stop|level)/.test(id)) return 1;
  if (/(bars|count|events|attempts|weeks|months)/.test(id)) return 1;
  return null;
}

function smartValue(columnId: string, meta: ScoutColumnMeta, value: unknown) {
  const n = numberValue(value);
  if (n == null) return value;
  const bucket = smartBucketSize(columnId, meta);
  if (bucket === "log") {
    if (n <= 0) return -Infinity;
    return Math.floor(Math.log10(n) * 4) / 4;
  }
  if (typeof bucket === "number" && bucket > 0) {
    return Math.floor(n / bucket) * bucket;
  }
  return n;
}

function compareValues(a: unknown, b: unknown) {
  const an = numberValue(a);
  const bn = numberValue(b);
  if (an != null && bn != null) return an === bn ? 0 : an > bn ? 1 : -1;
  return String(a ?? "").localeCompare(String(b ?? ""), undefined, { numeric: true, sensitivity: "base" });
}

/**
 * Per-column percentile rank in [0, 1] for every row, where 1 = "best" given
 * the column's sort direction (desc ⇒ higher value is best; asc ⇒ lower value
 * is best). Ties get the average rank; missing values rank 0 (always worst, so
 * they sink to the bottom of the composite regardless of direction).
 *
 * This is the building block for MarketSurge-style multi-column sorting: rank
 * each selected column, then average the ranks so a row that's strong across
 * ALL selected columns rises to the top — instead of strict primary-then-tiebreak.
 */
function columnRanks<T>(data: T[], columnId: string, desc: boolean): number[] {
  const n = data.length;
  const raw = data.map((r) => (r as Record<string, unknown>)[columnId]);
  const present: number[] = [];
  for (let i = 0; i < n; i++) if (!isMissing(raw[i])) present.push(i);
  // Sort present indices by ascending value (smallest first).
  present.sort((a, b) => compareValues(raw[a], raw[b]));
  const m = present.length;
  const pos = new Array<number>(n).fill(0);
  let i = 0;
  while (i < m) {
    let j = i;
    while (j + 1 < m && compareValues(raw[present[j + 1]], raw[present[i]]) === 0) j++;
    const avg = (i + j) / 2; // 0-based average position for the tie group
    for (let k = i; k <= j; k++) pos[present[k]] = avg;
    i = j + 1;
  }
  const denom = m > 1 ? m - 1 : 1;
  const out = new Array<number>(n);
  for (let k = 0; k < n; k++) {
    if (isMissing(raw[k])) {
      out[k] = 0;
      continue;
    }
    const p = pos[k] / denom; // 0 = smallest value, 1 = largest value
    out[k] = desc ? p : 1 - p; // best ⇒ 1
  }
  return out;
}

/**
 * Reorder `data` by the MarketSurge composite: the equal-weighted mean of each
 * selected column's percentile rank. Ties break on the primary column's raw
 * value (respecting its direction), then on original index for stability.
 */
function compositeOrder<T>(data: T[], sorting: SortingState): T[] {
  if (sorting.length < 2) return data;
  const ranks = sorting.map((s) => columnRanks(data, s.id, s.desc));
  const composite = data.map((_, i) => ranks.reduce((acc, r) => acc + r[i], 0) / sorting.length);
  const primary = sorting[0];
  const primaryDir = primary.desc ? -1 : 1;
  const order = data.map((_, i) => i);
  order.sort((a, b) => {
    if (composite[b] !== composite[a]) return composite[b] - composite[a]; // composite desc
    const c = compareValues(
      (data[a] as Record<string, unknown>)[primary.id],
      (data[b] as Record<string, unknown>)[primary.id]
    );
    if (c !== 0) return c * primaryDir;
    return a - b; // stable
  });
  return order.map((i) => data[i]);
}

export type StoredTableState = {
  sorting?: SortingState;
  smartSort?: boolean;
};

function tableStateKey(storageKey: string) {
  return `scout:table:${storageKey}`;
}

function tableScrollKey(storageKey: string) {
  return `scout:table:${storageKey}:scroll`;
}

function tableSelectedKey(storageKey: string) {
  return `scout:table:${storageKey}:selected`;
}

export function readStoredTableState(storageKey: string | undefined): StoredTableState {
  if (!storageKey || typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(tableStateKey(storageKey));
    if (!raw) return {};
    const parsed = JSON.parse(raw) as StoredTableState;
    return {
      sorting: Array.isArray(parsed.sorting)
        ? parsed.sorting.filter((entry) => typeof entry?.id === "string" && typeof entry?.desc === "boolean")
        : undefined,
      smartSort: typeof parsed.smartSort === "boolean" ? parsed.smartSort : undefined,
    };
  } catch {
    return {};
  }
}

export function DataTable<T>({
  data: inputData,
  columns: inputColumns,
  initialSort,
  multiSortLimit = 3,
  onRowClick,
  rowClassName,
  getRowId,
  selectedId,
  emptyState,
  enableSmartSort = false,
  smartSortDefault = true,
  storageKey,
  columnVisibility,
  onColumnVisibilityChange,
  sorting: controlledSorting,
  onSortingChange: onSortingChangeProp,
  smartSort: controlledSmartSort,
  onSmartSortChange,
  chartGrid,
  rowCards,
  onOrderedRowsChange,
}: {
  data: T[];
  columns: ColumnDef<T, unknown>[];
  initialSort?: SortingState;
  multiSortLimit?: number;
  onRowClick?: (row: T, orderedRows: T[]) => void;
  rowClassName?: (row: T) => string | undefined;
  getRowId?: (row: T) => string;
  selectedId?: string;
  emptyState?: React.ReactNode;
  enableSmartSort?: boolean;
  smartSortDefault?: boolean;
  storageKey?: string;
  columnVisibility?: VisibilityState;
  onColumnVisibilityChange?: (v: VisibilityState) => void;
  sorting?: SortingState;
  onSortingChange?: (v: SortingState) => void;
  smartSort?: boolean;
  onSmartSortChange?: (v: boolean) => void;
  chartGrid?: { date: string; scope: string; etf?: boolean; fundamentalFilters?: boolean; mode?: "table" | "grid"; onModeChange?: (mode: "table" | "grid") => void };
  rowCards?: (rows: T[]) => React.ReactNode;
  onOrderedRowsChange?: (rows: T[]) => void;
}) {
  const [savedLayout, setLayout] = usePersistentState<"table" | "grid">(`scout:grid:${chartGrid?.scope ?? "none"}:layout`, "table");
  const layout = chartGrid?.mode ?? savedLayout;
  const gridEnabled = !!chartGrid;
  const [storedLimit, setRowLimit] = usePersistentState(`scout:table:${storageKey ?? "none"}:limit`, 200);
  const renderLimit = gridEnabled && !rowCards ? Math.max(200, Number.isFinite(storedLimit) ? storedLimit : 200) : Infinity;
  const changeLayout = chartGrid?.onModeChange ?? setLayout;
  const fundamentals = useFundamentalMap(chartGrid?.date ?? "");
  const [fundFilter, setFundFilter] = usePersistentState(`scout:grid:${chartGrid?.scope ?? "none"}:fundamentals`, { show: false, growth: "", value: "" });
  const canFund = !!chartGrid && !chartGrid.etf && chartGrid.fundamentalFilters !== false && fundamentals.available;
  const data = useMemo(() => {
    if (!canFund) return inputData;
    return inputData.map(row => {
      const values = fundamentals.map.get((row as { ticker: string }).ticker);
      return { ...row, fundamental_growth: values?.growth ?? null, fundamental_value: values?.value ?? null };
    }).filter(row => (fundFilter.growth === "" || row.fundamental_growth !== null && row.fundamental_growth >= Number(fundFilter.growth)) && (fundFilter.value === "" || row.fundamental_value !== null && row.fundamental_value >= Number(fundFilter.value)));
  }, [inputData, canFund, fundamentals.map, fundFilter.growth, fundFilter.value]);
  const columns = useMemo<ColumnDef<T, unknown>[]>(() => !canFund ? inputColumns : [...inputColumns, ...["growth", "value"].map(kind => ({ id: `fundamental_${kind}`, accessorKey: `fundamental_${kind}`, header: kind === "growth" ? "Growth" : "Value", cell: ({ getValue }: { getValue: () => unknown }) => { const v = getValue(); return typeof v === "number" ? v.toFixed(1) : "—"; } }))], [inputColumns, canFund]);
  const visibility = canFund ? { ...columnVisibility, fundamental_growth: fundFilter.show, fundamental_value: fundFilter.show } : columnVisibility;
  const mobile = usePhoneLayout();
  const compactControls = mobile || gridEnabled && layout === "grid";
  const listContext = useMobileListContext();
  const compactTarget = listContext?.setCompactView;
  useEffect(() => { compactTarget?.(gridEnabled && layout === "grid"); return () => compactTarget?.(false); }, [compactTarget, gridEnabled, layout]);
  const [sortOpen, setSortOpen] = useState(false);
  const [sortNotice, setSortNotice] = useState("");
  const defaultSorting = useMemo(() => initialSort ?? [], [initialSort]);
  const [internalSorting, setInternalSorting] = useState<SortingState>(() => {
    const stored = readStoredTableState(storageKey).sorting;
    return stored?.slice(0, multiSortLimit) ?? defaultSorting;
  });
  const [internalSmartSort, setInternalSmartSort] = useState(() => {
    const stored = readStoredTableState(storageKey).smartSort;
    return stored ?? smartSortDefault;
  });
  const sorting = controlledSorting ?? internalSorting;
  const smartSort = controlledSmartSort ?? internalSmartSort;
  const [rememberedSelectedId, setRememberedSelectedId] = useState<string | null>(() => {
    if (!storageKey || typeof window === "undefined") return null;
    return window.localStorage.getItem(tableSelectedKey(storageKey));
  });
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const canResetSort = sorting.length > 1 || !sameSorting(sorting, defaultSorting);

  const setSorting = (updater: SortingState | ((old: SortingState) => SortingState)) => {
    setSortNotice("");
    const next = typeof updater === "function" ? updater(sorting).slice(0, multiSortLimit) : updater.slice(0, multiSortLimit);
    if (controlledSorting == null) setInternalSorting(next);
    onSortingChangeProp?.(next);
  };

  const setSmartSort = (next: boolean) => {
    if (controlledSmartSort == null) setInternalSmartSort(next);
    onSmartSortChange?.(next);
  };

  useEffect(() => {
    const stored = readStoredTableState(storageKey);
    if (!controlledSorting) {
      if (stored.sorting) setInternalSorting(stored.sorting.slice(0, multiSortLimit));
      else setInternalSorting(defaultSorting);
    }
    if (controlledSmartSort == null) setInternalSmartSort(stored.smartSort ?? smartSortDefault);
    if (storageKey && typeof window !== "undefined") {
      setRememberedSelectedId(window.localStorage.getItem(tableSelectedKey(storageKey)));
    } else {
      setRememberedSelectedId(null);
    }
  }, [controlledSmartSort, controlledSorting, defaultSorting, multiSortLimit, smartSortDefault, storageKey]);

  useEffect(() => {
    if (!storageKey || typeof window === "undefined") return;
    try {
      window.localStorage.setItem(tableStateKey(storageKey), JSON.stringify({ sorting, smartSort }));
    } catch {
      // Non-critical; table remains usable if localStorage is unavailable.
    }
  }, [smartSort, sorting, storageKey]);

  const columnMeta = (columnId: string) => {
    const column = columns.find((c) => {
      const accessorKey = (c as { accessorKey?: string }).accessorKey;
      return c.id === columnId || accessorKey === columnId;
    });
    return (column?.meta ?? {}) as ScoutColumnMeta;
  };
  const exactSortingFn: SortingFn<T> = (rowA, rowB, columnId) => {
    const desc = sorting.find((s) => s.id === columnId)?.desc ?? false;
    const a = rowA.getValue(columnId);
    const b = rowB.getValue(columnId);
    const aMissing = isMissing(a);
    const bMissing = isMissing(b);
    if (aMissing && bMissing) return 0;
    if (aMissing) return desc ? -1 : 1;
    if (bMissing) return desc ? 1 : -1;
    return compareValues(a, b);
  };
  const smartSortingFn: SortingFn<T> = (rowA, rowB, columnId) => {
    const desc = sorting.find((s) => s.id === columnId)?.desc ?? false;
    const meta = columnMeta(columnId);
    const a = rowA.getValue(columnId);
    const b = rowB.getValue(columnId);
    const aMissing = isMissing(a);
    const bMissing = isMissing(b);
    if (aMissing && bMissing) return 0;
    if (aMissing) return desc ? -1 : 1;
    if (bMissing) return desc ? 1 : -1;
    return compareValues(smartValue(columnId, meta, a), smartValue(columnId, meta, b));
  };
  // MarketSurge multi-column sort: when 2+ columns are active, order by the
  // equal-weighted composite of their percentile ranks (computed here) and let
  // TanStack render that order verbatim (manualSorting). A single column keeps
  // the exact/smart per-column sort path so that behaviour is unchanged.
  const isComposite = sorting.length >= 2;
  const orderedData = useMemo(
    () => (isComposite ? compositeOrder(data, sorting) : data),
    [data, sorting, isComposite]
  );
  // On narrow screens the selected ranking and its ticker should fit together.
  const phoneOrder = useMemo(() => [...new Set(["ticker", ...sorting.map(entry => entry.id)])], [sorting]);
  const table = useReactTable({
    data: orderedData,
    columns,
    state: { sorting, ...(mobile && !rowCards ? { columnOrder: phoneOrder } : {}), ...(visibility ? { columnVisibility: visibility } : {}) },
    onSortingChange: setSorting,
    onColumnVisibilityChange: onColumnVisibilityChange
      ? (updater) => {
          const next =
            typeof updater === "function" ? updater(columnVisibility ?? {}) : updater;
          onColumnVisibilityChange(next);
        }
      : undefined,
    manualSorting: isComposite,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: getRowId ? (row) => getRowId(row) : undefined,
    defaultColumn: {
      sortingFn: enableSmartSort && smartSort ? smartSortingFn : exactSortingFn,
      sortUndefined: "last",
    },
    enableMultiSort: true,
    maxMultiSortColCount: multiSortLimit,
    isMultiSortEvent: () => true,
  });

  const rows = table.getRowModel().rows;
  useEffect(() => { onOrderedRowsChange?.(rows.map(row => row.original)); }, [rows, onOrderedRowsChange]);
  const viewTarget = listContext?.setViewControl;
  const countTarget = listContext?.setResultCount;
  useEffect(() => {
    if (!gridEnabled || !viewTarget) return;
    viewTarget(<button type="button" aria-label={`Switch to ${layout === "grid" ? "Table" : "Grid"} view`} className="min-h-11 min-w-11 rounded border border-[var(--border)] px-2 text-xs" onClick={() => changeLayout(layout === "grid" ? "table" : "grid")}>{layout === "grid" ? "Table" : "Grid"}</button>);
    return () => viewTarget(null);
  }, [gridEnabled, viewTarget, layout, changeLayout]);
  useEffect(() => { if (gridEnabled) countTarget?.(rows.length); return () => countTarget?.(null); }, [gridEnabled, countTarget, rows.length]);

  useEffect(() => {
    if (!storageKey || typeof window === "undefined") return;
    const raw = window.localStorage.getItem(tableScrollKey(storageKey));
    const top = raw == null ? null : Number(raw);
    if (top == null || !Number.isFinite(top)) return;
    const needed = Math.ceil(top / 44) + 30;
    if (needed > renderLimit && renderLimit < rows.length) { setRowLimit(Math.min(rows.length, needed)); return; }
    const raf = window.requestAnimationFrame(() => {
      if (scrollRef.current) scrollRef.current.scrollTop = top;
    });
    return () => window.cancelAnimationFrame(raf);
  }, [rows.length, storageKey, renderLimit, setRowLimit]);

  const rememberScroll = () => {
    if (!storageKey || typeof window === "undefined" || !scrollRef.current) return;
    try {
      window.localStorage.setItem(tableScrollKey(storageKey), String(scrollRef.current.scrollTop));
    } catch {
      // Best-effort only.
    }
  };

  const rememberSelected = (id: string) => {
    setRememberedSelectedId(id);
    if (!storageKey || typeof window === "undefined") return;
    try {
      window.localStorage.setItem(tableSelectedKey(storageKey), id);
    } catch {
      // Best-effort only.
    }
  };

  const toggleSort = (columnId: string, meta: ScoutColumnMeta) => {
    if (multiSortLimit > 1 && sorting.length >= multiSortLimit && !sorting.some(s => s.id === columnId)) {
      setSortNotice(`Maximum ${multiSortLimit} sort columns. Remove one with × to add another.`);
      return;
    }
    setSortNotice("");
    const descFirst = defaultDescFirst(columnId, meta);
    setSorting((prev) => {
      const existingIdx = prev.findIndex((s) => s.id === columnId);
      if (existingIdx >= 0) {
        return prev.map((s, idx) => (idx === existingIdx ? { ...s, desc: !s.desc } : s));
      }
      const next = { id: columnId, desc: descFirst };
      if (multiSortLimit <= 1) return [next];
      return [...prev, next];
    });
  };

  const removeSort = (columnId: string) => {
    setSortNotice("");
    setSorting(prev => prev.filter(s => s.id !== columnId));
  };

  const sortColumn = (id: string) => table.getAllLeafColumns().find(column => column.id === id);
  const columnLabel = (id: string) => {
    const header = sortColumn(id)?.columnDef.header;
    return typeof header === "string" ? header : id.replace(/_/g, " ");
  };
  const sortSummary = sorting.length ? `${isComposite ? "Composite · " : ""}${sorting.map((entry) => `${columnLabel(entry.id)} ${entry.desc ? "↓" : "↑"}`).join(" + ")}` : "Unsorted";
  const withoutHeaders = gridEnabled && layout === "grid" || !!rowCards;
  const outsideSorts = withoutHeaders ? sorting : sorting.filter(entry => !sortColumn(entry.id)?.getIsVisible());
  const setListSortSummary = listContext?.setSortSummary;
  useEffect(() => {
    if (!compactControls || !setListSortSummary) return;
    setListSortSummary(sortSummary);
    return () => setListSortSummary(null);
  }, [compactControls, setListSortSummary, sortSummary]);
  const sortControls = (chartGrid || canResetSort || enableSmartSort || mobile) ? (
        <div className="flex flex-wrap items-center justify-end gap-2 border-b border-[var(--border)] bg-[var(--surface-0)] px-2 py-1">
          {chartGrid && <GridToggle value={layout} onChange={changeLayout} />}
          {canFund && <div className="flex flex-wrap items-center gap-2 text-xs"><label className="inline-flex min-h-11 items-center gap-1"><input type="checkbox" checked={fundFilter.show} onChange={e => setFundFilter({ ...fundFilter, show: e.target.checked })} />Growth / Value columns</label>{(["growth", "value"] as const).map(kind => <label key={kind} className="inline-flex items-center gap-1">Min {kind}<input aria-label={`Minimum fundamental ${kind}`} type="number" min="0" max="100" value={fundFilter[kind]} onChange={e => { if (e.target.value === "" || e.target.valueAsNumber >= 0 && e.target.valueAsNumber <= 100) setFundFilter({ ...fundFilter, [kind]: e.target.value }); }} className="min-h-11 w-16 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2" /></label>)}<span>{rows.length}/{inputData.length} · {fundamentals.source}</span>{fundamentals.error && <span className="text-[var(--yellow)]">Financial reference unavailable</span>}</div>}
          {canFund && (fundFilter.growth !== "" || fundFilter.value !== "") && <button type="button" className="min-h-11 rounded border border-[var(--border)] px-3 text-xs" onClick={() => setFundFilter({ ...fundFilter, growth: "", value: "" })}>Clear fundamental filters</button>}
          {(mobile || layout === "grid") && <div className="w-full space-y-2 py-2">
            <p className="text-xs font-medium">Sort order</p>
            {sorting.map((entry, index) => <div key={entry.id} className="flex items-center gap-2">
              <span className="text-xs text-[var(--fg-faint)]">{index + 1}</span>
              <select aria-label={`Sort column ${index + 1}`} value={entry.id} onChange={(event) => setSorting(sorting.map((item, at) => at === index ? { id: event.target.value, desc: defaultDescFirst(event.target.value, table.getColumn(event.target.value)?.columnDef.meta as ScoutColumnMeta ?? {}) } : item))} className="min-h-11 min-w-0 flex-1 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 text-xs">
                {table.getAllLeafColumns().filter((column) => column.getCanSort()).map((column) => <option key={column.id} value={column.id} disabled={sorting.some((item, at) => at !== index && item.id === column.id)}>{columnLabel(column.id)}</option>)}
              </select>
              <button type="button" aria-label={`Reverse sort ${index + 1}`} onClick={() => setSorting(sorting.map((item, at) => at === index ? { ...item, desc: !item.desc } : item))} className="min-h-11 min-w-11 rounded border border-[var(--border)] text-xs">{entry.desc ? "↓" : "↑"}</button>
              <button type="button" aria-label={`Remove sort ${index + 1}`} onClick={() => setSorting(sorting.filter((_, at) => at !== index))} className="min-h-11 min-w-11 rounded border border-[var(--border)] text-xs">×</button>
            </div>)}
            {sorting.length < multiSortLimit && table.getAllLeafColumns().some((column) => column.getCanSort() && !sorting.some((entry) => entry.id === column.id)) && <button type="button" onClick={() => { const column = table.getAllLeafColumns().find((item) => item.getCanSort() && !sorting.some((entry) => entry.id === item.id)); if (column) setSorting([...sorting, { id: column.id, desc: defaultDescFirst(column.id, column.columnDef.meta as ScoutColumnMeta ?? {}) }]); }} className="min-h-11 rounded border border-[var(--border)] px-3 text-xs">Add sort column</button>}
          </div>}
          {isComposite && (
            <span
              title="Composite sort (MarketSurge-style): rows are ranked by the equal-weighted average of every selected column's percentile rank, so a row that's strong across all selected columns rises to the top — not just sorted by the first column with the rest as tie-breakers. Each column's arrow direction sets whether higher or lower is 'better'."
              className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--accent)]/40 bg-[var(--accent-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--accent-strong)]"
            >
              Composite · {sorting.length} cols
            </span>
          )}
          {enableSmartSort && (
            <div
              className={cn(
                "inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface-1)] p-0.5",
                isComposite && "pointer-events-none opacity-40"
              )}
              title={isComposite ? "Exact/Smart applies to single-column sort. With 2+ columns active, composite ranking is used instead." : undefined}
            >
              <button
                type="button"
                disabled={isComposite}
                title="Exact sort: strict value-by-value ordering."
                onClick={() => setSmartSort(false)}
                className={cn(
                  "rounded px-2 py-0.5 text-[11px]",
                  !smartSort ? "bg-[var(--surface-3)] text-[var(--fg)]" : "text-[var(--fg-muted)] hover:text-[var(--fg)]"
                )}
              >
                Exact
              </button>
              <button
                type="button"
                disabled={isComposite}
                title="Smart sort: groups close values first (single-column only). With 2+ columns, composite ranking takes over."
                onClick={() => setSmartSort(true)}
                className={cn(
                  "rounded px-2 py-0.5 text-[11px]",
                  smartSort ? "bg-[var(--surface-3)] text-[var(--fg)]" : "text-[var(--fg-muted)] hover:text-[var(--fg)]"
                )}
              >
                Smart
              </button>
            </div>
          )}
          {canResetSort && (
          <button
            type="button"
            title="Reset sort to this view's default"
            onClick={() => setSorting(defaultSorting)}
            className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] px-2 py-1 text-[11px] text-[var(--fg-muted)] hover:bg-[var(--surface-2)] hover:text-[var(--fg)]"
          >
            <RotateCcw className="h-3 w-3" />
            Reset sort
          </button>
          )}
        </div>
  ) : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {!compactControls ? sortControls : listContext ? listContext.sortTarget && createPortal(sortControls, listContext.sortTarget) : <>
        <button type="button" onClick={() => setSortOpen(true)} className="min-h-11 shrink-0 border-b border-[var(--border)] px-3 text-left text-xs text-[var(--fg-muted)]">Sort · {sortSummary}</button>
        <Modal open={sortOpen} onClose={() => setSortOpen(false)} title="Sort order" width="md">{sortControls}</Modal>
      </>}
      {(outsideSorts.length > 0 || withoutHeaders && multiSortLimit > 1) && <div role="group" aria-label="Active sort columns" className="flex min-h-11 shrink-0 items-center gap-1 overflow-x-auto border-b border-[var(--border)] px-2 text-xs [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {outsideSorts.map(entry => <div key={entry.id} className="inline-flex shrink-0 items-center rounded border border-[var(--border)]">
          <button type="button" aria-label={`Reverse ${columnLabel(entry.id)} sort`} onClick={() => toggleSort(entry.id, sortColumn(entry.id)?.columnDef.meta as ScoutColumnMeta ?? {})} className="min-h-11 px-2">{sorting.findIndex(s => s.id === entry.id) + 1} · {columnLabel(entry.id)} {entry.desc ? "↓" : "↑"}</button>
          <button type="button" aria-label={`Remove ${columnLabel(entry.id)} sort`} onClick={() => removeSort(entry.id)} className="min-h-11 min-w-11 border-l border-[var(--border)]">×</button>
        </div>)}
        {withoutHeaders && sorting.length < multiSortLimit && <select aria-label="Add sort column" value="" onChange={event => { const column = table.getColumn(event.target.value); if (column) toggleSort(column.id, column.columnDef.meta as ScoutColumnMeta ?? {}); }} className="min-h-11 shrink-0 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2">
          <option value="">+ Sort</option>
          {table.getAllLeafColumns().filter(column => column.getCanSort() && !sorting.some(entry => entry.id === column.id)).map(column => <option key={column.id} value={column.id}>{columnLabel(column.id)}</option>)}
        </select>}
      </div>}
      {sortNotice && <p role="status" className="shrink-0 px-3 py-1 text-xs text-[var(--yellow)]">{sortNotice}</p>}
      {canFund && fundamentals.error && <p role="status" className="shrink-0 px-3 py-2 text-xs text-[var(--yellow)]">{fundamentals.error.message} Review the private connection in Snapshot info. Missing scores cannot pass a fundamental minimum.</p>}
      {chartGrid && layout === "grid" ? <ChartGrid date={chartGrid.date} scope={chartGrid.scope} etf={chartGrid.etf} rows={rows.map(r => r.original as T & GridRow)} onOpen={onRowClick ? (row, ordered) => onRowClick(row, ordered) : undefined} /> : <div ref={scrollRef} onScroll={rememberScroll} className="flex-1 overflow-auto scrollbar-thin">
        {rowCards ? rowCards(rows.map(r => r.original)) : <table className="scout-table">
        <thead>
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id}>
              {hg.headers.map((header) => {
                const meta = (header.column.columnDef.meta ?? {}) as ScoutColumnMeta;
                const canSort = header.column.getCanSort();
                const sorted = header.column.getIsSorted();
                const sortRank = sorting.findIndex((s) => s.id === header.column.id);
                const sortOrder = sortRank >= 0 ? sortRank + 1 : null;
                return (
                  <th
                    key={header.id}
                    style={canSort ? { paddingTop: 0, paddingBottom: 0 } : undefined}
                    aria-sort={sorted ? isComposite ? "other" : sorted === "asc" ? "ascending" : "descending" : undefined}
                    className={cn(
                      canSort && "sortable",
                      meta.align === "right" && "num",
                      meta.align === "center" && "text-center",
                      meta.pin && "pin-left",
                      meta.thClass
                    )}
                  >
                    <span className="inline-flex items-center gap-1">
                    <button type="button" disabled={!canSort} title={canSort ? "Click adds this column to the same multisort used by Controls. Click a selected column to reverse its direction; × removes it. Multiple columns use Composite ranking." : undefined} aria-label={canSort ? sorted ? `${columnLabel(header.column.id)} sort ${sortRank + 1}, ${sorted === "desc" ? "descending" : "ascending"}. Reverse direction` : `Add ${columnLabel(header.column.id)} sort` : undefined} onClick={canSort ? () => toggleSort(header.column.id, meta) : undefined} className={cn("inline-flex min-h-11 items-center gap-1 text-inherit", meta.align === "right" && "flex-row-reverse")}>
                      {flexRender(header.column.columnDef.header, header.getContext())}
                      {canSort &&
                        (sorted === "asc" ? (
                          <ChevronUp className="h-3 w-3 text-[var(--accent-strong)]" />
                        ) : sorted === "desc" ? (
                          <ChevronDown className="h-3 w-3 text-[var(--accent-strong)]" />
                        ) : (
                          <ChevronsUpDown className="h-3 w-3 text-[var(--fg-faint)]" />
                        ))}
                      {sortOrder != null && (
                        <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full border border-[var(--accent)]/40 bg-[var(--accent-bg)] px-1 text-[10px] font-semibold leading-none text-[var(--accent-strong)]">
                          {sortOrder}
                        </span>
                      )}
                    </button>
                    {sorted && <button type="button" aria-label={`Remove ${columnLabel(header.column.id)} sort`} title="Remove this sort column" onClick={() => removeSort(header.column.id)} className="inline-flex min-h-11 min-w-11 items-center justify-center text-sm text-[var(--fg-muted)] hover:text-[var(--fg)]">×</button>}
                    </span>
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {rows.slice(0, renderLimit).map((row) => {
            const id = getRowId ? getRowId(row.original) : row.id;
            const activeSelectedId = selectedId ?? rememberedSelectedId;
            return (
              <tr
                key={row.id}
                data-selected={activeSelectedId != null && id === activeSelectedId ? "true" : undefined}
                className={rowClassName?.(row.original)}
                onPointerDown={onRowClick ? () => rememberSelected(id) : undefined}
                onClick={onRowClick ? () => {
                  rememberSelected(id);
                  onRowClick(row.original, table.getRowModel().rows.map((r) => r.original));
                } : undefined}
              >
                {row.getVisibleCells().map((cell) => {
                  const meta = (cell.column.columnDef.meta ?? {}) as ScoutColumnMeta;
                  return (
                    <td
                      key={cell.id}
                      className={cn(
                        meta.align === "right" && "num",
                        meta.align === "center" && "text-center",
                        meta.pin && "pin-left"
                      )}
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  );
                })}
              </tr>
            );
          })}
          {rows.length === 0 && (
            <tr>
              <td colSpan={columns.length} className="p-0">
                {emptyState}
              </td>
            </tr>
          )}
        </tbody>
        </table>}
        {!rowCards && rows.length > renderLimit && <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] p-3 text-xs"><span>{renderLimit} displayed · {rows.length} matching results</span><button type="button" onClick={() => setRowLimit(renderLimit + 200)} className="min-h-11 rounded border border-[var(--border)] px-3">Show next {Math.min(200, rows.length - renderLimit)}</button></div>}
      </div>}
    </div>
  );
}
