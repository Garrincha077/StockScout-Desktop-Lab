import assert from "node:assert/strict";
import test from "node:test";

import { filterAndSortPreferred } from "../src/lib/maClusterResearch.ts";
import type { CandidateRow, MAClusterResearchProfile } from "../src/lib/types.ts";

function profile(points: number | null, coverage = 6): MAClusterResearchProfile {
  return {
    version: 1,
    timeframe: "daily",
    points,
    score: points == null ? null : Math.round((points / 6) * 1000) / 10,
    coverage,
    components: {},
    metrics: {},
    archetype: "balanced",
    archetype_confidence: 50,
    archetype_scores: {},
    warnings: [],
    search_text: "preferred breakout research fit",
    source: "ma_cluster_preferred_research_v1",
  };
}

function row(ticker: string, points: number | null, coverage = 6): CandidateRow {
  return {
    ticker,
    primary_setup: "ma_cluster_volume_breakout",
    score: 0,
    price: 10,
    ma_cluster_research: profile(points, coverage),
  } as CandidateRow;
}

test("Preferred MA filters complete profiles, applies threshold and preserves scan order on ties", () => {
  const result = filterAndSortPreferred(
    [row("FIRST", 4), row("TOP", 6), row("SECOND", 4), row("LOW", 3), row("PARTIAL", 6, 5)],
    4,
  );
  assert.deepEqual(result.map((item) => item.ticker), ["TOP", "FIRST", "SECOND"]);
});
