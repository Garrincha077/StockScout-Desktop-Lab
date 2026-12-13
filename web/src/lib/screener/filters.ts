/**
 * Visual screener filter engine (Deepvue-style nested ANY/ALL groups).
 *
 * Pure, UI-agnostic logic so it can be unit-tested and reused by the filter
 * builder, saved screens, and CSV export. A screen is a tree of FilterGroups;
 * each group combines its conditions (and nested sub-groups) with ALL (AND) or
 * ANY (OR) logic. Conditions compare a row field against a value using a small
 * set of operators.
 */

export type FilterOp =
  | "between" // numeric range [min, max] (either bound optional)
  | "gte"
  | "lte"
  | "gt"
  | "lt"
  | "eq"
  | "neq"
  | "in" // enum/string membership
  | "not_in"
  | "is_true"
  | "is_false"
  | "is_set" // value present (not null/empty)
  | "is_unset";

export type FilterValue = number | string | boolean | null;

export type FilterCondition = {
  id: string;
  field: string;
  op: FilterOp;
  // `value` is used by scalar ops; `min`/`max` by `between`; `values` by in/not_in.
  value?: FilterValue;
  min?: number | null;
  max?: number | null;
  values?: string[];
};

export type GroupLogic = "ALL" | "ANY";

export type FilterGroup = {
  id: string;
  logic: GroupLogic;
  conditions: FilterCondition[];
  groups: FilterGroup[];
};

export type Row = Record<string, unknown>;

function asNumber(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string") {
    const n = Number(v.replace(/[$,%]/g, ""));
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function isMissing(v: unknown): boolean {
  return v == null || v === "" || (typeof v === "number" && !Number.isFinite(v));
}

/** Evaluate a single condition against a row. Missing values fail every
 *  positive operator (except is_unset), so a filter never silently "passes"
 *  rows that lack the field. */
export function matchCondition(row: Row, c: FilterCondition): boolean {
  const raw = row[c.field];

  switch (c.op) {
    case "is_set":
      return !isMissing(raw);
    case "is_unset":
      return isMissing(raw);
    case "is_true":
      return raw === true;
    case "is_false":
      return raw === false;
    case "in":
    case "not_in": {
      const set = (c.values ?? []).map((s) => String(s).toLowerCase());
      const hit = !isMissing(raw) && set.includes(String(raw).toLowerCase());
      return c.op === "in" ? hit : !hit;
    }
    default:
      break;
  }

  // Numeric comparisons below.
  const n = asNumber(raw);
  if (n == null) return false;

  switch (c.op) {
    case "between": {
      if (c.min != null && n < c.min) return false;
      if (c.max != null && n > c.max) return false;
      return true;
    }
    case "gte":
      return c.value != null && n >= Number(c.value);
    case "lte":
      return c.value != null && n <= Number(c.value);
    case "gt":
      return c.value != null && n > Number(c.value);
    case "lt":
      return c.value != null && n < Number(c.value);
    case "eq":
      return c.value != null && n === Number(c.value);
    case "neq":
      return c.value != null && n !== Number(c.value);
    default:
      return false;
  }
}

/** Evaluate a (possibly nested) group against a row. An empty group matches
 *  everything (no constraints), so an untouched builder is a no-op filter. */
export function matchGroup(row: Row, g: FilterGroup): boolean {
  const results: boolean[] = [
    ...g.conditions.map((c) => matchCondition(row, c)),
    ...g.groups.map((sub) => matchGroup(row, sub)),
  ];
  if (results.length === 0) return true;
  return g.logic === "ALL" ? results.every(Boolean) : results.some(Boolean);
}

/** Convenience alias used by views. */
export function matchRow(row: Row, root: FilterGroup): boolean {
  return matchGroup(row, root);
}

/** True when the group (recursively) has no conditions — i.e. a no-op filter. */
export function isEmptyGroup(g: FilterGroup): boolean {
  return g.conditions.length === 0 && g.groups.every(isEmptyGroup);
}

let _idSeq = 0;
function nextId(prefix: string): string {
  _idSeq += 1;
  return `${prefix}_${Date.now().toString(36)}_${_idSeq}`;
}

export function emptyGroup(logic: GroupLogic = "ALL"): FilterGroup {
  return { id: nextId("grp"), logic, conditions: [], groups: [] };
}

export function newCondition(field: string, op: FilterOp = "gte"): FilterCondition {
  return { id: nextId("cnd"), field, op };
}

/** Count active leaf conditions across the tree (for UI badges). */
export function countConditions(g: FilterGroup): number {
  return g.conditions.length + g.groups.reduce((acc, sub) => acc + countConditions(sub), 0);
}
