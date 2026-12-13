export type EtfQualityFilter = "fresh" | "stale" | "all";

type SourceRow = { last_bar?: string | null; data_status?: string };

export function filterEtfQuality<T extends SourceRow>(rows: T[], selectedRun: string, targetSession: string | undefined, filter: EtfQualityFilter): T[] {
  if (filter === "all") return rows;
  if (filter === "stale") return rows.filter((row) => row.data_status !== "fresh" || row.last_bar !== targetSession);
  const selected = selectedRun.slice(0, 10);
  if (targetSession !== selected) return [];
  return rows.filter((row) => row.data_status === "fresh" && row.last_bar === selected);
}
