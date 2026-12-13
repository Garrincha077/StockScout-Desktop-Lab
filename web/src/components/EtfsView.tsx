"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Layers } from "lucide-react";
import { api } from "@/lib/api";
import type { EtfRow } from "@/lib/types";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { fmtPrice } from "@/lib/format";
import { cn } from "@/lib/ui";
import { Card } from "./ui/Card";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { WatchStar, rsRatingColor } from "./table/cells";
import { SourceDateNotice } from "./SourceDateNotice";
import { Dropdown } from "./ui/Dropdown";
import { usePersistentState } from "@/lib/usePersistentState";
import { filterEtfQuality, type EtfQualityFilter } from "@/lib/etfQuality";
import { DataTable } from "./table/DataTable";
import { saveReviewQueue } from "@/lib/personalReview";
import { MobileListControls } from "./MobileListControls";

type StageFilter = "all" | "1" | "2" | "3" | "4";

const STAGE_SEGMENTS: Segment<StageFilter>[] = [
  { id: "all", label: "All" },
  { id: "1", label: "Stage 1" },
  { id: "2", label: "Stage 2" },
  { id: "3", label: "Stage 3" },
  { id: "4", label: "Stage 4" },
];

const STAGE_TONE: Record<number, string> = {
  1: "var(--fg-muted)",
  2: "var(--green)",
  3: "var(--yellow)",
  4: "var(--red)",
};

function fmtDollarVolume(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  if (value >= 1e9) return `$${(value / 1e9).toFixed(1)}B`;
  if (value >= 1e6) return `$${(value / 1e6).toFixed(0)}M`;
  return `$${(value / 1e3).toFixed(0)}K`;
}

function EtfRowItem({ r, date, returnHref }: { r: EtfRow; date: string; returnHref: string }) {
  const years = r.stage_context_years;
  const [expanded, setExpanded] = useState(false);
  return (
    <Card className="p-2 md:p-3">
      <div className="flex items-center gap-2 md:flex-wrap md:gap-3">
        <WatchStar ticker={r.ticker} />
        <div className="min-w-0 flex-1 md:flex-none">
        <Link prefetch={false}
          href={buildDetailHref(date, r.ticker, returnHref)}
          className="inline-flex min-h-11 items-center font-mono text-sm font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)] md:w-16"
        >
          {r.ticker}
        </Link>
        <p className={cn("-mt-2 truncate text-[10px] md:hidden", r.data_status !== "OK" ? "text-[var(--yellow)]" : "text-[var(--fg-muted)]")} title={r.name ?? undefined}>{r.data_status !== "OK" ? `${r.data_status ?? "Unknown date"} · ${r.last_bar ?? "unknown"}` : `Stage ${r.stage} · ${r.name ?? "ETF"}`}</p>
        </div>
        <div className="hidden min-w-0 flex-1 md:block">
          <div className="truncate text-[11px] text-[var(--fg-muted)]">{r.name ?? "—"}</div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--fg-faint)]">
            <span className="font-mono font-semibold" style={{ color: STAGE_TONE[r.stage] }}>
              Stage {r.stage}
            </span>
            {r.substage && <span>{r.substage.replace(/_/g, " ")}</span>}
            {r.last_bar && <span>Price as of {r.last_bar}</span>}
            {r.data_status && r.data_status !== "OK" && <span className="text-[var(--yellow)]">{r.data_status.replace(/_/g, " ")}</span>}
            {r.mansfield_rs != null && (
              <span title="Mansfield relative strength vs SPY">
                Mansfield {r.mansfield_rs > 0 ? "+" : ""}
                {r.mansfield_rs.toFixed(1)}
              </span>
            )}
            {/* History depth is worth showing: a 2-year ETF and a 20-year one
                support very different long-horizon claims. */}
            <span title={`${r.bars} bars from ${r.first_bar}`}>
              {years != null ? `${years.toFixed(0)}y history` : `${r.bars} bars`}
            </span>
            {r.long_term_context === "insufficient_history" && (
              <span
                className="text-[var(--yellow)]"
                title="Too little history for a multi-year read; long-horizon fields are unavailable rather than estimated."
              >
                short history
              </span>
            )}
          </div>
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-3 text-right text-[11px] md:grid-cols-3">
          <div>
            <div className="text-[var(--fg-faint)]">RS</div>
            <div className="font-semibold tnum" style={{ color: rsRatingColor(r.rs_rating) }}>
              {r.rs_rating != null ? Math.round(r.rs_rating) : "—"}
            </div>
          </div>
          <div className="hidden md:block">
            <div className="text-[var(--fg-faint)]">$ Vol</div>
            <div className="tnum text-[var(--fg-muted)]">
              {fmtDollarVolume(r.avg_dollar_volume_50d)}
            </div>
          </div>
          <div>
            <div className="text-[var(--fg-faint)]">Price</div>
            <div className="tnum text-[var(--fg)]">{fmtPrice(r.last_close)}</div>
          </div>
        </div>
        <button type="button" aria-label={`Fund details for ${r.ticker}`} aria-expanded={expanded} onClick={() => setExpanded((value) => !value)} className="grid min-h-11 min-w-11 shrink-0 place-items-center rounded text-[var(--fg-faint)] md:hidden"><ChevronDown className={cn("h-4 w-4", expanded && "rotate-180")} /></button>
      </div>
      {expanded && <div className="mt-2 space-y-1 border-t border-[var(--border-subtle)] pt-2 text-xs text-[var(--fg-muted)] md:hidden"><p>{r.name ?? "ETF"} · Stage {r.stage}{r.substage ? ` · ${r.substage.replace(/_/g, " ")}` : ""}</p><p>Price observation {r.last_bar ?? "unknown"} · {r.data_status ?? "unverified"} · $ volume {fmtDollarVolume(r.avg_dollar_volume_50d)}</p><p>Mansfield RS {r.mansfield_rs?.toFixed(1) ?? "—"} · {years != null ? `${years.toFixed(0)}y history` : `${r.bars} bars`} from {r.first_bar ?? "unknown"}{r.long_term_context === "insufficient_history" ? " · insufficient history" : ""}</p></div>}
    </Card>
  );
}

export function EtfsView({ date }: { date: string }) {
  const returnHref = useCurrentReturnHref();
  const [stage, setStage] = usePersistentState<StageFilter>("scout:view:etfs:stage", "all");
  const [search, setSearch] = useState("");
  const [sort, setSort] = usePersistentState<"rs" | "liquidity" | "ticker">("scout:view:etfs:sort", "rs");
  const [quality, setQuality] = usePersistentState<EtfQualityFilter>("scout:view:etfs:freshness", "fresh");
  const [displayLimit, setDisplayLimit] = useState(100);
  const etfsQ = useQuery({ queryKey: ["etfs", date, "plain"], queryFn: () => api.etfs("plain") });

  const rows = useMemo(() => {
    const all = filterEtfQuality(etfsQ.data?.rows ?? [], date, etfsQ.data?.target_session, quality);
    const needle = search.trim().toUpperCase();
    return all.filter((r) => {
      if (stage !== "all" && String(r.stage) !== stage) return false;
      if (!needle) return true;
      return r.ticker.toUpperCase().includes(needle) || (r.name ?? "").toUpperCase().includes(needle);
    }).sort((a, b) => (sort === "rs" ? (b.rs_rating ?? -1) - (a.rs_rating ?? -1) : sort === "liquidity" ? (b.avg_dollar_volume_50d ?? -1) - (a.avg_dollar_volume_50d ?? -1) : 0) || a.ticker.localeCompare(b.ticker));
  }, [etfsQ.data, date, quality, stage, search, sort]);

  if (etfsQ.isLoading) return <TableSkeleton />;
  if (etfsQ.error) {
    return (
      <ErrorState
        title="ETF cohort unavailable"
        message={etfsQ.error instanceof Error ? etfsQ.error.message : "Could not load the ETF cohort."}
        onRetry={() => etfsQ.refetch()}
      />
    );
  }

  const counts = etfsQ.data;

  return (
    <div className="flex flex-col overflow-hidden h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="ETFs" count={rows.length} summary={`${quality === "fresh" ? "Fresh inputs" : quality === "stale" ? "Older inputs" : "All dates"}${stage !== "all" ? ` · Stage ${stage}` : ""}`} activeCount={Number(stage !== "all") + Number(!!search) + Number(quality !== "fresh")} controls={<div className="space-y-4 px-4 py-4 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-[var(--fg)]">
            <Layers className="size-4" /> ETFs
          </h1>
          <p className="mt-0.5 text-[11px] text-[var(--fg-muted)]">
            {counts?.total ?? 0} stored funds · cohort session {counts?.target_session ?? counts?.as_of ?? "—"}. Leveraged and
            inverse products are excluded. RS is ranked among ETFs, so it is not comparable to the
            screener&apos;s.
          </p>
        </div>
        <input
          value={search}
          onChange={(e) => { setSearch(e.target.value); setDisplayLimit(100); }}
          aria-label="Search ETF ticker or name"
          placeholder="Search ticker or name…"
          className={cn(
            "h-11 w-full rounded-md border border-[var(--border)] bg-[var(--bg-elev)] px-2 sm:w-56",
            "text-xs text-[var(--fg)] placeholder:text-[var(--fg-faint)]"
          )}
        />
      </div>

      {counts?.fresh_count != null && <p role="status" className="text-xs leading-relaxed text-[var(--fg-muted)]">{counts.fresh_count} fresh · {counts.stale_count ?? 0} stale · {counts.freshness_pct?.toFixed(1) ?? "—"}% fresh for {counts.target_session ?? date.slice(0, 10)}{counts.oldest_as_of && counts.latest_as_of && counts.oldest_as_of !== counts.latest_as_of ? ` · observations ${counts.oldest_as_of} to ${counts.latest_as_of}` : ""}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Dropdown value={quality} options={[{ value: "fresh", label: "Fresh for this session" }, { value: "stale", label: "Stale or unknown inputs" }, { value: "all", label: "All source dates" }]} onChange={(value) => { setQuality(value); setDisplayLimit(100); }} />
        <SegmentedControl segments={STAGE_SEGMENTS} value={stage} onChange={(value) => { setStage(value); setDisplayLimit(100); }} />
        <Dropdown value={sort} options={[{ value: "rs", label: "Highest RS" }, { value: "liquidity", label: "Most liquid" }, { value: "ticker", label: "Ticker A–Z" }]} onChange={(value) => { setSort(value); setDisplayLimit(100); }} />
        {(stage !== "all" || search || quality !== "fresh") && <button type="button" onClick={() => { setStage("all"); setSearch(""); setQuality("fresh"); setDisplayLimit(100); }} className="min-h-11 px-2 text-xs text-[var(--fg-muted)] underline">Clear filters</button>}
      </div>
      <p className="text-[11px] leading-relaxed text-[var(--fg-muted)]">{quality === "fresh" ? "Only refreshed observations for the selected session are shown. Use the source-date filter to inspect older inputs." : "Older inputs retain their original price dates and cohort RS ratings; review their dates before comparing funds."}</p>

      </div>}>
      <div className="shrink-0 px-3 md:px-6">
      {(counts?.stale_count ?? 0) > 0 ? <p role="status" className="py-1 text-[11px] text-[var(--yellow)] md:hidden">{counts?.fresh_count ?? 0}/{counts?.total ?? etfsQ.data?.rows.length ?? 0} fresh · {counts?.stale_count} stale or unknown{quality === "fresh" ? " excluded" : " in source"}</p> : null}
      <SourceDateNotice source={counts?.target_session ?? counts?.latest_as_of ?? counts?.as_of} selectedRun={date} label="ETF cohort session" />
      {quality !== "fresh" && <p role="status" className="py-2 text-xs text-[var(--yellow)]">Older or unverified source dates are included. Review each fund&apos;s observation date before comparing prices.</p>}
      </div>
      <DataTable<EtfRow> chartGrid={{ date, scope: "etfs", etf: true }} data={rows} columns={[{ accessorKey: "ticker", header: "Ticker" }, { accessorKey: "rs_rating", header: "RS" }, { accessorKey: "last_close", header: "Price" }, { accessorKey: "stage", header: "Stage" }]} storageKey={`etfs:${date}`} getRowId={r => r.ticker} rowCards={ordered => <div className="space-y-2 px-3 py-2 md:px-6" onClickCapture={event => { if (event.target instanceof Element && event.target.closest("a")) saveReviewQueue(date, returnHref, ordered.map(r => r.ticker)); }}>
        {!ordered.length ? <EmptyState icon={Layers} title="No ETFs match" hint="Change the stage, search, or source-date filter." /> : <><p className="text-[11px] text-[var(--fg-faint)]">{Math.min(displayLimit, ordered.length)} displayed · {ordered.length} matching funds</p>{ordered.slice(0, displayLimit).map(r => <EtfRowItem key={r.ticker} r={r} date={date} returnHref={returnHref} />)}{ordered.length > displayLimit && <button type="button" className="min-h-11 w-full rounded border border-[var(--border)] text-xs" onClick={() => setDisplayLimit(v => v + 100)}>Show next {Math.min(100, ordered.length - displayLimit)} funds</button>}</>}
      </div>} />
      </MobileListControls>
    </div>
  );
}
