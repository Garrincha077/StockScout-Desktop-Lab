"use client";
import { useState } from "react";
import { usePrivateFundamentals } from "@/lib/usePrivateFundamentals";
import { FUNDAMENTAL_MODEL, fundamentalScores } from "@/lib/fundamentalScores";

const button = "min-h-11 rounded border border-[var(--border)] px-3 text-xs";
export function PrivateFundamentalAccess() {
  const q = usePrivateFundamentals();
  const [draft, setDraft] = useState("");
  return <section className="space-y-3 rounded border border-[var(--border)] p-4">
    <h2 className="font-semibold">Automatic private fundamentals</h2>
    <p className="text-xs text-[var(--fg-muted)]">FMP with Yahoo fallback · finished nightly reference. Enter your personal access key once per browser. This is separate from your provider API key.</p>
    <form className="flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); q.setKey(draft.trim()); q.setSource("automatic"); setDraft(""); }}><input aria-label="Private fundamentals access key" type="password" autoComplete="off" value={draft} onChange={e => setDraft(e.target.value)} placeholder="Personal access key" className="min-h-11 min-w-0 flex-1 rounded border border-[var(--border)] bg-[var(--surface-0)] px-3 text-sm" /><button disabled={!draft.trim()} className={button}>Connect</button></form>
    <label className="flex min-h-11 flex-wrap items-center gap-2 text-xs">Source<select aria-label="Fundamental data source" value={q.source} onChange={e => q.setSource(e.target.value === "manual" ? "manual" : "automatic")} className={button}><option value="automatic">Automatic FMP / Yahoo</option><option value="manual">Manual inputs / imported FMP</option></select></label>
    {q.key && <button className={button} onClick={() => q.setKey("")}>Disconnect this browser</button>}
    <p role="status" className="text-xs text-[var(--fg-muted)]">{q.source === "manual" ? "Manual inputs are selected and preserved." : q.isFetching ? "Loading private financial reference…" : q.error ? q.error.message : q.key && q.data ? `${q.data.coverage.observed}/${q.data.coverage.universe} companies observed · ${q.data.coverage.growthComplete} complete growth inputs · refreshed ${q.data.generatedAt.slice(0, 10)}` : "Not connected. Your personal notes, drawings and alert rules stay in this browser."}</p>
  </section>;
}
export function AutomaticFundamentalsCard({ ticker, date }: { ticker: string; date: string }) {
  const q = usePrivateFundamentals();
  if (q.source === "manual") return null;
  const row = q.key ? q.data?.rows.find(r => r.ticker === ticker) : undefined;
  const scores = fundamentalScores(row, date, q.data?.sessionDate ?? "");
  return <section className="space-y-3 rounded border border-[var(--border)] p-4 text-xs" data-fundamental-card>
    <h2 className="text-sm font-semibold">Fundamentals · Growth / Value</h2>
    {!q.key ? <p>Connect private fundamentals in <a className="underline" href="/settings">Snapshot info</a>.</p> : q.error ? <p role="status">{q.error.message}</p> : q.isFetching && !q.data ? <p>Loading financial reference…</p> : <>
      <div className="grid grid-cols-2 gap-3">{([['StockScout Growth',scores.growth],['Ryan Value',scores.value]] as const).map(([label,s]) => <div key={label}><p className="text-[var(--fg-muted)]">{label}</p><p className="mt-1 font-mono text-xl">{s.score?.toFixed(1) ?? "—"}<span className="text-xs text-[var(--fg-faint)]"> / 100</span></p><p className="mt-1 text-[var(--fg-muted)]">Coverage {s.coverage}/100</p></div>)}</div>
      <p className="text-[var(--fg-muted)]">{scores.currentReference ? "Current financial reference" : "Historical availability checked"} · Growth {row?.growth.source || row?.source || "Not refreshed yet"} · retrieved {row?.growth.observedAt?.slice(0,10) ?? "—"} · fiscal quarter {row?.growth.periodEnd ?? "—"} · publication {row?.growth.publicDate ?? "unknown"}</p>
      {row?.value && <p className="text-[var(--fg-muted)]">Value {row.value.source} · quote {row.value.date} · retrieved {row.value.observedAt?.slice(0,10) ?? "—"}</p>}
      {row?.growth.epsTurnaround && <p>EPS turnaround: loss / zero → profit. EPS change {row.growth.epsChange?.toFixed(2)}; percentage unavailable.</p>}
      {scores.reason && <p className="text-[var(--yellow)]">{scores.reason}</p>}
      <details><summary className="min-h-11 cursor-pointer py-3">Components and formulas</summary><p className="mb-3 text-[var(--fg-muted)]">{FUNDAMENTAL_MODEL} · only financial data. Positive growth and margins score linearly up to each cap. Quarterly revenue trends can reflect seasonality. Ryan Value v1 uses its existing piecewise thresholds.</p><dl className="grid grid-cols-2 gap-3">{[...scores.growth.parts, ...scores.value.parts].map(part => <div key={part.key}><dt>{part.label}</dt><dd className="text-[var(--fg-muted)]">{part.value?.toFixed(2) ?? "—"}{"cap" in part ? `% · cap ${part.cap}%` : ""} · {part.points?.toFixed(1) ?? "—"}/{part.max} points</dd></div>)}</dl><p className="mt-3">Inventory QoQ: {row?.growth.inventoryQoQ?.toFixed(1) ?? "—"}% · context only, no score points.</p></details>
    </>}
  </section>;
}
