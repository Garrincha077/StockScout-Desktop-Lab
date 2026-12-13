import type { GroupRsRow, SectorBreadth } from "./types.ts";

export type GroupMetric = "rs" | "s2";
export type RankedGroup = {
  name: string;
  rank: number;
  rs?: GroupRsRow;
  breadth?: SectorBreadth;
};

/** Each ranking uses its source population. A sector can have stages but too few RS ratings. */
export function rankGroups(groups: GroupRsRow[], breadth: SectorBreadth[], metric: GroupMetric): RankedGroup[] {
  const named = breadth.filter((row): row is SectorBreadth & { sector: string } => Boolean(row.sector) && row.total > 0);
  if (metric === "s2") {
    const rsByName = new Map(groups.map(row => [row.group, row]));
    named.sort((a, b) => b.counts[2] / b.total - a.counts[2] / a.total || a.sector.localeCompare(b.sector));
    return named.map((row, i) => ({ name: row.sector, rank: i + 1, breadth: row, rs: rsByName.get(row.sector) }));
  }
  const stageByName = new Map(named.map(row => [row.sector, row]));
  return [...groups].sort((a, b) => a.rank - b.rank)
    .map(row => ({ name: row.group, rank: row.rank, rs: row, breadth: stageByName.get(row.group) }));
}
