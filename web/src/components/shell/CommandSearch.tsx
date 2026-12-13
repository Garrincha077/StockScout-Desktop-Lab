"use client";

import { useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { CornerDownLeft } from "lucide-react";
import { api } from "@/lib/api";
import { SearchInput } from "@/components/ui/SearchInput";
import { Badge, actionabilityVariant } from "@/components/Badge";
import { TradeStatusBadge } from "@/components/TradeStatusBadge";
import type { TradePlan } from "@/lib/types";
import { cn } from "@/lib/ui";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";

/** Global ticker search: filters the run's tickers and jumps to detail. */
export function CommandSearch({ date, className }: { date: string; className?: string }) {
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const searching = open && q.trim().length > 0;
  const candQ = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date), retry: false, enabled: searching });
  const stagesQ = useQuery({ queryKey: ["stages", date], queryFn: () => api.stages(date), retry: false, enabled: searching });
  const swingQ = useQuery({ queryKey: ["swing", date], queryFn: () => api.swing(date), retry: false, enabled: searching });

  const universe = useMemo(() => {
    const m = new Map<string, { ticker: string; actionability?: string; setup?: string | null; tradePlan?: TradePlan | null }>();
    for (const c of candQ.data ?? []) m.set(c.ticker.toUpperCase(), { ticker: c.ticker, actionability: c.actionability, setup: c.primary_setup, tradePlan: c.trade_plan });
    for (const s of stagesQ.data ?? []) if (!m.has(s.ticker.toUpperCase())) m.set(s.ticker.toUpperCase(), { ticker: s.ticker });
    for (const s of swingQ.data?.rows ?? []) if (s.quality.status === "fresh" && s.asOf === date.slice(0, 10) && !m.has(s.ticker)) m.set(s.ticker, { ticker: s.ticker, actionability: "swing_only", tradePlan: null });
    return [...m.values()];
  }, [candQ.data, stagesQ.data, swingQ.data, date]);

  const results = useMemo(() => {
    const term = q.trim().toUpperCase();
    if (!term) return [];
    const matches = universe.filter(u => u.ticker.toUpperCase().includes(term));
    const priority = (ticker: string) => ticker === term ? 0 : ticker.startsWith(term) ? 1 : 2;
    return matches.sort((a, b) => priority(a.ticker) - priority(b.ticker) || a.ticker.localeCompare(b.ticker)).slice(0, 8);
  }, [q, universe]);

  const go = (ticker: string) => {
    setQ("");
    setOpen(false);
    router.push(buildDetailHref(date, ticker.toUpperCase(), returnHref));
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      const loading = candQ.isFetching || stagesQ.isFetching || swingQ.isFetching;
      const t = loading ? q.trim() : results[0]?.ticker ?? q.trim();
      if (t) go(t);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div ref={ref} className={cn("relative", className)} onBlur={(e) => { if (!ref.current?.contains(e.relatedTarget as Node)) setOpen(false); }}>
      <SearchInput
        value={q}
        onChange={(v) => { setQ(v); setOpen(true); }}
        onKeyDown={onKeyDown}
        placeholder="Search ticker…"
      />
      {open && q.trim() && (
        <div className="fixed inset-x-2 top-full z-50 max-h-[65dvh] overflow-y-auto sm:absolute sm:inset-x-0 mt-1.5 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--surface-2)] p-1 shadow-[var(--shadow-lg)] animate-rise">
          {results.length === 0 && (candQ.isFetching || stagesQ.isFetching || swingQ.isFetching) ? (
            <div className="px-3 py-2 text-xs text-[var(--fg-faint)]" role="status">Loading tickers…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-[var(--fg-faint)]">
              No match. Press <CornerDownLeft className="inline h-3 w-3" /> to open <span className="font-mono text-[var(--fg-muted)]">{q.trim().toUpperCase()}</span>
            </div>
          ) : (
            results.map((r) => (
              <button
                key={r.ticker}
                type="button"
                onPointerDown={(e) => e.preventDefault()}
                onClick={() => go(r.ticker)}
                className="flex min-h-11 w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left hover:bg-[var(--surface-3)] transition-colors"
              >
                <span className="font-mono text-[13px] font-medium text-[var(--fg)]">{r.ticker}</span>
                {r.tradePlan && <TradeStatusBadge tradePlan={r.tradePlan} compact />}
                {r.actionability && (
                  <Badge size="sm" variant={actionabilityVariant(r.actionability)} className="ml-auto">
                    {r.actionability.replace(/_/g, " ")}
                  </Badge>
                )}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
