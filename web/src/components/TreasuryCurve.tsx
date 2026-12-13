"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { SourceDateNotice } from "./SourceDateNotice";

function Line({ values, labels, unit }: { values: number[]; labels: string[]; unit: string }) {
  if (values.length < 2) return null;
  const low = Math.min(...values, 0);
  const high = Math.max(...values, 0);
  const span = high - low || 1;
  const y = (value: number) => 140 - (value - low) / span * 120;
  const x = (index: number) => 40 + index / (values.length - 1) * 500;
  return <svg viewBox="0 0 560 175" role="img" aria-label={`${unit}: ${labels[0]} to ${labels.at(-1)}, latest ${values.at(-1)?.toFixed(2)}`} className="w-full">
    <line x1="40" x2="540" y1={y(0)} y2={y(0)} stroke="var(--border-strong)" strokeDasharray="4 4" />
    <text x="2" y="22" fill="var(--fg-muted)" fontSize="11">{high.toFixed(1)}</text>
    <text x="2" y="142" fill="var(--fg-muted)" fontSize="11">{low.toFixed(1)}</text>
    <polyline points={values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} fill="none" stroke="var(--accent-strong)" strokeWidth="2" />
    {values.length <= 15 && values.map((v, i) => <g key={labels[i]}><circle cx={x(i)} cy={y(v)} r="3" fill="var(--accent-strong)"><title>{labels[i]}: {v.toFixed(2)}%</title></circle><text x={x(i)} y="164" textAnchor="middle" fill="var(--fg-muted)" fontSize="10">{labels[i]}</text></g>)}
    {values.length > 15 && <><text x="40" y="164" fill="var(--fg-muted)" fontSize="11">{labels[0]}</text><text x="540" y="164" textAnchor="end" fill="var(--fg-muted)" fontSize="11">{labels.at(-1)}</text></>}
  </svg>;
}

export function TreasuryCurve({ date }: { date: string }) {
  const q = useQuery({ queryKey: ["yield-curve", date], queryFn: () => api.yieldCurve(date), retry: false });
  const curve = q.data?.curve.filter((row) => Number.isFinite(row.yield_pct)) ?? [];
  const spread = q.data?.spread_2s10s.filter((row) => Number.isFinite(row.value)) ?? [];
  const latest = spread.at(-1);
  return <section className="mb-5 rounded-lg border border-[var(--border)] bg-[var(--surface-1)] p-3 sm:p-4" aria-label="US Treasury yield curve">
    <h2 className="text-sm font-semibold">US Treasury · credit and rates context</h2>
    {q.isLoading ? <p className="mt-2 text-xs text-[var(--fg-muted)]">Loading Treasury observations…</p> : q.error ? <p className="mt-2 text-xs text-[var(--fg-muted)]">Treasury data is unavailable in this snapshot. <button className="underline" onClick={() => q.refetch()}>Retry</button></p> : <>
      <div className="mt-2"><SourceDateNotice source={q.data?.as_of} selectedRun={date} label="Treasury curve" /></div>
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div><h3 className="text-xs font-medium">Par yields · %</h3>{curve.length ? <>
          <Line values={curve.map((r) => r.yield_pct)} labels={curve.map((r) => r.tenor)} unit="Treasury par yield percent" />
          <details className="text-xs"><summary className="cursor-pointer py-2 text-[var(--fg-muted)]">Exact yields and dates</summary><dl className="grid grid-cols-3 gap-2">{curve.map((row) => <div key={row.tenor}><dt className="text-[var(--fg-muted)]">{row.tenor}</dt><dd>{row.yield_pct.toFixed(2)}% · {row.as_of}</dd></div>)}</dl></details>
        </> : <p className="mt-3 text-xs text-[var(--fg-muted)]">No curve observation available for this session.</p>}</div>
        <div><h3 className="text-xs font-medium">10Y − 2Y spread · percentage points</h3>
          {latest ? <><p className="mt-2 text-xs">{latest.value >= 0 ? "+" : ""}{latest.value.toFixed(2)} pp · {latest.time} · {latest.value < 0 ? "inverted" : "positive spread"}</p><Line values={spread.map((r) => r.value)} labels={spread.map((r) => r.time)} unit="10Y minus 2Y percentage points" /></> : <p className="mt-3 text-xs text-[var(--fg-muted)]">Spread history unavailable.</p>}
        </div>
      </div>
      <p className="mt-2 text-[11px] leading-relaxed text-[var(--fg-muted)]">Daily Treasury observations · {q.data?.status ?? "unknown"}. The yield curve provides rates context; HY remains a separate credit input. <a href="https://home.treasury.gov/resource-center-data-chart-center/interest-rates" target="_blank" rel="noreferrer" className="underline">US Treasury source</a></p>
    </>}
  </section>;
}
