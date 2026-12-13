"use client";

import { Star } from "lucide-react";
import { useWatchlist } from "@/lib/watchlist";
import { cn } from "@/lib/ui";

/** Star toggle for tables/detail. Stops row-click propagation. */
export function WatchStar({ ticker, className }: { ticker: string; className?: string }) {
  const { has, toggle } = useWatchlist();
  const active = has(ticker);
  return (
    <button
      onClick={(e) => {
        e.stopPropagation();
        toggle(ticker);
      }}
      aria-label={active ? `Remove ${ticker} from watchlist` : `Add ${ticker} to watchlist`}
      title={active ? "In watchlist" : "Add to watchlist"}
      className={cn(
        "grid place-items-center rounded transition-colors",
        active ? "text-[var(--yellow)]" : "text-[var(--fg-faint)] hover:text-[var(--fg-muted)]",
        className
      )}
    >
      <Star className="h-4 w-4" fill={active ? "currentColor" : "none"} strokeWidth={2} />
    </button>
  );
}

export function rsRatingColor(v: number | null | undefined): string | undefined {
  if (v == null) return undefined;
  if (v >= 80) return "var(--green)";
  if (v >= 50) return "var(--fg)";
  return "var(--fg-faint)";
}

/** Subtle background ramp for a 0–100 score — stronger = greener tint. */
export function scoreHeatStyle(score: number | null | undefined): React.CSSProperties {
  if (score == null) return {};
  const s = Math.max(0, Math.min(100, score));
  const alpha = (s / 100) * 0.16;
  return { background: `color-mix(in oklab, var(--green) ${(alpha * 100).toFixed(1)}%, transparent)` };
}
