"use client";
import { useEffect, useRef, type MouseEvent } from "react";
import Link from "next/link";
import { usePersistentState } from "@/lib/usePersistentState";
import { useCurrentReturnHref, buildDetailHref } from "@/lib/navigation";
import { saveReviewQueue } from "@/lib/personalReview";
import { fmtPrice, fmtPct } from "@/lib/format";
import { MiniChart } from "./MiniChart";
import { WatchStar } from "./table/cells";

export type GridRow = { ticker: string; price?: number | null; close?: number | null; last_close?: number | null; rs_rating?: number | null; primary_setup?: string | null; stage?: number; rvol20?: number | null; return1dPct?: number | null; ytdReturnPct?: number | null; gapPct?: number | null; last_bar?: string | null; data_status?: string | null; fundamental_growth?: number | null; fundamental_value?: number | null };
export const gridButton = "min-h-11 rounded border border-[var(--border)] px-3 text-xs";
export function GridToggle({ value, onChange }: { value: string; onChange: (v: "table" | "grid") => void }) {
  return <div className="inline-flex gap-1" aria-label="Result layout">{(["table", "grid"] as const).map(v => <button key={v} type="button" aria-pressed={value === v || value === "gallery" && v === "grid"} onClick={() => onChange(v)} className={`${gridButton} ${value === v || value === "gallery" && v === "grid" ? "bg-[var(--surface-3)] text-[var(--accent-strong)]" : ""}`}>{v === "table" ? "Table" : "Grid"}</button>)}</div>;
}
export function ChartGrid<T extends GridRow>({ date, rows, scope, onOpen, etf = false }: { date: string; rows: T[]; scope: string; onOpen?: (row: T, ordered: T[]) => void; etf?: boolean }) {
  const from = useCurrentReturnHref();
  const [range, setRange] = usePersistentState<"1y" | "2y" | "5y">("scout:gallery:range", "5y");
  const [frequency, setFrequency] = usePersistentState<"w" | "d">("scout:gallery:freq", "w");
  const [position, setPosition] = usePersistentState(`scout:grid:${scope}:position`, { signature: "", page: 0, top: 0 });
  const signature = `${date}:${rows.map(r => r.ticker).join(",")}`;
  const page = position.signature === signature ? Math.min(position.page, Math.max(0, Math.ceil(rows.length / 24) - 1)) : 0;
  const ref = useRef<HTMLDivElement>(null);
  const restoreTop = position.signature === signature ? position.top : 0;
  useEffect(() => { if (ref.current) ref.current.scrollTop = restoreTop; }, [signature, page, restoreTop]);
  const remember = () => setPosition({ signature, page, top: ref.current?.scrollTop ?? 0 });
  const open = (event: MouseEvent<HTMLAnchorElement>, row: T) => {
    remember(); saveReviewQueue(date, from, rows.map(r => r.ticker));
    if (onOpen && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && event.button === 0) { event.preventDefault(); onOpen(row, rows); }
  };
  const days = range === "5y" ? 1260 : range === "2y" ? 504 : 252;
  return <div className="flex min-h-0 flex-1 flex-col" data-chart-grid>
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--border)] px-3 py-1">
      <select aria-label="Grid chart range" className={gridButton} value={`${range}:${frequency}`} onChange={e => { const [r,f] = e.target.value.split(":"); setRange(r as typeof range); setFrequency(f as typeof frequency); }}>
        <option value="5y:w">5Y weekly</option><option value="1y:d">1Y daily</option><option value="1y:w">1Y weekly</option><option value="2y:w">2Y weekly</option><option value="2y:d">2Y daily</option><option value="5y:d">5Y daily</option>
      </select>
      <span className="ml-auto text-xs">{rows.length ? page * 24 + 1 : 0}–{Math.min((page + 1) * 24, rows.length)} / {rows.length}</span>
      <button className={gridButton} aria-label="Previous grid page" disabled={!page} onClick={() => setPosition({ signature, page: page - 1, top: 0 })}>‹</button><button className={gridButton} aria-label="Next grid page" disabled={(page + 1) * 24 >= rows.length} onClick={() => setPosition({ signature, page: page + 1, top: 0 })}>›</button>
    </div>
    <div ref={ref} className="min-h-0 flex-1 overflow-auto p-3 scrollbar-thin"><div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
      {rows.slice(page * 24, (page + 1) * 24).map(r => <article key={r.ticker} className="min-w-0 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2.5" data-chart-card={r.ticker}>
        <div className="flex items-center gap-2"><WatchStar ticker={r.ticker} /><Link prefetch={false} className="inline-flex min-h-11 items-center font-mono text-sm font-semibold" href={buildDetailHref(date, r.ticker, from)} onClick={e => open(e, r)}>{r.ticker}</Link><span className="ml-auto text-sm">{fmtPrice(r.price ?? r.close ?? r.last_close)}</span></div>
        <Link prefetch={false} aria-label={`Open ${r.ticker} chart`} href={buildDetailHref(date, r.ticker, from)} onClick={e => open(e, r)}><MiniChart date={date} ticker={r.ticker} days={days} weekly={frequency === "w"} width={360} height={160} /></Link>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--fg-muted)]">{r.rs_rating != null && <span>RS {Math.round(r.rs_rating)}</span>}{r.primary_setup && <span>{r.primary_setup.replaceAll("_", " ")}</span>}{r.stage != null && <span>Stage {r.stage}</span>}{r.rvol20 != null && <span>RVOL {r.rvol20.toFixed(2)}×</span>}{r.return1dPct != null && <span>1D {fmtPct(r.return1dPct)}</span>}{r.ytdReturnPct != null && <span>YTD {fmtPct(r.ytdReturnPct)}</span>}{r.gapPct != null && <span>Gap {fmtPct(r.gapPct)}</span>}</div>
        {!etf && ("fundamental_growth" in r || "fundamental_value" in r) && <p className="mt-2 text-xs text-[var(--fg-muted)]">Growth {r.fundamental_growth?.toFixed(1) ?? "—"} · Value {r.fundamental_value?.toFixed(1) ?? "—"}</p>}
        {r.data_status && r.data_status !== "OK" && <p className="mt-1 text-xs text-[var(--yellow)]">{r.data_status} · {r.last_bar ?? "date unknown"}</p>}
      </article>)}
    </div>{!rows.length && <p className="p-4 text-sm text-[var(--fg-muted)]">No results match this view.</p>}</div>
  </div>;
}
