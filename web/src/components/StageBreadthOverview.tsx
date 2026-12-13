"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { runHref } from "@/lib/runs";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { StageCounts, StageMethod, StageNumber, StagePoint } from "@/lib/types";
import { ErrorState } from "./ui/ErrorState";
import styles from "./StageBreadthOverview.module.css";

const stages = [1, 2, 3, 4] as const;
const colors = ["", "#90a1ba", "#5999ff", "#dfb73b", "#ea58ae"];
const names = ["", "Basing", "Advancing", "Topping", "Declining"];
const number = new Intl.NumberFormat("hr-HR");
const percent = new Intl.NumberFormat("hr-HR", { maximumFractionDigits: 1 });
const share = (count: number, total: number) => total ? count * 100 / total : 0;
const portion = (count: number, total: number) => total ? percent.format(share(count, total)) + "%" : "—";
const label = (day: string) => day.split("-").reverse().join(".");
const stamp = (day: string) => Date.parse(day + "T00:00:00Z");
export type StageSelection = { sector?: string; stage?: StageNumber };

function Distribution({ counts, total }: { counts: StageCounts; total: number }) {
  return <div className={styles.distribution} aria-hidden="true">{stages.map(s =>
    <span key={s} style={{ width: share(counts[s], total) + "%", background: colors[s] }} />
  )}</div>;
}

function History({ points, blend }: { points: StagePoint[]; blend: boolean }) {
  const [visible, setVisible] = useState<StageNumber[]>([2, 4]);
  const [picked, setPicked] = useState<string | null>(null);
  const current = points.find(p => p.date === picked) ?? points.at(-1);
  if (!current) return null;
  const first = points[0], last = points[points.length - 1];
  const start = stamp(first.date), duration = stamp(last.date) - start;
  const x = (p: StagePoint) => duration ? 2 + 396 * (stamp(p.date) - start) / duration : 200;
  const y = (p: StagePoint, s: StageNumber) => 112 - share(p.counts[s], p.total) * 1.08;
  function selectAt(e: React.PointerEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const pos = (e.clientX - rect.left) * 400 / rect.width;
    setPicked(points.reduce((best, p) => Math.abs(x(p) - pos) < Math.abs(x(best) - pos) ? p : best).date);
  }
  return <section className={styles.panel} aria-label="Povijest tržišnih faza">
    <div className={styles.heading}><h3>Povijest udjela</h3><div className={styles.legend}>{stages.map(s =>
      <button key={s} type="button" aria-pressed={visible.includes(s)} style={{ color: colors[s] }}
        onClick={() => setVisible(v => v.includes(s) ? v.filter(k => k !== s) : [...v, s])}>S{s}</button>
    )}</div></div>
    <div className={styles.plot}>
      <div className={styles.axis}><span>100%</span><span>50%</span><span>0%</span></div>
      <svg viewBox="0 0 400 116" preserveAspectRatio="none" role="slider" tabIndex={0}
        aria-label="Burzovna sjednica" aria-valuemin={1} aria-valuemax={points.length}
        aria-valuenow={points.indexOf(current) + 1} aria-valuetext={label(current.date)}
        onKeyDown={e => {
          const i = points.indexOf(current);
          const positions: Record<string, number> = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: points.length - 1 };
          const target = positions[e.key];
          if (target !== undefined) { e.preventDefault(); setPicked(points[Math.max(0, Math.min(points.length - 1, target))].date); }
        }} onPointerDown={selectAt} onPointerMove={e => { if (e.buttons === 1) selectAt(e); }}>
        {[4, 58, 112].map(pos => <line key={pos} x1="0" x2="400" y1={pos} y2={pos} stroke="var(--border)" />)}
        <line x1={x(current)} x2={x(current)} y1="4" y2="112" stroke="var(--fg-faint)" strokeDasharray="2 3" />
        {visible.map(s => <g key={s} fill={colors[s]}>
          <path d={points.map((p, i) => p.total
            ? `${i && points[i - 1].total && p.previousSession === points[i - 1].date ? "L" : "M"}${x(p)},${y(p,s)}`
            : "").join(" ")} fill="none" stroke={colors[s]} strokeWidth="2" vectorEffect="non-scaling-stroke" />
          {points.filter(p => p.total).map(p => <circle key={p.date} cx={x(p)} cy={y(p,s)} r={p.date === current.date ? 3 : 1.6} />)}
        </g>)}
      </svg>
    </div>
    <div className={styles.axisDates}><span>{label(first.date)}</span><span>{label(last.date)}</span></div>
    <div className={styles.readout} aria-live="polite"><b>{label(current.date)}</b> · {number.format(current.total)} dionica
      {!current.weekComplete && " · Tjedan u tijeku"}
      <div>{stages.filter(s => visible.includes(s)).map(s => <span key={s} style={{ color: colors[s] }}>
        S{s} {portion(current.counts[s], current.total)} ({number.format(current.counts[s])}{blend ? " bod." : ""})
      </span>)}</div>
    </div>
  </section>;
}

export function StageBreadthOverview({ date, origin, open, method }: {
  method: StageMethod; date: string; origin: string | null; open: (selection: StageSelection) => void;
}) {
  const q = useQuery({ queryKey: ["stage-breadth", date, method], queryFn: () => api.stageBreadth(date, method), retry: false });
  useEffect(() => {
    if (origin !== null && q.data?.available) {
      const row = document.getElementById("stage-sector-" + origin);
      row?.scrollIntoView({ block: "nearest" });
      row?.focus({ preventScroll: true });
    }
  }, [origin, q.data]);
  if (q.isPending) return <p className={styles.message} role="status">Učitavanje faza…</p>;
  if (q.isError) return <ErrorState title="Pregled faza nije učitan" message="Pokušajte ponovno." onRetry={() => q.refetch()} />;
  if (!q.data.available) return <div className={styles.message}>Za ovu sjednicu nema pregleda za odabranu metodu.
    <button type="button" onClick={() => open({})}>Otvori popis dionica</button></div>;
  const { market, sectors, coverage, history, weekly } = q.data;
  const blend = method === "blend";
  const unit = blend ? "bodova" : "dionica";
  return <div className={styles.overview}>
    <header className={styles.heading}><div><h2>Tržišne faze</h2><p>{label(market.date)} · {market.weekComplete ? "Završen tjedan" : "Tjedan u tijeku"}</p></div>
      <details className={styles.coverage}><summary>{number.format(market.total)}{coverage.scanned !== null && " / " + number.format(coverage.scanned)} klasificirano</summary>
        <p>{method !== "stockscout" ? <>Polazni skup: {coverage.scanned} · Nedostaje aktualna cijena: {coverage.missingFreshChart} · Nedovoljna povijest: {coverage.insufficientHistory}</> : <>Prije filtra likvidnosti: {coverage.universe ?? "—"} · Isključeno prije dohvata: {coverage.illiquidExcluded ?? "—"} · Nedovoljna povijest: {coverage.insufficientHistory ?? "—"}</>}</p></details>
    </header>
    {method !== "stockscout" && <details className={styles.rules}><summary>{blend ? "50/50 · svaka metoda daje pola glasa" : "Kako Deepvue replika određuje fazu"}</summary>
      {blend && <p>Obje metode moraju imati izračun za dionicu. Ako se slažu, faza dobiva cijeli bod. Ako se razlikuju, svaka od dvije faze dobiva pola boda. Udio je broj bodova podijeljen brojem dionica.</p>}
      <p>10 i 40 označavaju broj tjedana u brzom i sporom pomičnom prosjeku. Svaki tjedan daje jedno zatvaranje. U tekućem tjednu koristimo posljednju zaključenu sjednicu.</p>
      {market.replicaVersion === 2 ? <>
        <p><b>S2</b> počinje kad je cijena iznad prosjeka za 10, 30 i 40 tjedana, a barem jedan od prosjeka za 10 i 40 tjedana raste u odnosu na prethodni tjedan.</p>
        <p><b>S4</b> traži cijenu ispod oba dugoročna prosjeka (30 i 40 tjedana). Pritom je cijena ispod 10-tjednog prosjeka ili 40-tjedni prosjek i dalje pada. Tako kratak oporavak može ostati u S4.</p>
      </> : <p>S2 traži cijenu iznad oba rastuća prosjeka, a S4 cijenu ispod oba padajuća prosjeka.</p>}
      <p>Kad nijedan uvjet ne vrijedi, nakon pada slijedi S1, a nakon rasta S3. Bez prethodnog trenda brži prosjek iznad sporog daje S3, inače S1.</p>
      <p>To je StockScoutova procjena četiri glavne faze prema Deepvueovim javnim primjerima. Deepvue koristi i prijelazne faze te svoj interni izračun. <a href="https://deepvue.com/indicators/stan-weinstein-stage-analysis-when-to-buy/" target="_blank" rel="noreferrer">Grafikoni faza</a> · <a href="https://deepvue.com/screener/stock-screener-by-trader/stan-weinstein-stage-2-screener/" target="_blank" rel="noreferrer">Pravila za S2</a></p>
    </details>}
    <Distribution counts={market.counts} total={market.total} />
    <div className={styles.cards}>{stages.map(s =>
      <button type="button" key={s} onClick={() => open({stage: s})} aria-label={`S${s}, ${market.counts[s]} ${unit}`}>
        <b style={{ color: colors[s] }}>S{s}</b><small>{names[s]}</small>
        <strong>{portion(market.counts[s], market.total)}</strong><span>{number.format(market.counts[s])}{blend && " bod."}</span>
      </button>)}</div>
    {weekly && <details className={styles.rules}><summary>Ulasci i izlasci iz S2 od {label(weekly.previous)}</summary>
      {weekly.changes?.market.compared ? <p>Ušlo {number.format(weekly.changes.market.entered)} · izašlo {number.format(weekly.changes.market.exited)} {blend ? "bodova" : "dionica"}. Uspoređeno {number.format(weekly.changes.market.compared)} dionica s oba datuma.</p> :
        <p>Za usporedbu je potreban potpuni sken zadnje sjednice prethodnog tjedna s istom metodom.</p>}
    </details>}
    <History points={history} blend={blend} />
    {history.length === 1 && <p className={styles.metricNote}>Prva zabilježena sjednica za ovu metodu. Graf raste sa svakim objavljenim potpunim skenom.</p>}
    <section className={styles.panel}><div className={styles.heading}><h3>Sektori po udjelu S2</h3><Link prefetch={false} className={styles.rankLink} href={runHref(date, `/groups?level=sectors&method=${method}`)}>Usporedi relativnu snagu →</Link></div>
      <p className={styles.metricNote}>{blend ? "Udio S2 je ponderirani udio glasova za fazu rasta." : "Udio S2 pokazuje koliko je dionica sektora u fazi rasta."} Dodirni postotak za popis dionica.</p>
      <table className={styles.table}><thead><tr><th scope="col">Sektor</th>{stages.map(s => <th scope="col" key={s}>S{s}</th>)}<th scope="col">Health</th></tr></thead>
        <tbody>{sectors.map(row => {
          const sector = row.sector ?? "";
          const title = row.sector ?? "Nepoznat sektor";
          const delta = share(row.counts[2], row.total) - share(market.counts[2], market.total);
          return <tr key={sector}><th scope="row">
            <button type="button" id={"stage-sector-" + sector} onClick={() => open({sector})}>{title}<small>{number.format(row.total)}</small></button>
            <Distribution total={row.total} counts={row.counts} /></th>
            {stages.map(s => <td key={s}><button type="button" style={{color: colors[s]}} onClick={() => open({sector, stage: s})}
              aria-label={`${title}, S${s}, ${row.counts[s]} ${unit}`}>{portion(row.counts[s], row.total)}</button></td>)}
            <td>{row.health ? <details className={styles.health}><summary data-health={row.health}>{row.health}</summary>
              <p>S2 sektora {portion(row.counts[2], row.total)} · tržište {portion(market.counts[2], market.total)} · razlika {delta > 0 ? "+" : ""}{percent.format(delta)} p. b.</p>
            </details> : "—"}</td></tr>;
        })}</tbody></table>
      <details className={styles.method}><summary>Health prema udjelu S2</summary>
        <p>StockScout uspoređuje udio S2 sektora s tržištem. Razlika u postotnim bodovima određuje ocjenu: Strong od +20, Healthy od +3, Neutral od −10, Weak ispod −10.</p>
      </details>
    </section>
  </div>;
}
