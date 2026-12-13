"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Rocket } from "lucide-react";
import { api } from "@/lib/api";
import type { IpoRow } from "@/lib/types";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { fmtPrice, setupLabel, setupTooltip } from "@/lib/format";
import { cn } from "@/lib/ui";
import { Badge, actionabilityVariant } from "./Badge";
import { Card } from "./ui/Card";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { WatchStar, rsRatingColor } from "./table/cells";
import { SearchInput } from "./ui/SearchInput";
import { MobileListControls } from "./MobileListControls";
import { DataTable } from "./table/DataTable";
import { saveReviewQueue } from "@/lib/personalReview";
import { usePrivateFundamentals } from "@/lib/usePrivateFundamentals";
import { usePersistentState } from "@/lib/usePersistentState";
import { PRIVATE_FMP_KEY, eligibleDataset, validPrivateFmp, type PrivateFmp } from "@/lib/privateFundamentals";

function IpoRowItem({ r, date, returnHref, privateIpoDate }: { r: IpoRow; date: string; returnHref: string; privateIpoDate?: string | null }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <Card className="p-2 md:p-3">
      <div className="flex items-center gap-2 md:flex-wrap md:gap-3">
        <WatchStar ticker={r.ticker} />
        <div className="min-w-0 flex-1 md:flex-none">
          <Link prefetch={false} href={buildDetailHref(date, r.ticker, returnHref)} className="inline-flex min-h-11 items-center font-mono text-sm font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)] md:w-16">{r.ticker}</Link>
          <p className="-mt-2 truncate text-[10px] text-[var(--fg-muted)] md:hidden" title={[r.sector, r.primary_setup ? setupLabel(r.primary_setup) : null].filter(Boolean).join(" · ")}>{r.sector ?? (r.primary_setup ? setupLabel(r.primary_setup) : "Listing")}</p>
        </div>
        <div className="hidden min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--fg-muted)] md:flex">
          {r.sector && <span className="truncate max-w-[180px]">{r.sector}</span>}
          {privateIpoDate && <span title="Current FMP reference, imported privately in this browser">IPO {privateIpoDate} · private FMP</span>}
          {r.primary_setup && <span title={setupTooltip(r.primary_setup) ?? undefined}>{setupLabel(r.primary_setup)}</span>}
          {r.stage != null && <span className="font-mono">Stage {r.stage}</span>}
          {r.actionability && <Badge variant={actionabilityVariant(r.actionability)} size="sm">{r.actionability.replace(/_/g, " ")}</Badge>}
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-3 text-right text-[11px]">
          <div>
            <div className="text-[var(--fg-faint)]">RS</div>
            <div className="font-semibold tnum" style={{ color: rsRatingColor(r.rs_rating) }}>
              {r.rs_rating != null ? Math.round(r.rs_rating) : "—"}
            </div>
          </div>
          <div>
            <div className="text-[var(--fg-faint)]">Price</div>
            <div className="tnum text-[var(--fg-muted)]">{fmtPrice(r.price)}</div>
          </div>
        </div>
        <button type="button" aria-label={`Listing details for ${r.ticker}`} aria-expanded={expanded} onClick={() => setExpanded((value) => !value)} className="grid min-h-11 min-w-11 shrink-0 place-items-center rounded text-[var(--fg-faint)] md:hidden"><ChevronDown className={cn("h-4 w-4", expanded && "rotate-180")} /></button>
      </div>
      {expanded && <p className="border-t border-[var(--border-subtle)] pt-2 text-xs text-[var(--fg-muted)] md:hidden">Sector: {r.sector ?? "unknown"} · Setup: {r.primary_setup ? setupLabel(r.primary_setup) : "none"} · Stage: {r.stage ?? "unknown"} · State: {r.actionability?.replace(/_/g, " ") ?? "unknown"}{privateIpoDate ? ` · IPO reference ${privateIpoDate} (private FMP)` : ""}</p>}
    </Card>
  );
}

export function IPOsView({ date }: { date: string }) {
  const returnHref = useCurrentReturnHref();
  const summaryQ = useQuery({ queryKey: ["ipos", date], queryFn: () => api.ipos(date) });
  const [picked, setPicked] = usePersistentState<string | null>(`scout:view:${date}:ipos:year`, null);
  const autoFunds = usePrivateFundamentals();
  const profileReferenceTime = Math.max(autoFunds.dataUpdatedAt, autoFunds.errorUpdatedAt);
  const [search, setSearch] = useState("");
  const [privateFmp] = usePersistentState<PrivateFmp | null>(PRIVATE_FMP_KEY, null);
  const privateIpoDates = useMemo(() => {
    const result = new Map<string, string>();
    if (autoFunds.source === "automatic" && autoFunds.key) for (const row of autoFunds.data?.rows ?? []) { const age = row.profile.observedAt ? (profileReferenceTime - Date.parse(row.profile.observedAt)) / 86400000 : Infinity; if (age >= 0 && age <= 7 && row.profile.ipoDate && row.profile.ipoDate <= date.slice(0,10)) result.set(row.ticker, row.profile.ipoDate); }
    if (autoFunds.source === "manual" && validPrivateFmp(privateFmp)) for (const row of privateFmp.rows) {
      const profile = eligibleDataset(row.profile, date.slice(0, 10), 7);
      if (profile?.ipoDate && profile.ipoDate <= date.slice(0, 10)) result.set(row.ticker, profile.ipoDate);
    }
    return result;
  }, [privateFmp, date, autoFunds.source, autoFunds.key, autoFunds.data, profileReferenceTime]);

  const years = useMemo(() => summaryQ.data?.years ?? [], [summaryQ.data]);
  // Derived (no effect): explicit pick, else the most recent year with names.
  const year = years.some((entry) => entry.year === picked) ? picked : years[0]?.year ?? null;

  const rowsQ = useQuery({
    queryKey: ["ipos-year", date, year],
    queryFn: () => api.iposForYear(date, year as string),
    enabled: !!year,
    retry: false,
  });
  const rows = useMemo(() => {
    const needle = search.trim().toUpperCase();
    return (rowsQ.data ?? []).filter((row) => !needle || row.ticker.toUpperCase().includes(needle) || row.sector?.toUpperCase().includes(needle));
  }, [rowsQ.data, search]);

  return (
    <div className="flex flex-col overflow-hidden h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="IPOs" count={rows.length} summary={year ? `Listed ${year}` : "Listing years"} activeCount={Number(!!search)} controls={<>
      <div className="px-4 sm:px-6 pt-4 pb-3 flex items-center gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <Rocket className="h-5 w-5 text-[var(--accent-strong)]" />
          <h1 className="text-[15px] font-semibold">IPOs by year</h1>
          <span className="text-[11px] text-[var(--fg-faint)]">
            Recent listings in this run&apos;s universe{summaryQ.data ? ` · ${summaryQ.data.total} total` : ""}
          </span>
        </div>
      </div>

      <p className="px-4 pb-3 text-xs leading-relaxed text-[var(--fg-muted)] sm:px-6">Listing-year metadata covers the stocks in this session&apos;s universe. It is enriched gradually by the nightly scan and is not a complete IPO calendar.</p>
      </>}>
      <div className="shrink-0 px-3 py-2 md:px-6 md:pb-3">
      {/* Compact on every viewport so decades of listing years cannot consume chart space. */}
      <div className="flex min-w-0 items-center gap-2">
        <select aria-label="IPO listing year" value={year ?? ""} disabled={!years.length} onChange={(event) => setPicked(event.target.value)} className="min-h-11 max-w-[125px] shrink-0 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 text-xs">{!years.length && <option value="">No years</option>}{years.map((entry) => <option key={entry.year} value={entry.year}>{entry.year} · {entry.count}</option>)}</select>
        <SearchInput value={search} onChange={setSearch} placeholder="Search ticker or sector…" className="min-h-11 min-w-0 flex-1 md:max-w-xs" />
        <span className="hidden text-xs text-[var(--fg-faint)] md:inline">{rows.length} shown</span>
      </div>
      </div>

      <div className="flex min-h-0 flex-1 flex-col">
        {summaryQ.isLoading ? (
          <TableSkeleton rows={10} cols={3} />
        ) : summaryQ.error ? (
          <ErrorState message={String(summaryQ.error)} onRetry={() => summaryQ.refetch()} />
        ) : years.length === 0 ? (
          <EmptyState
            title="No IPO data yet"
            hint="This session contains no verified listing-year metadata. The nightly scan gradually enriches listings; it is not a complete IPO calendar."
            icon={Rocket}
          />
        ) : rowsQ.isLoading ? (
          <TableSkeleton rows={8} cols={3} />
        ) : rowsQ.error ? (
          <ErrorState message={String(rowsQ.error)} onRetry={() => rowsQ.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No listings in this view" hint={search ? "Clear the search or choose another year." : "Choose another listing year."} icon={Rocket} />
        ) : (
          <DataTable<IpoRow> chartGrid={{ date, scope: "ipos" }} data={rows} columns={[{ accessorKey: "ticker", header: "Ticker" }, { accessorKey: "rs_rating", header: "RS" }, { accessorKey: "price", header: "Price" }]} storageKey={`ipos:${date}`} getRowId={r => r.ticker} rowCards={ordered => <div className="space-y-2 px-3 pb-6 md:px-6" onClickCapture={event => { if (event.target instanceof Element && event.target.closest("a")) saveReviewQueue(date, returnHref, ordered.map(r => r.ticker)); }}>{ordered.map(r => <IpoRowItem key={r.ticker} r={r} date={date} returnHref={returnHref} privateIpoDate={privateIpoDates.get(r.ticker)} />)}</div>} />
        )}
      </div>
      </MobileListControls>
    </div>
  );
}
