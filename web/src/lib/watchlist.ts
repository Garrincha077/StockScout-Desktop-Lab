"use client";

import { useCallback } from "react";
import { useNamedWatchlists } from "./namedWatchlists";

const EMPTY: string[] = [];

/**
 * Backwards-compatible watchlist hook. Now a thin wrapper over the *active*
 * named watchlist (see namedWatchlists.ts) so every existing WatchStar /
 * `useWatchlist()` call-site keeps working unchanged: the star toggles the
 * ticker in whichever list is currently active.
 */
export function useWatchlist() {
  const { active, toggleActive } = useNamedWatchlists();
  const tickers = active?.tickers ?? EMPTY;

  const has = useCallback((t: string) => tickers.includes(t.toUpperCase()), [tickers]);
  const toggle = useCallback((t: string) => toggleActive(t), [toggleActive]);

  return { tickers, has, toggle, count: tickers.length };
}
