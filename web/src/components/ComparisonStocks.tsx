"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { StageComparisonRow, StageMethod, StageNumber } from "@/lib/types";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { ErrorState } from "./ui/ErrorState";
import styles from "./StageBreadthOverview.module.css";

const number = new Intl.NumberFormat("hr-HR", { maximumFractionDigits: 2 });
function weight(row: StageComparisonRow, stage: StageNumber | undefined, blend: boolean) {
  if (!stage) return 1;
  const simple = Number(row.stage === stage);
  return blend ? (simple + Number(row.stockScoutStage === stage)) / 2 : simple;
}

function combinedLabel(row: StageComparisonRow) {
  return row.stage === row.stockScoutStage ? "S" + row.stage : `½ S${row.stockScoutStage} + ½ S${row.stage}`;
}

export function ComparisonStocks({ date, method, sector, stage, clear, disagreements }: {
  disagreements: boolean;
  date: string; method: StageMethod; sector?: string; stage?: StageNumber; clear: () => void;
}) {
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(60);
  const returnHref = useCurrentReturnHref();
  const q = useQuery({ queryKey: ["stage-comparison", date], queryFn: () => api.stageComparison(date), retry: false });
  if (q.isPending) return <p className={styles.message} role="status">Učitavanje dionica…</p>;
  if (q.isError) return <ErrorState title="Popis nije učitan" onRetry={() => q.refetch()} />;
  if (!q.data.available) return <p className={styles.message}>Za ovu sjednicu nema izračuna Deepvue replike.</p>;
  const blend = method === "blend";
  const hasMiddleAverage = q.data.rows[0]?.sma30 !== undefined;
  const scoped = q.data.rows.filter(r => (sector === undefined || sector === (r.sector ?? "")) && (!disagreements || (r.stage === 2) !== (r.stockScoutStage === 2)) && weight(r, stage, blend) > 0);
  const filtered = scoped.filter(r => r.ticker.includes(search.trim().toUpperCase()));
  const scope = [sector === "" ? "Nepoznat sektor" : sector, disagreements ? "Razlike u S2" : stage && "S" + stage].filter(Boolean).join(" · ");
  return <div className={styles.stockScroll}><section className={styles.overview}>
    <header className={styles.heading}><h2>{scope || "Sve dionice"} · {number.format(scoped.length)} dionica</h2>
      {scope && <button className={styles.rankLink} type="button" onClick={clear}>Sve dionice</button>}</header>
    {disagreements && <p className={styles.metricNote}>Jedna metoda svrstava dionicu u S2, a druga u drugu fazu. Usporedba uključuje dionice koje imaju oba izračuna.</p>}
    {blend && stage && <p className={styles.metricNote}>Doprinos fazi S{stage}: {number.format(scoped.reduce((sum, r) => sum + weight(r, stage, true), 0))} bodova. Svaka dionica na popisu pojavljuje se jednom.</p>}
    <label className={styles.search}>Ticker <input type="search" placeholder="Pretraži dionice" value={search} onChange={e => {setSearch(e.target.value); setLimit(60);}} /></label>
    <table className={styles.comparison}><thead><tr><th>Ticker</th><th>StockScout</th><th>Deepvue<br/>replika</th>
      <th>{blend ? stage ? "Doprinos" : "50/50" : <>Prosjeci<br/>{hasMiddleAverage ? "10 / 30 / 40 tj." : "10 / 40 tj."}</>}</th></tr></thead>
      <tbody>{filtered.slice(0, limit).map(r => <tr key={r.ticker}><th scope="row">
        <Link prefetch={false} href={buildDetailHref(date, r.ticker, returnHref)}>{r.ticker}</Link></th>
        <td>S{r.stockScoutStage}</td><td>S{r.stage}</td><td>{blend ? stage ? number.format(weight(r, stage, true)) : combinedLabel(r)
          : [r.sma10, r.sma30, r.sma40].filter(v => v !== undefined).map(v => number.format(v)).join(" / ")}</td></tr>)}</tbody>
    </table>
    {!filtered.length && <p className={styles.message}>Nema dionica za ovaj odabir.</p>}
    {filtered.length > limit && <button type="button" className={styles.moreStocks} onClick={() => setLimit(limit + 100)}>Prikaži još · {limit} / {filtered.length}</button>}
  </section></div>;
}
