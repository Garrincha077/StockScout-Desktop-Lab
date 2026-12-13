import type { CandidateRow } from "./types";

export function preferredPoints(row: CandidateRow): number | null {
  return row.ma_cluster_research?.points ?? null;
}

export function preferredMetric(row: CandidateRow, key: string): number | null {
  return row.ma_cluster_research?.metrics?.[key] ?? null;
}

export function archetypeLabel(value: string | null | undefined): string {
  if (value === "recovery_reclaim") return "Recovery / Reclaim";
  if (value === "tight_efficient") return "Tight / Efficient";
  if (value === "fresh_momentum") return "Fresh Momentum";
  if (value === "balanced") return "Balanced";
  return "Unavailable";
}

export function filterAndSortPreferred(rows: CandidateRow[], minimumPoints: number): CandidateRow[] {
  return rows
    .filter((row) => row.ma_cluster_research?.coverage === 6 && preferredPoints(row) != null)
    .filter((row) => preferredPoints(row)! >= minimumPoints)
    .slice()
    .sort((a, b) => (preferredPoints(b) ?? -1) - (preferredPoints(a) ?? -1));
}
