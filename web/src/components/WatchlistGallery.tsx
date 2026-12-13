"use client";

import Link from "next/link";
import { MiniChart } from "./MiniChart";
import { Badge, actionabilityVariant } from "./Badge";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { WatchStar, rsRatingColor } from "./table/cells";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { fmtPct, fmtPrice } from "@/lib/format";
import type { CandidateRow } from "@/lib/types";
import { usePersonalReviews } from "@/lib/usePersonalReviews";
import { REVIEW_LABELS, saveReviewQueue } from "@/lib/personalReview";

type Range = "1y" | "2y";
const RANGE_DAYS: Record<Range, number> = { "1y": 252, "2y": 504 };
const RANGE_SEGMENTS: Segment<Range>[] = [
  { id: "1y", label: "1Y" },
  { id: "2y", label: "2Y" },
];
const FREQ_SEGMENTS: Segment<"w" | "d">[] = [
  { id: "w", label: "W" },
  { id: "d", label: "D" },
];

/**
 * Deepvue-style chart gallery: a grid of compact candlestick mini charts for the
 * given rows, so many names can be scanned visually at once. Each card lazy-loads
 * its own OHLCV (see MiniChart) and links through to the full detail view.
 */
export function WatchlistGallery({ date, rows }: { date: string; rows: CandidateRow[] }) {
  const returnHref = useCurrentReturnHref();
  const [range, setRange] = usePersistentState<Range>("scout:gallery:range", "1y");
  const [freq, setFreq] = usePersistentState<"w" | "d">("scout:gallery:freq", "w");
  const days = RANGE_DAYS[range];
  const weekly = freq === "w";
  const { reviews } = usePersonalReviews();
  const reviewByTicker = new Map(reviews.map((r) => [r.ticker, r]));
  const rememberQueue = () => saveReviewQueue(date, returnHref, rows.map((r) => r.ticker));

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-end gap-2 px-4 pb-2 sm:px-6">
        <SegmentedControl segments={FREQ_SEGMENTS} value={freq} onChange={setFreq} />
        <SegmentedControl segments={RANGE_SEGMENTS} value={range} onChange={setRange} />
      </div>
      <div className="flex-1 overflow-auto scrollbar-thin px-4 pb-6 sm:px-6">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {rows.map((r) => (
            <div
              key={r.ticker}
              className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] p-2.5 transition-colors hover:border-[var(--border-strong)]"
            >
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <WatchStar ticker={r.ticker} />
                <Link prefetch={false}
                  href={buildDetailHref(date, r.ticker, returnHref)}
                  onClick={rememberQueue}
                  className="font-mono text-sm font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)]"
                >
                  {r.ticker}
                </Link>
                <Badge variant={actionabilityVariant(r.actionability)} size="sm">
                  {r.actionability.replace(/_/g, " ")}
                </Badge>
                <TradeStatusBadge tradePlan={r.trade_plan} compact />
                <span className="ml-auto font-mono text-[11px] tnum text-[var(--fg-muted)]">{fmtPrice(r.price)}</span>
              </div>

              <Link prefetch={false} href={buildDetailHref(date, r.ticker, returnHref)} onClick={rememberQueue} aria-label={`Open ${r.ticker} chart`}>
                <MiniChart date={date} ticker={r.ticker} days={days} weekly={weekly} />
              </Link>

              <div className="mt-2 flex items-center justify-between text-[11px] tnum">
                <span style={{ color: r.distance_to_52w_high_pct != null && r.distance_to_52w_high_pct > -2 ? "var(--green)" : "var(--fg-muted)" }}>
                  {fmtPct(r.distance_to_52w_high_pct)} 52w
                </span>
                <span className="text-[var(--fg-faint)]">
                  RS <span className="font-semibold" style={{ color: rsRatingColor(r.rs_rating) }}>{r.rs_rating != null ? Math.round(r.rs_rating) : "—"}</span>
                </span>
              </div>

              <div className="mt-1 flex items-center justify-between text-[11px] tnum text-[var(--fg-faint)]">
                <span title="20-day average daily range %">ADR {fmtPct(r.adr_pct)}</span>
                <span title="Latest volume vs 50-day average">RVOL {r.rvol_today != null ? r.rvol_today.toFixed(2) : "—"}</span>
              </div>
              <p className="mt-2 border-t border-[var(--border)] pt-2 text-xs text-[var(--fg-muted)]">{reviewByTicker.get(r.ticker)?.status ? REVIEW_LABELS[reviewByTicker.get(r.ticker)!.status!] : "Not reviewed"}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
