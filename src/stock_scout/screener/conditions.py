"""Filter conditions, and their translation to a DuckDB WHERE clause.

This is the Python side of the operator set defined in
`web/src/lib/screener/filters.ts`. The semantics are copied deliberately, because
the browser screener and this module answer the same questions about the same
rows and a quiet disagreement between them would be worse than either being
wrong on its own:

* a missing value fails **every** positive operator (only `is_unset` accepts it).
  SQL gives this for free - `NULL >= 5` is NULL, and WHERE drops it;
* `in` / `not_in` compare case-insensitively, as `String(raw).toLowerCase()` does;
* an empty group matches everything, so an unconstrained screen is a no-op.

`Raw` exists because two things the published trader rules need cannot be said
in the field/op/value vocabulary: comparing two columns to each other
(`sma150 > sma200`) and arithmetic against a derived column
(`price >= 1.30 * low_52w`). Rather than grow the operator set for those, a
condition may carry a SQL fragment plus the plain-English rule it encodes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Op = Literal[
    "between", "gte", "lte", "gt", "lt", "eq", "neq",
    "in", "not_in", "is_true", "is_false", "is_set", "is_unset",
]

_SCALAR_SQL: dict[str, str] = {
    "gte": ">=", "lte": "<=", "gt": ">", "lt": "<", "eq": "=", "neq": "<>",
}


def _lit(value: object) -> str:
    """Render a Python value as a DuckDB literal."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


@dataclass(frozen=True)
class Cond:
    """A single field comparison, mirroring `FilterCondition` in filters.ts."""

    field: str
    op: Op
    value: float | str | bool | None = None
    min: float | None = None
    max: float | None = None
    values: tuple[str, ...] = ()

    def to_sql(self) -> str:
        col = f'"{self.field}"'
        if self.op == "is_set":
            return f"{col} IS NOT NULL"
        if self.op == "is_unset":
            return f"{col} IS NULL"
        if self.op == "is_true":
            return f"{col} = TRUE"
        if self.op == "is_false":
            return f"{col} = FALSE"
        if self.op in ("in", "not_in"):
            if not self.values:
                # An empty set matches nothing; `not_in` then matches anything
                # present. Mirrors the TS, where `set.includes` is always false.
                return f"{col} IS NULL AND FALSE" if self.op == "in" else f"{col} IS NOT NULL"
            joined = ", ".join(_lit(str(v).lower()) for v in self.values)
            test = f"lower(CAST({col} AS VARCHAR)) IN ({joined})"
            return test if self.op == "in" else f"NOT ({test}) AND {col} IS NOT NULL"
        if self.op == "between":
            parts = []
            if self.min is not None:
                parts.append(f"{col} >= {_lit(self.min)}")
            if self.max is not None:
                parts.append(f"{col} <= {_lit(self.max)}")
            return "(" + " AND ".join(parts) + ")" if parts else "TRUE"
        sql_op = _SCALAR_SQL.get(self.op)
        if sql_op is None:
            raise ValueError(f"unknown operator: {self.op}")
        if self.value is None:
            # TS returns false when the comparison value is absent, rather than
            # treating it as zero.
            return "FALSE"
        return f"{col} {sql_op} {_lit(self.value)}"


@dataclass(frozen=True)
class Raw:
    """A SQL fragment plus the rule it encodes, for things field/op cannot say."""

    sql: str
    rule: str

    def to_sql(self) -> str:
        return f"({self.sql})"


@dataclass(frozen=True)
class Group:
    """Nested ANY/ALL group, mirroring `FilterGroup` in filters.ts."""

    logic: Literal["ALL", "ANY"] = "ALL"
    conditions: tuple[Cond | Raw, ...] = ()
    groups: tuple[Group, ...] = field(default_factory=tuple)

    def to_sql(self) -> str:
        parts = [c.to_sql() for c in self.conditions]
        parts += [g.to_sql() for g in self.groups]
        if not parts:
            return "TRUE"  # an empty group constrains nothing
        joiner = " AND " if self.logic == "ALL" else " OR "
        return "(" + joiner.join(parts) + ")"

    def fields(self) -> set[str]:
        """Every column name referenced, for the history-requirement check."""
        out = {c.field for c in self.conditions if isinstance(c, Cond)}
        for g in self.groups:
            out |= g.fields()
        return out


def all_of(*items: Cond | Raw | Group) -> Group:
    conds = tuple(i for i in items if not isinstance(i, Group))
    return Group("ALL", conds, tuple(i for i in items if isinstance(i, Group)))


def any_of(*items: Cond | Raw | Group) -> Group:
    conds = tuple(i for i in items if not isinstance(i, Group))
    return Group("ANY", conds, tuple(i for i in items if isinstance(i, Group)))
