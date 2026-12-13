"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { decodeRunId, runHref } from "./runs";

export function useCurrentReturnHref() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const qs = searchParams.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}

export function buildDetailHref(date: string, ticker: string, fromHref?: string | null) {
  const base = runHref(date, `/${ticker.toUpperCase()}`);
  return fromHref ? `${base}?from=${encodeURIComponent(fromHref)}` : base;
}

export function sanitizeReturnHref(date: string, rawFrom: string | null | undefined) {
  const runId = decodeRunId(date);
  const fallback = runHref(runId);
  if (!rawFrom) return fallback;
  const decodedFrom = (() => {
    try {
      return decodeURIComponent(rawFrom);
    } catch {
      return rawFrom;
    }
  })();
  if (!decodedFrom.startsWith(`/runs/${runId}`)) return fallback;
  if (
    /^\/runs\/[^/]+\/[^/?#]+/.test(decodedFrom)
    && !decodedFrom.includes("/dashboard")
    && !decodedFrom.includes("/accumulation")
    && !decodedFrom.includes("/crash-bases")
    && !decodedFrom.includes("/launch")
    && !decodedFrom.includes("/stages")
    && !decodedFrom.includes("/groups")
    && !decodedFrom.includes("/etfs")
    && !decodedFrom.includes("/ipos")
    && !decodedFrom.includes("/macro")
    && !decodedFrom.includes("/alerts")
    && !decodedFrom.includes("/watchlist")
    && !decodedFrom.includes("/swing-trade")
    && !decodedFrom.includes("/help")
  ) {
    return fallback;
  }
  return rawFrom;
}

export function returnHrefLabel(href: string) {
  if (href.includes("/swing-trade")) return "Swing Trade";
  if (href.includes("/dashboard")) return "Dashboard";
  if (href.includes("/accumulation")) return "Accumulation";
  if (href.includes("/crash-bases")) return "Crash Bases";
  if (href.includes("/launch")) return "Launch";
  if (href.includes("/stages")) return "Stages";
  if (href.includes("/groups")) return "Groups";
  if (href.includes("/etfs")) return "ETFs";
  if (href.includes("/ipos")) return "IPOs";
  if (href.includes("/macro")) return "Macro";
  if (href.includes("/alerts")) return "Alerts";
  if (href.includes("/watchlist")) return "Watchlist";
  if (href.includes("/help")) return "Help";
  return "Screener";
}
