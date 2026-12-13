"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef, SortingState } from "@tanstack/react-table";
import { Download, RotateCcw, Save } from "lucide-react";
import { api } from "@/lib/api";
import { fmtDollarVol, fmtPct, fmtPrice } from "@/lib/format";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { saveReviewQueue } from "@/lib/personalReview";
import { usePersistentState } from "@/lib/usePersistentState";
import { DEFAULT_SWING_SETTINGS, SWING_PRESETS, SWING_PRESETS_KEY, SWING_SETTINGS_KEY, SWING_SOURCES, defaultSwingRules, isSwingPresetId, selectSwingRows, swingBenchmarkReason, swingRulesAreCustom, validSavedSwingPresets, validSwingSettings, type SavedSwingPreset, type SwingPresetId, type SwingRow, type SwingRules, type SwingSettings } from "@/lib/swing";
import { MobileListControls, usePhoneLayout } from "./MobileListControls";
import { DataTable } from "./table/DataTable";
import { WatchStar } from "./table/cells";
import { ErrorState } from "./ui/ErrorState";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";

const button = "inline-flex min-h-11 items-center justify-center gap-1.5 rounded border border-[var(--border)] px-3 text-xs";
const input = "min-h-11 w-full rounded border border-[var(--border)] bg-[var(--surface-0)] px-3 text-sm";
function NumberRule({ label, value, onChange, min, suffix }: { label: string; value: number; onChange: (v: number) => void; min?: number; suffix?: string }) {
  return <label className="space-y-1 text-xs text-[var(--fg-muted)]"><span>{label}{suffix ? ` (${suffix})` : ""}</span><input aria-label={label} className={input} type="number" value={value} min={min} step="any" onChange={(e) => { if (e.target.value !== "" && Number.isFinite(e.target.valueAsNumber) && (min === undefined || e.target.valueAsNumber >= min)) onChange(e.target.valueAsNumber); }} /></label>;
}
function csvExport(rows: SwingRow[], id: string) {
  const keys = ["ticker", "asOf", "securityType", "close", "return1dPct", "rvol20", "avgDollarVolume20", "ytdReturnPct", "gapPct", "beta252SPY", "new52WeekHigh"] as const;
  const content = [keys.join(","), ...rows.map((row) => keys.map((key) => JSON.stringify(row[key] ?? "")).join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([content], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a"); a.href = url; a.download = `swing-${id}.csv`; a.click(); URL.revokeObjectURL(url);
}
export function SwingTradeView({ date }: { date: string }) {
  const router = useRouter();
  const fromHref = useCurrentReturnHref();
  const phone = usePhoneLayout();
  const q = useQuery({ queryKey: ["swing", date], queryFn: () => api.swing(date), retry: false });
  const [stored, setStored] = usePersistentState<SwingSettings>(SWING_SETTINGS_KEY, DEFAULT_SWING_SETTINGS);
  const settings = validSwingSettings(stored) ? stored : DEFAULT_SWING_SETTINGS;
  const id = settings.selectedPresetId;
  const preset = SWING_PRESETS.find((p) => p.id === id)!;
  const rules = useMemo(() => settings.overrides[id] ?? defaultSwingRules(id), [settings, id]);
  const custom = swingRulesAreCustom(id, rules);
  const [savedRaw, setSaved] = usePersistentState<SavedSwingPreset[]>(SWING_PRESETS_KEY, []);
  const saved = validSavedSwingPresets(savedRaw) ? savedRaw : [];
  const [name, setName] = useState("");
  const [notice, setNotice] = useState("");
  const [sortOverride, setSortOverride] = useState<{ preset: SwingPresetId; sorting: SortingState } | null>(null);
  const sorting = useMemo(() => sortOverride?.preset === id ? sortOverride.sorting : [{ id: preset.metric, desc: true }], [sortOverride, id, preset.metric]);
  const rows = useMemo(() => q.data ? selectSwingRows(q.data, id, rules) : [], [q.data, id, rules]);
  // TanStack's stable tie order becomes alphabetical for every selected metric.
  const tableRows = useMemo(() => [...rows].sort((a, b) => a.ticker.localeCompare(b.ticker)), [rows]);
  const orderedRows = useMemo(() => {
    const s = sorting[0];
    if (!s) return tableRows;
    return [...tableRows].sort((a, b) => {
      const av = a[s.id as keyof SwingRow]; const bv = b[s.id as keyof SwingRow];
      if (av == null) return bv == null ? a.ticker.localeCompare(b.ticker) : 1;
      if (bv == null) return -1;
      const c = typeof av === "number" && typeof bv === "number" ? av - bv : String(av).localeCompare(String(bv));
      return c ? c * (s.desc ? -1 : 1) : a.ticker.localeCompare(b.ticker);
    });
  }, [tableRows, sorting]);
  const update = <K extends keyof SwingRules>(key: K, value: SwingRules[K]) => setStored({ ...settings, overrides: { ...settings.overrides, [id]: { ...rules, [key]: value } } });
  const choose = (next: SwingPresetId) => { setStored({ ...settings, selectedPresetId: next }); setSortOverride(null); setNotice(""); };
  const columns = useMemo<ColumnDef<SwingRow, unknown>[]>(() => [
    { accessorKey: "ticker", header: "Ticker", meta: { pin: true }, cell: ({ row }) => <div className="flex items-center gap-1"><WatchStar ticker={row.original.ticker} /><span className="font-medium" title={row.original.name ?? undefined}>{row.original.ticker}</span></div> },
    { accessorKey: "close", header: "Price", cell: ({ row }) => fmtPrice(row.original.close) },
    { accessorKey: "return1dPct", header: "Δ 1D", cell: ({ row }) => fmtPct(row.original.return1dPct) },
    { accessorKey: "rvol20", header: "RVOL20", cell: ({ row }) => row.original.rvol20 == null ? "—" : `${row.original.rvol20.toFixed(2)}×` },
    { accessorKey: "avgDollarVolume20", header: "Avg $20", cell: ({ row }) => fmtDollarVol(row.original.avgDollarVolume20) },
    { accessorKey: "ytdReturnPct", header: "YTD", cell: ({ row }) => fmtPct(row.original.ytdReturnPct) },
    { accessorKey: "gapPct", header: "Gap", cell: ({ row }) => fmtPct(row.original.gapPct) },
    { accessorKey: "beta252SPY", header: "Beta252 SPY", cell: ({ row }) => row.original.beta252SPY == null ? "—" : row.original.beta252SPY.toFixed(2) },
    { accessorKey: "securityType", header: "Type" },
  ], []);
  const volumeScreen = ["bull_snorts", "rvol3_up", "rvol2_up"].includes(id);
  const active = 2 + Number(rules.requireUpDay) + Number(rules.requireBeta) + Number(volumeScreen) + Number(["doublers_ytd", "highs52", "gappers", "strength_down"].includes(id));
  const controls = <div className="space-y-3 border-b border-[var(--border)] p-3 md:p-4">
    <div className="flex flex-wrap items-center gap-2"><h1 className="mr-auto text-lg font-semibold">Swing Trade</h1><span className="text-xs text-[var(--fg-muted)]">{rows.length} results · {custom ? "Custom" : "Personal liquidity"}</span></div>
    <label className="block space-y-1 text-xs"><span>Screen</span><select aria-label="Swing screen" className={input} value={id} onChange={(e) => { if (isSwingPresetId(e.target.value)) choose(e.target.value); }}>{SWING_PRESETS.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <NumberRule label="Minimum price" value={rules.minPrice} min={0} suffix="$" onChange={(v) => update("minPrice", v)} />
      <NumberRule label="Minimum average dollar volume" value={rules.minAvgDollarVolume20 / 1e6} min={0} suffix="$M / previous 20" onChange={(v) => update("minAvgDollarVolume20", v * 1e6)} />
      {volumeScreen ? <NumberRule label="Minimum RVOL20" value={rules.minRvol20} min={0} suffix="×" onChange={(v) => update("minRvol20", v)} /> : null}
      {rules.requireUpDay ? <NumberRule label="Daily gain greater than" value={rules.minDayGainPct} suffix="%" onChange={(v) => update("minDayGainPct", v)} /> : null}
      {id === "doublers_ytd" ? <NumberRule label="YTD gain greater than" value={rules.minYtdReturnPct} suffix="%" onChange={(v) => update("minYtdReturnPct", v)} /> : null}
      {id === "gappers" ? <NumberRule label="Opening gap greater than" value={rules.minGapPct} suffix="%" onChange={(v) => update("minGapPct", v)} /> : null}
      {rules.requireBeta ? <NumberRule label="Beta252 greater than" value={rules.minBeta} onChange={(v) => update("minBeta", v)} /> : null}
      {id === "strength_down" ? <><label className="space-y-1 text-xs"><span>Down-day benchmark</span><select aria-label="Down-day benchmark" className={input} value={rules.benchmark} onChange={(e) => update("benchmark", e.target.value === "QQQ" ? "QQQ" : "SPY")}><option>SPY</option><option>QQQ</option></select></label><NumberRule label="Benchmark return at most" value={rules.maxMarketReturnPct} suffix="%" onChange={(v) => update("maxMarketReturnPct", v)} /></> : null}
    </div>
    <div className="flex flex-wrap items-center gap-3 text-xs">
      {id === "strength_down" ? <span className="inline-flex min-h-11 items-center">Stock must close green on a benchmark down day</span> : <label className="inline-flex min-h-11 items-center gap-2"><input type="checkbox" checked={rules.requireUpDay} onChange={(e) => update("requireUpDay", e.target.checked)} /> Up Day</label>}
      <label className="inline-flex min-h-11 items-center gap-2"><input type="checkbox" checked={rules.requireBeta} onChange={(e) => update("requireBeta", e.target.checked)} /> Beta252 filter</label>
      <label className="flex min-h-11 items-center gap-2">Securities<select aria-label="Swing security scope" className={input} value={rules.securityScope} onChange={(e) => update("securityScope", e.target.value === "common" ? "common" : "common_adr")}><option value="common_adr">Common + ADR</option><option value="common">Common stocks</option></select></label>
      <button className={button} onClick={() => { const overrides = { ...settings.overrides }; delete overrides[id]; setStored({ ...settings, overrides }); setSortOverride(null); }}><RotateCcw className="h-3.5 w-3.5" /> Reset preset</button>
      <button className={button} onClick={() => csvExport(orderedRows, `${date}-${id}`)}><Download className="h-3.5 w-3.5" /> CSV</button>
    </div>
    <div className="flex flex-wrap gap-2"><input aria-label="Personal Swing preset name" maxLength={100} className={`${input} min-w-0 flex-1`} placeholder="Name a personal preset" value={name} onChange={(e) => setName(e.target.value)} /><button className={button} disabled={!name.trim() || saved.length >= 200} onClick={() => { setSaved([...saved, { id: crypto.randomUUID(), name: name.trim(), presetId: id, rules }]); setName(""); setNotice("Preset saved in this browser. Include it in your personal backup."); }}><Save className="h-3.5 w-3.5" /> Save</button></div>
    {saved.length ? <div className="space-y-1">{saved.map((p) => <div key={p.id} className="flex gap-2"><button className={`${button} flex-1 justify-start`} onClick={() => { setStored({ ...settings, selectedPresetId: p.presetId, overrides: { ...settings.overrides, [p.presetId]: p.rules } }); setSortOverride(null); }}>{p.name}</button><button aria-label={`Delete preset ${p.name}`} className={button} onClick={() => setSaved(saved.filter((s) => s.id !== p.id))}>Delete</button></div>)}</div> : null}
    {notice ? <p role="status" className="text-xs text-[var(--fg-muted)]">{notice}</p> : null}
    <details className="text-xs text-[var(--fg-muted)]"><summary className="min-h-11 cursor-pointer py-3">Definitions and sources</summary><p className="mb-2">This is an EOD screen of the full US stock universe, independent of weekly rankings. Default $5 price / $5M average dollar volume is your personal adaptation. Kell&apos;s published slides use price &gt; $20 and average volume &gt; 500,000 shares.</p><p className="mb-2">RVOL20 = current volume / mean volume of the previous 20 completed sessions. Average dollar volume = mean(close × volume) over those same sessions. YTD uses the last close of the previous calendar year. New highs compare today&apos;s high with the previous 252 sessions. StockScout Beta252 vs SPY uses 252 aligned daily returns; missing history stays unavailable. Unknown security classifications are excluded.</p><p><a href={SWING_SOURCES.kell} target="_blank" rel="noreferrer" className="underline">Kell April 2024 slides</a> · <a href={SWING_SOURCES.deepvue} target="_blank" rel="noreferrer" className="underline">Deepvue Bull Snorts</a>. Strong Move uses Deepvue&apos;s &gt;3% / ≥3× definition; RVOL 2× and 3× use the slide variants.</p></details>
  </div>;
  if (q.isError) return <ErrorState title="Swing data could not be loaded" message={q.error.message} onRetry={() => q.refetch()} />;
  if (q.isLoading || !q.data) return <TableSkeleton />;
  const data = q.data;
  const reason = swingBenchmarkReason(data, id, rules);
  const incomplete = data.coverage.stale + data.coverage.missing;
  const unavailable = data.available === false || !data.rows.length;
  return <div className="flex h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))] flex-col">
    <MobileListControls title={`${preset.name}${custom ? " · Custom" : ""}`} count={rows.length} summary={`$${rules.minPrice} / ${fmtDollarVol(rules.minAvgDollarVolume20)} · EOD`} activeCount={active} controls={controls}>
      <div className={`shrink-0 border-b border-[var(--border)] px-3 py-1.5 text-[11px] ${incomplete || unavailable ? "text-[var(--yellow)]" : "text-[var(--fg-muted)]"}`} role={incomplete || unavailable ? "status" : undefined}>
        {unavailable ? "Swing data is unavailable for this snapshot. An isolated full scan is required." : <><span className="md:hidden">{data.coverage.fresh.toLocaleString()}/{data.coverage.requested.toLocaleString()} fresh · {incomplete.toLocaleString()} stale/missing · {data.coverage.insufficientHistory.toLocaleString()} limited history</span><span className="hidden md:inline">{data.coverage.fresh.toLocaleString()} / {data.coverage.requested.toLocaleString()} fresh · {incomplete.toLocaleString()} stale/missing excluded · {data.coverage.insufficientHistory.toLocaleString()} with some unavailable history metrics</span></>}
      </div>
      {reason ? <p role="status" className="shrink-0 border-b border-[var(--border)] px-3 py-2 text-xs text-[var(--yellow)]">{reason}</p> : null}
      <DataTable chartGrid={{ date, scope: "swing-trade" }} data={tableRows} columns={columns} sorting={sorting} onSortingChange={(v) => setSortOverride({ preset: id, sorting: v })} initialSort={[{ id: preset.metric, desc: true }]} multiSortLimit={1} getRowId={(r) => r.ticker}
        columnVisibility={phone ? { avgDollarVolume20: false, securityType: false, beta252SPY: id === "highs52" || id === "strength_down", ytdReturnPct: id === "doublers_ytd", gapPct: id === "gappers", rvol20: volumeScreen } : undefined}
        onRowClick={(row, actualRows) => { saveReviewQueue(date, fromHref, actualRows.map((r) => r.ticker)); router.push(buildDetailHref(date, row.ticker, fromHref)); }}
        emptyState={<EmptyState title={unavailable ? "Awaiting Swing snapshot" : reason ? "Benchmark condition not met" : "No stocks match these rules"} hint={unavailable ? "The next full nightly scan will publish independent Swing metrics." : "Change the screen or adjust its thresholds in Controls. Missing data never counts as a match."} />} />
    </MobileListControls>
  </div>;
}
