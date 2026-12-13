"use client";

import { useState } from "react";
import { usePersistentState } from "@/lib/usePersistentState";
import { PRIVATE_FMP_KEY, PRIVATE_VALUE_KEY, RYAN_SOURCE, annualGrowth, eligibleDataset, mergePrivateFmp, parseFmpImport, ryanValueScore, validPrivateFmp, validValueInputs, type PrivateFmp, type ValueInput, type ValueInputs } from "@/lib/privateFundamentals";
import { Card, CardHeader } from "./ui/Card";
import { PrivateFundamentalAccess, AutomaticFundamentalsCard } from "./AutomaticFundamentals";
import { usePrivateFundamentals } from "@/lib/usePrivateFundamentals";
const emptyInputs: ValueInputs = { version: 1, rows: [] };
const field = "min-h-11 min-w-0 w-full rounded border border-[var(--border)] bg-[var(--surface-0)] px-2 text-xs";
const button = "inline-flex min-h-11 items-center justify-center rounded border border-[var(--border)] px-3 text-xs";
const percent = (value: number | null) => value === null ? "—" : `${value.toFixed(1)}%`;

export function PrivateFundamentalsImport() {
  const [raw, setData] = usePersistentState<PrivateFmp | null>(PRIVATE_FMP_KEY, null);
  const [notice, setNotice] = useState("");
  const data = validPrivateFmp(raw) ? raw : null;
  return <><PrivateFundamentalAccess /><section className="space-y-3 rounded border border-[var(--border)] p-4 text-sm">
    <h2 className="font-semibold">Private fundamentals and IPO reference</h2>
    <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Import your private FMP file from the independent workflow. Values stay in this browser and are included in your personal backup. The free plan may restrict some companies or statements; unavailable data remains unavailable.</p>
    <label className="block text-xs">Private FMP JSON<input type="file" accept="application/json,.json" className="mt-2 block min-h-11 max-w-full text-xs" onChange={async (event) => {
      const input = event.currentTarget, file = input.files?.[0];
      if (!file) return;
      try {
        if (file.size > 4_000_000) throw new Error("Private import exceeds 4 MB.");
        const next = mergePrivateFmp(data, parseFmpImport(await file.text()));
        const stored = JSON.stringify(next);
        window.localStorage.setItem(PRIVATE_FMP_KEY, stored);
        setData(next);
        setNotice(`Imported ${next.rows.length} tickers · ${next.rows.filter((r) => r.profile.status === "ready").length} profiles · ${next.rows.filter((r) => r.income.status === "ready").length} annual statement datasets. Open a ticker to view private fundamentals.`);
      } catch (error) { setNotice(error instanceof Error ? error.message : "Import failed; previous data retained."); }
      input.value = "";
    }} /></label>
    {data && <p className="text-xs text-[var(--fg-muted)]">{data.rows.length} tickers · imported source session {data.sessionDate} · generated {data.generatedAt.slice(0, 10)} <button type="button" className={`${button} ml-2`} onClick={() => { setData(null); setNotice("Private FMP data cleared from this browser."); }}>Clear private FMP</button></p>}
    {notice && <p role="status" className="text-xs">{notice}</p>}
    <a className="inline-flex min-h-11 items-center text-xs text-[var(--accent-strong)] underline" href="https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/workflows/mobile-nightly.yml" target="_blank" rel="noreferrer">Download the private fundamentals artifact from GitHub</a>
  </section></>;
}

function ValueEditor({ ticker, session, existing, onSave }: { ticker: string; session: string; existing?: ValueInput; onSave: (v: ValueInput) => void }) {
  const [date, setDate] = useState(existing?.date ?? session);
  const [source, setSource] = useState(existing?.source ?? "Manual reference");
  const [values, setValues] = useState(() => ({ pe: existing?.pe?.toString() ?? "", pb: existing?.pb?.toString() ?? "", fcfYieldPct: existing?.fcfYieldPct?.toString() ?? "", debtEquityPct: existing?.debtEquityPct?.toString() ?? "" }));
  const [notice, setNotice] = useState("");
  return <form className="mt-3 space-y-3" onSubmit={(event) => {
    event.preventDefault();
    const numeric = Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value.trim() === "" ? null : Number(value)]));
    const next = { ticker, date, source: source.trim(), ...numeric } as ValueInput;
    if (!validValueInputs({ version: 1, rows: [next] }) || date > session) { setNotice("Use valid numbers, a source and a date no later than this session."); return; }
    try { onSave(next); setNotice("Saved only in this browser."); } catch { setNotice("Could not save; browser storage may be full."); }
  }}>
    <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Use ratios from one dated source. FCF yield and debt/equity use percentages: enter 5 for 5%, and 50 for a 0.5 debt/equity ratio. Blank fields remain unavailable. Negative P/E or P/B and negative debt/equity cannot support this value formula.</p>
    <div className="grid grid-cols-2 gap-2">{([['pe','P/E'],['pb','P/B'],['fcfYieldPct','FCF yield %'],['debtEquityPct','Debt/equity %']] as const).map(([key,label]) => <label key={key} className="space-y-1 text-xs"><span>{label}</span><input aria-label={label} type="number" step="any" className={field} value={values[key]} onChange={(event) => setValues({ ...values, [key]: event.target.value })} /></label>)}</div>
    <label className="block space-y-1 text-xs">Ratios as of<input aria-label="Value ratios date" type="date" max={session} required className={field} value={date} onChange={(event) => setDate(event.target.value)} /></label>
    <label className="block space-y-1 text-xs">Source<input aria-label="Value ratios source" maxLength={200} required className={field} value={source} onChange={(event) => setSource(event.target.value)} /></label>
    <button className={button} type="submit">Save private value inputs</button>{notice && <p role="status" className="text-xs">{notice}</p>}
  </form>;
}

export function PrivateFundamentalsCard({ ticker, date }: { ticker: string; date: string }) {
  const automatic = usePrivateFundamentals();
  const session = date.slice(0, 10);
  const [rawFmp] = usePersistentState<PrivateFmp | null>(PRIVATE_FMP_KEY, null);
  const [rawInputs, setInputs] = usePersistentState<ValueInputs>(PRIVATE_VALUE_KEY, emptyInputs);
  const inputs = validValueInputs(rawInputs) ? rawInputs : emptyInputs;
  const row = validPrivateFmp(rawFmp) ? rawFmp.rows.find((r) => r.ticker === ticker) : undefined;
  const profile = eligibleDataset(row?.profile, session, 7);
  const income = eligibleDataset(row?.income, session, 14);
  const growth = annualGrowth(income, session);
  const valueInput = inputs.rows.find((r) => r.ticker === ticker);
  const value = ryanValueScore(valueInput, session);
  if (automatic.source === "automatic") return <AutomaticFundamentalsCard ticker={ticker} date={date} />;
  return <Card><CardHeader title="Private fundamentals" action={<span className="text-[10px] text-[var(--fg-faint)]">This browser</span>} /><div className="space-y-3 p-4 text-xs">
    <div className="flex items-center justify-between"><span className="font-semibold">Ryan Value</span><span className="font-mono text-base">{value.score === null ? "—" : `${value.score.toFixed(1)} / 100`}</span></div>
    <p className="text-[var(--fg-muted)]">Data coverage {value.coverage}/100 weighted points{value.reason ? ` · ${value.reason}` : ""}. Weekly ranking stays unchanged.</p>
    <details><summary className="cursor-pointer py-2">Formula and private inputs</summary><p className="mt-2 leading-relaxed text-[var(--fg-muted)]">P/E 40 points, P/B 30, FCF yield 20, debt/equity 10. Full score requires four meaningful ratios dated within 30 calendar days of this session. Missing terms receive no substitute score.</p>
      <dl className="mt-2 grid grid-cols-2 gap-2">{value.parts.map((part) => <div key={part.key}><dt className="text-[var(--fg-muted)]">{part.label}</dt><dd>{part.value ?? "—"} · {part.points?.toFixed(2) ?? "—"}/{part.max} pts</dd></div>)}</dl>
      <a href={RYAN_SOURCE} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center text-[var(--accent-strong)] underline">Ryan Hamby formula · MIT</a>
      <ValueEditor key={`${ticker}:${valueInput?.date ?? "new"}`} ticker={ticker} session={session} existing={valueInput} onSave={(next) => {
        const updated: ValueInputs = { version: 1, rows: [...inputs.rows.filter((r) => r.ticker !== ticker), next] };
        window.localStorage.setItem(PRIVATE_VALUE_KEY, JSON.stringify(updated)); setInputs(updated);
      }} />
      {valueInput && <button type="button" className={`${button} mt-2`} onClick={() => setInputs({ version: 1, rows: inputs.rows.filter((r) => r.ticker !== ticker) })}>Clear this ticker&apos;s value inputs</button>}
    </details>
    <details><summary className="cursor-pointer py-2">Annual growth, profitability and IPO</summary>
      <p className="mt-2 text-[var(--fg-muted)]">FMP profile: {row?.profile.status.replace(/_/g, " ") ?? "not imported"} · Annual statements: {row?.income.status.replace(/_/g, " ") ?? "not imported"}. Current company reference; financial periods below are filed annual data.</p>
      {row && (!profile || !income) && <p className="mt-2 text-[var(--fg-muted)]">Values require a fresh successful import: profiles 7 days, statements 14 days. Future fetch dates and unavailable datasets are excluded.</p>}
      {profile && <p className="mt-2">{profile.name} · {profile.sector ?? "Sector unavailable"} · IPO reference {profile.ipoDate && profile.ipoDate <= session ? profile.ipoDate : "—"}</p>}
      <dl className="mt-3 grid grid-cols-2 gap-3">{[['Revenue YoY (FY)',percent(growth.revenueYoY)],['EPS YoY (FY)',growth.epsTurnaround ? 'Loss → profit' : percent(growth.epsYoY)],['Operating margin',percent(growth.operatingMargin)],['Net margin',percent(growth.netMargin)]].map(([label,v]) => <div key={label}><dt className="text-[var(--fg-muted)]">{label}</dt><dd className="mt-1 font-mono">{v}</dd></div>)}</dl>
      {growth.latest && <p className="mt-3 text-[var(--fg-muted)]">Fiscal period {growth.latest.periodEnd} · filed {growth.latest.publicDate} · {growth.latest.currency ?? "currency unavailable"}{!growth.fresh ? " · stale annual period" : ""}.</p>}
      <p className="mt-3 leading-relaxed text-[var(--fg-muted)]">Annual comparisons require consecutive fiscal years and matching currencies. Negative prior EPS is shown as a turnaround, without a misleading percentage. These are observations, separate from Ryan&apos;s value score.</p>
      <a className="inline-flex min-h-11 items-center text-[var(--accent-strong)] underline" href="/settings">Import private FMP data</a>
    </details>
  </div></Card>;
}
