"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { ReplicaReason } from "@/lib/types";

const reason: Record<ReplicaReason, string> = {
  advance: "Cijena je iznad sva tri prosjeka, a brzi ili spori prosjek raste.",
  after_advance: "Uvjeti za rast ili pad trenutačno nisu ispunjeni. Posljednji potvrđeni trend bio je rast.",
  below_fast: "Cijena je ispod sva tri tjedna prosjeka.",
  failed_rally: "Cijena je dosegnula ili prešla brzi prosjek, ali je ispod oba dugoročna prosjeka i 40-tjedni još pada.",
  after_decline: "Uvjeti za rast ili pad trenutačno nisu ispunjeni. Posljednji potvrđeni trend bio je pad.",
  initial_range: "U dostupnoj povijesti nema potvrđenog trenda. Faza ovisi o redoslijedu brzog i sporog prosjeka.",
};

export function TickerStageDetails({ date, ticker }: { date: string; ticker: string }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["ticker-stage", date, ticker], queryFn: () => api.stageComparison(date, ticker), enabled: open, retry: false });
  const row = q.data?.rows[0];
  return <details onToggle={e => setOpen(e.currentTarget.open)} className="mt-1 text-xs text-[var(--fg-muted)]">
    <summary className="inline-flex min-h-11 cursor-pointer items-center text-[var(--accent-strong)]">Usporedi faze dionice ▾</summary>
    {open && (q.isPending ? <p role="status">Učitavanje faza…</p> : q.isError ? <button onClick={() => q.refetch()}>Ponovi učitavanje faza</button> : row ? <>
      <p><b>StockScout S{row.stockScoutStage} · Deepvue replika S{row.stage}</b></p>
      {row.reason && <p className="mt-1">{reason[row.reason]}</p>}
    </> : <p>Za ovu dionicu i sjednicu nema usporednog izračuna.</p>)}
  </details>;
}
