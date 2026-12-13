export type ChartLabelMode = "auto" | "compact" | "full";
export type ResolvedChartLabelMode = Exclude<ChartLabelMode, "auto">;

export const CHART_LABELS_KEY = "scout:chart:labels:v1";
export const CHART_DESKTOP_QUERY = "(min-width: 768px)";
export function isChartLabelMode(value: unknown): value is ChartLabelMode {
  return value === "auto" || value === "compact" || value === "full";
}

export function resolveChartLabelMode(mode: unknown, desktop: boolean): ResolvedChartLabelMode {
  if (mode === "compact" || mode === "full") return mode;
  return desktop ? "full" : "compact";
}
