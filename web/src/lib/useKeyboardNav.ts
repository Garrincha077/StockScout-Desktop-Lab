"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { runHref } from "./runs";

/**
 * Trader-friendly keyboard nav.
 *
 * - J / ArrowDown → next ticker
 * - K / ArrowUp   → previous ticker
 * - Esc / H       → back to watchlist (parent)
 *
 * Ignored when the focused element is an input/textarea/select so it doesn't
 * intercept form typing.
 */
export function useKeyboardNav({
  tickers,
  currentTicker,
  date,
  backHref,
  detailHref,
}: {
  tickers: string[];
  currentTicker?: string | null;
  date: string;
  backHref: string;
  detailHref?: (ticker: string) => string;
}) {
  const router = useRouter();
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      // Dialog shortcuts own their events, including Escape closing the dialog.
      if (e.defaultPrevented || document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        target?.isContentEditable
      ) {
        return;
      }
      // Don't hijack if user has modifier keys held (Cmd+R, Ctrl+L, etc.)
      if (e.ctrlKey || e.metaKey || e.altKey) return;

      const key = e.key.toLowerCase();
      if (!tickers.length && key !== "escape" && key !== "h") return;

      const idx = currentTicker
        ? tickers.indexOf(currentTicker.toUpperCase())
        : -1;

      if (key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = idx >= 0 ? Math.min(tickers.length - 1, idx + 1) : 0;
        router.push(detailHref ? detailHref(tickers[next]) : runHref(date, `/${tickers[next]}`));
      } else if (key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const prev = idx > 0 ? idx - 1 : tickers.length - 1;
        router.push(detailHref ? detailHref(tickers[prev]) : runHref(date, `/${tickers[prev]}`));
      } else if (key === "escape" || key === "h") {
        e.preventDefault();
        router.push(backHref);
      }
    }
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [
    router,
    tickers,
    currentTicker,
    date,
    backHref,
    detailHref,
  ]);
}
