"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { usePathname, useSearchParams } from "next/navigation";
import { useQuery, useQueries } from "@tanstack/react-query";
import { ArrowDown, ArrowUpRight, ChevronDown, ChartNoAxesCombined } from "lucide-react";
import { api } from "@/lib/api";
import { rankGroups, type GroupMetric, type RankedGroup } from "@/lib/groupRanks";
import { usePersistentState } from "@/lib/usePersistentState";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { displayRunLabel, runHref } from "@/lib/runs";
import { StageMethodControl, useStageMethod } from "./StageMethodControl";
import type { SectorBreadth, StageMethod, GroupHistoryRange } from "@/lib/types";
import { TableSkeleton } from "./ui/Skeleton";
import { ErrorState } from "./ui/ErrorState";
import styles from "./GroupsView.module.css";

const RotationChart = dynamic(() => import("./GroupRotationChart").then(m => m.GroupRotationChart), { ssr: false });
type Level = "sectors" | "industries";
const palette = ["#7aa7ff", "#f4bc53", "#55d6ae", "#dc86e9", "#ff9292", "#94d3ff", "#a7cb6d", "#fa9c69", "#9f93ff", "#71c9c2", "#c9a0a0", "#c7c4ed"];
const periods: [GroupHistoryRange, string][] = [["1m", "1 mj."], ["3m", "3 mj."], ["6m", "6 mj."], ["ytd", "Od početka godine"], ["1y", "1 god."], ["scan", "Sve sjednice"]];
const decimal = new Intl.NumberFormat("hr-HR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const count = new Intl.NumberFormat("hr-HR");
const stageMethods = ["stockscout", "ma1040", "blend"] as const;
const methodNames = ["StockScout", "Deepvue", "50/50"];
type SectorComparison = (SectorBreadth | undefined)[];
function change(value: number | null | undefined, digits = false) {
  if (value == null) return "—";
  return (value > 0 ? "+" : "") + (digits ? decimal.format(value) : count.format(value));
}

function History({ date, level }: { date: string; level: Level }) {
  const [range, setRange] = usePersistentState<GroupHistoryRange>("scout:groups:range", "3m");
  const [selection, setSelection] = useState<string[] | null>(null);
  const sector = level === "sectors";
  const q = useQuery({ queryKey: ["group-history", date, sector ? "sector" : "industry", range],
    queryFn: () => api.groupHistory(sector ? "sector" : "industry", range, sector ? undefined : 12, date), retry: false });
  const series = q.data?.series;
  const selected = useMemo(() => selection ?? (series ?? []).slice(0, 3).map(s => s.group), [series, selection]);
  const lines = useMemo(() => (series ?? []).flatMap((s, i) => selected.includes(s.group) ? [{
    group: s.group, color: palette[i % palette.length], points: s.points.map(p => ({ date: p.date, value: p.median_rs })),
  }] : []), [series, selected]);
  return <div className={styles.history}>
    <div className={styles.controls}><label>Razdoblje grafa <select aria-label="Razdoblje grafa" value={range} onChange={e => setRange(e.target.value as GroupHistoryRange)}>
      {periods.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      <span>{q.data?.dates.length ?? 0} sjednica{!sector && " · do 12 industrija"}</span></div>
    {q.isLoading ? <TableSkeleton rows={3} cols={2} /> : q.isError ? <ErrorState title="Povijest nije učitana" onRetry={() => q.refetch()} />
      : (q.data?.dates.length ?? 0) < 2 ? <p>Za graf su potrebne dvije objavljene sjednice u odabranom razdoblju.</p> : <>
        {lines.length ? <div className={styles.plot}><RotationChart lines={lines} /></div> : <p>Odaberi grupu ispod grafa.</p>}
        <div className={styles.legend}>{series?.map((s, i) =>
          <button key={s.group} type="button" aria-pressed={selected.includes(s.group)}
            onClick={() => setSelection(selected.includes(s.group) ? selected.filter(name => name !== s.group) : [...selected, s.group])}>
            <i style={{ backgroundColor: palette[i % palette.length] }} />{s.group}</button>)}</div>
      </>}
  </div>;
}

function GroupRow({ row, sector, metric, date, returnHref, method, comparison, flow, baseline }: {
  comparison?: SectorComparison; flow?: { entered: number; exited: number; compared: number }; baseline?: string;
  method: StageMethod; row: RankedGroup; sector: boolean; metric: GroupMetric; date: string; returnHref: string;
}) {
  const { name, rank, rs, breadth } = row;
  return <article className={styles.row}><details>
    <summary className={styles.grid}>
      <span className={styles.rank}>{rank}</span>
      <span className={styles.name}>{name}{!sector && <small>{rs?.sector ?? "Nepoznat sektor"}</small>}</span>
      <span className={styles.number} data-active={metric === "rs"}>{rs ? decimal.format(rs.median_rs) : "—"}
        {rs && <small>{count.format(rs.count)} dion.</small>}</span>
      <span className={styles.number} data-active={metric === "s2"}>{sector
        ? breadth ? decimal.format(100 * breadth.counts[2] / breadth.total) + "%" : "—"
        : change(rs?.delta_rank)}
        {sector && breadth && <small>{count.format(breadth.counts[2])} / {count.format(breadth.total)}</small>}</span>
      <ChevronDown className={styles.chevron} size={14} aria-hidden />
    </summary>
    <div className={styles.detail}>
      {sector && baseline && <p>{flow ? `S2 od ${displayRunLabel(baseline)} · ušlo ${count.format(flow.entered)} · izašlo ${count.format(flow.exited)}${method === "blend" ? " bodova" : ""} · ${count.format(flow.compared)} usporedivih dionica` : `Tjedna promjena S2 čeka usporedive podatke za ${displayRunLabel(baseline)}`}</p>}
      {rs && <><p>Promjena od prethodnog skena · RS {change(rs.delta_median, true)} · rang {change(rs.delta_rank)}</p>
        {(rs.stdev_rs != null || rs.zscore != null) && <p>Raspršenost RS (σ) {rs.stdev_rs == null ? "—" : decimal.format(rs.stdev_rs)} · z-vrijednost {rs.zscore == null ? "—" : decimal.format(rs.zscore)}</p>}
        {rs.top.length > 0 && <><h3>Dionice s najvišim RS</h3><div className={styles.members}>{rs.top.map(m =>
          <Link prefetch={false} key={m.ticker} href={buildDetailHref(date, m.ticker, returnHref)}>{m.ticker} <span>{decimal.format(m.rs_rating)}</span></Link>)}</div></>}
      </>}
      {sector && breadth && <Link prefetch={false} className={styles.drill}
        href={runHref(date, "/stages") + "?" + new URLSearchParams({ view: "stocks", method, sector: name, stage: "2", origin: name })}>
        Otvori S2 dionice ({count.format(breadth.counts[2])}{method === "blend" && " bod."}) <ArrowUpRight size={15} /></Link>}
    </div>
  </details>
    {comparison && <div className={styles.compare} aria-label={`Udio S2 · ${name}`}>
      {comparison.map((item, i) => <span key={stageMethods[i]}>{methodNames[i]} <b>{item?.total ? decimal.format(100 * item.counts[2] / item.total) + "%" : "—"}</b></span>)}
      {comparison[1] && <Link prefetch={false} aria-label={`Razlike u S2 · ${name}`}
        href={runHref(date, "/stages") + "?" + new URLSearchParams({ view: "stocks", method: "blend", sector: name, compare: "s2" })}>Razlike u S2 ↗</Link>}
    </div>}
  </article>;
}

export function GroupsView({ date }: { date: string }) {
  const params = useSearchParams();
  const path = usePathname();
  const { method, select } = useStageMethod();
  const returnHref = useCurrentReturnHref();
  const [savedLevel, setLevel] = usePersistentState<Level>(`scout:view:${date}:groups:level`, "sectors");
  const level = params.get("level") ?? savedLevel;
  const sector = level !== "industries";
  const metric: GroupMetric = sector && params.get("sort") === "s2" ? "s2" : "rs";
  const search = params.get("q") ?? "";
  const parent = params.get("sector") ?? "";
  const [limit, setLimit] = useState(12);
  const [showHistory, setShowHistory] = useState(false);
  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value); else next.delete(key);
    }
    window.history.replaceState(null, "", path + (next.size ? "?" + next : ""));
    setLimit(12);
  }

  const groups = useQuery({ queryKey: ["groups", date], queryFn: () => api.groups(date) });
  const summaries = useQueries({ queries: stageMethods.map(id => ({
    queryKey: ["stage-breadth", date, id], queryFn: () => api.stageBreadth(date, id), enabled: sector, retry: false,
  })) });
  const stages = summaries[stageMethods.indexOf(method)];
  const breadth = stages.data?.available ? stages.data : undefined;
  const industries = groups.data?.industries;
  const ranked = useMemo(() => rankGroups((sector ? groups.data?.sectors : industries) ?? [], sector ? breadth?.sectors ?? [] : [], metric),
    [groups.data?.sectors, industries, sector, breadth, metric]);
  const parents = useMemo(() => [...new Set((industries ?? []).map(r => r.sector).filter((s): s is string => Boolean(s)))].sort(), [industries]);
  const rows = sector ? ranked : ranked.filter(row => (!parent || row.rs?.sector === parent)
    && row.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  const primary = metric === "s2" ? stages : groups;
  const missingS2 = sector && stages.isSuccess && !breadth;
  return <div className={styles.scroll}><div className={styles.page}>
    <header className={styles.header}><div><h1>Snaga grupa</h1><p>Zatvaranje · {displayRunLabel(date)}</p></div>
      <div className={styles.switcher} role="group" aria-label="Vrsta grupe">
        {(["sectors", "industries"] as const).map(id => <button key={id} type="button" aria-pressed={sector === (id === "sectors")}
          onClick={() => { setLevel(id); update({ level: id, sort: "", sector: "", q: "" }); }}>
          {id === "sectors" ? "Sektori" : "Industrije"}</button>)}</div></header>
    <section className={styles.board} aria-label="Poredak grupa">
      <header className={styles.boardHead}><h2>{metric === "rs" ? "Poredak po medijanu RS" : "Poredak po udjelu S2"}</h2>
        <p>{metric === "rs" ? "Relativna snaga dionica tijekom 3–12 mjeseci. Viši medijan daje bolji rang grupi." :
          method === "blend" ? "Pola glasa po metodi. Broj bodova za S2 dijeli se brojem dionica koje su klasificirale obje metode." : "Broj dionica u fazi rasta podijeljen sa svim klasificiranim dionicama istog sektora."}</p></header>
      {sector && <div className={styles.filters}><StageMethodControl method={method} select={select} /></div>}
      {!sector && <div className={styles.filters}><label>Industrija<input type="search" placeholder="Pretraži industrije" value={search} onChange={e => update({q: e.target.value})} /></label>
        <label>Sektor<select aria-label="Sektor" value={parent} onChange={e => update({sector: e.target.value})}><option value="">Svi sektori</option>
          {parents.map(name => <option key={name}>{name}</option>)}</select></label></div>}
      <div className={styles.list} role="group" aria-label="Rangirane grupe">
        <div className={`${styles.grid} ${styles.columns}`}>
          <span>#</span><span>{sector ? "Sektor" : "Industrija"}</span>
          {sector ? <button type="button" aria-pressed={metric === "rs"} onClick={() => update({ sort: "" })}>
            Medijan RS{metric === "rs" && <ArrowDown size={12} />}</button> : <span>Medijan RS</span>}
          {sector ? <button type="button" aria-pressed={metric === "s2"} onClick={() => update({sort: "s2"})}>
            Udio S2{metric === "s2" && <ArrowDown size={12} />}</button> : <span>Δ rang</span>}
        </div>
        {primary.isPending ? <TableSkeleton rows={5} cols={3}/> : primary.isError ? <ErrorState title="Poredak nije učitan" onRetry={() => primary.refetch()} /> :
          rows.length ? (sector ? rows : rows.slice(0, limit)).map(row => <GroupRow key={row.name} row={row} sector={sector} metric={metric} method={method} date={date} returnHref={returnHref} baseline={breadth?.weekly?.previous} flow={breadth?.weekly?.changes?.sectors[row.name]} comparison={sector ? summaries.map(q => q.data?.available ? q.data.sectors.find(s => s.sector === row.name) : undefined) : undefined}/>) :
          <p className={styles.notice}>{missingS2 && metric === "s2" ? "Ova snimka nema sektorske podatke o fazama." :
            !sector && (search || parent) ? "Nema industrija koje odgovaraju odabiru." : "Za ovu sjednicu nema podataka za odabrani poredak."}</p>}
      </div>
      {!sector && rows.length > limit && <button type="button" className={styles.more} onClick={() => setLimit(rows.length)}>Prikaži sve industrije ({count.format(rows.length)})</button>}
      {sector && metric === "rs" && (missingS2 || stages.isError) && <p className={styles.notice}>Podaci o udjelu S2 nisu dostupni. {stages.isError && <button onClick={() => stages.refetch()}>Pokušaj ponovno</button>}</p>}
      {metric === "s2" && groups.isError && <p className={styles.notice}>RS podaci nisu učitani. <button onClick={() => groups.refetch()}>Pokušaj ponovno</button></p>}
    </section>
    <details className={styles.method}><summary>Kako se računa poredak?</summary>
      <p>RS je percentil relativne snage unutar skeniranog skupa dionica (0–100). Najveću težinu ima posljednje tromjesečje. U medijan ulaze dionice s dostupnim RS, uz najmanje tri po grupi. Kod jednakog medijana prednost ima viši prosjek.</p>
      {sector && <p>Udio S2 koristi sve klasificirane dionice sektora, uključujući one bez RS ocjene. Ispod postotka prikazani su doprinosi fazi S2 i broj klasificiranih dionica.
      {breadth?.sectors.some(s => s.sector === null) && " Dionice bez poznatog sektora uključene su u tržišni zbroj na ekranu Stages."}</p>}</details>
    <section className={styles.board}><button className={styles.chartButton} type="button" aria-expanded={showHistory}
      onClick={() => setShowHistory(!showHistory)}><ChartNoAxesCombined size={20} />Povijest medijana RS <ChevronDown size={17}/></button>
      {showHistory && <History key={sector ? "sector" : "industry"} date={date} level={sector ? "sectors" : "industries"} />}</section>
  </div></div>;
}
