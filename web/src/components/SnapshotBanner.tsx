"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { changeRunHref, displayRunLabel } from "@/lib/runs";

export function SnapshotBanner({ date }: { date: string }) {
  const pathname = usePathname();
  const params = useSearchParams();
  const qc = useQueryClient();
  const previousSnapshot = useRef<string | undefined>(undefined);
  const { data, dataUpdatedAt } = useQuery({ queryKey: ["api-health"], queryFn: api.health, retry: false, refetchInterval: 300000 });
  useEffect(() => {
    const version = data?.snapshotId;
    if (version && previousSnapshot.current && previousSnapshot.current !== version) {
      void qc.invalidateQueries({ predicate: q => q.queryKey[0] !== "api-health" });
    }
    previousSnapshot.current = version;
  }, [data?.snapshotId, qc]);
  const stats = useQuery({ queryKey: ["run-stats", date], queryFn: () => api.runStats(date) });
  const partial = stats.data?.partial;
  const eligible = stats.data?.release_eligible;
  const overdue = data?.nextPublicationDueAt && dataUpdatedAt > Date.parse(data.nextPublicationDueAt);
  const status = partial === true
    ? "Partial scan"
    : partial === false ? "Completed session" : "Archived · source unverified";
  return (
    <div role="status" className="flex h-[var(--preview-banner-h)] shrink-0 items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--accent-bg)] px-3 text-xs md:px-4">
      <div className="min-w-0" title={status}>
        <p className="truncate"><strong className="text-[var(--accent-strong)]">{data?.latest === date ? "Zadnji sken" : "Sken"} · {displayRunLabel(date)}</strong></p>
        {overdue ? <p className="truncate text-[11px] text-[var(--yellow)]">Noviji sken još nije objavljen</p>
          : <p className="truncate text-[11px] text-[var(--fg-muted)]">{stats.isPending ? "Učitavanje statusa…" : partial ? "Djelomičan sken" : eligible ? "Zaključena sjednica" : "Izvor nepotvrđen"}</p>}
      </div>
      {data?.latest && data.latest !== date && <Link prefetch={false} href={changeRunHref(data.latest, pathname, params.toString())} className="shrink-0 rounded px-2 py-2 text-[var(--accent-strong)]">Zadnji sken</Link>}
      <Link href="/settings" className="inline-flex h-full min-w-11 shrink-0 items-center justify-center rounded px-2 text-[var(--accent-strong)]" aria-label="Read snapshot details">Info</Link>
    </div>
  );
}
