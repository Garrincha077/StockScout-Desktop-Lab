"use client";

/**
 * Keep flagged names out of the way without hiding that they exist.
 *
 * On the run of 2026-07-28 the screen was leading with dead money: 48 candidates
 * carried an M&A verdict and stayed in the list, and three of the top four by
 * score were among them. A price-side fix has since excluded eight of those
 * outright, but 40 remain and the highest-scoring candidate of the whole run is
 * one of them. Hence a default that hides rather than a badge that warns.
 *
 * The selection itself lives in `riskSelection.ts`, React-free so it can be
 * tested directly; this file is the stateful wrapper around it.
 */
import { useMemo } from "react";

import { isRisky, selectByRiskMode, type RiskMode } from "@/lib/riskSelection";
import type { CandidateRow } from "@/lib/types";
import { usePersistentState } from "@/lib/usePersistentState";

export { isRisky, selectByRiskMode };
export type { RiskMode };

/** Not keyed by date: this is how the user reads the screen, not a fact about a run. */
const STORAGE_KEY = "scout:risk-filter";

export type RiskFilter = {
  mode: RiskMode;
  setMode: (mode: RiskMode) => void;
  /** Rows to show, per the current mode. */
  visible: CandidateRow[];
  /** How many of the supplied rows are flagged, for the segment label. */
  riskyCount: number;
  /**
   * False when no row carries `risk_level` at all — a run promoted before the
   * field existed. The control must say so rather than offer a filter that
   * silently does nothing, which would read as "this run is clean".
   */
  available: boolean;
};

/**
 * `excluded` are the names policy removed from the run outright — rightly so;
 * they are shown only so the verdict can be audited. They arrive from a
 * separate endpoint, overlap the candidates by nothing, and already carry
 * `risk_level: "excluded"` — so they need no special case beyond being passed
 * in at all.
 */
export function useRiskFilter(rows: CandidateRow[], excluded: CandidateRow[] = []): RiskFilter {
  const [mode, setMode] = usePersistentState<RiskMode>(STORAGE_KEY, "hide");

  const available = useMemo(() => rows.some((r) => r.risk_level != null), [rows]);
  const riskyCount = useMemo(
    () => rows.filter(isRisky).length + excluded.length,
    [rows, excluded]
  );

  const visible = useMemo(
    () => selectByRiskMode(rows, excluded, mode, available),
    [rows, excluded, mode, available]
  );

  return { mode, setMode, visible, riskyCount, available };
}
