import type { FilterGroup, FilterCondition } from "./filters";

export function screenRuleFilter(filter: FilterGroup, context: { bucket: string; setupFilter: string; readinessLane: string; riskMode: "hide" | "all" | "only"; riskAvailable?: boolean }): FilterGroup {
  const conditions: FilterCondition[] = [];
  const riskMode = context.riskAvailable === false ? "all" : context.riskMode;
  if (context.bucket !== "all" && riskMode !== "only") conditions.push({ id: "rule_bucket", field: "actionability", op: "in", values: [context.bucket] });
  if (context.setupFilter !== "all") conditions.push({ id: "rule_setup", field: "primary_setup", op: "in", values: [context.setupFilter] });
  if (context.readinessLane !== "all") conditions.push({ id: "rule_readiness", field: "trade_status", op: "in", values: [context.readinessLane] });
  if (riskMode !== "all") conditions.push({ id: "rule_risk", field: "risk_level", op: riskMode === "only" ? "in" : "not_in", values: ["elevated", "excluded"] });
  return { id: "screen_rule", logic: "ALL", conditions, groups: [filter] };
}
