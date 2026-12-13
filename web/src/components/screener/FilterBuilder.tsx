"use client";

import { useMemo, useState } from "react";
import { Plus, Trash2, FolderPlus, GripVertical } from "lucide-react";
import type { CandidateRow } from "@/lib/types";
import {
  type FilterCondition,
  type FilterGroup,
  type FilterOp,
  type GroupLogic,
  emptyGroup,
  newCondition,
} from "@/lib/screener/filters";
import {
  FIELDS,
  FIELD_BY_KEY,
  FIELD_GROUPS,
  OPS_BY_TYPE,
  dynamicOptions,
  type FieldType,
} from "@/lib/screener/fields";
import { cn } from "@/lib/ui";

const NO_VALUE_OPS = new Set<FilterOp>(["is_true", "is_false", "is_set", "is_unset"]);

function fieldType(key: string): FieldType {
  return FIELD_BY_KEY[key]?.type ?? "number";
}

/** Default operator for a freshly-picked field's type. */
function defaultOp(type: FieldType): FilterOp {
  if (type === "bool") return "is_true";
  if (type === "enum") return "in";
  return "gte";
}

function ConditionEditor({
  cond,
  rows,
  onChange,
  onRemove,
  dragHandlers,
}: {
  cond: FilterCondition;
  rows: CandidateRow[];
  onChange: (c: FilterCondition) => void;
  onRemove: () => void;
  dragHandlers: {
    draggable: boolean;
    onDragStart: () => void;
    onDragOver: (e: React.DragEvent) => void;
    onDrop: () => void;
    onDragEnd: () => void;
    isDragOver: boolean;
  };
}) {
  const type = fieldType(cond.field);
  const ops = OPS_BY_TYPE[type];
  const enumOptions = useMemo(() => {
    if (type !== "enum") return [];
    const stat = FIELD_BY_KEY[cond.field]?.options ?? [];
    const dyn = dynamicOptions(rows, cond.field);
    return Array.from(new Set([...stat, ...dyn]));
  }, [type, cond.field, rows]);

  const setField = (key: string) => {
    const t = fieldType(key);
    onChange({ ...cond, field: key, op: defaultOp(t), value: undefined, min: null, max: null, values: [] });
  };

  const selectedValues = cond.values ?? [];
  const toggleValue = (v: string) => {
    const next = selectedValues.includes(v)
      ? selectedValues.filter((x) => x !== v)
      : [...selectedValues, v];
    onChange({ ...cond, values: next });
  };

  return (
    <div
      onDragOver={dragHandlers.onDragOver}
      onDrop={dragHandlers.onDrop}
      className={cn(
        "flex flex-wrap items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-2 py-1.5",
        dragHandlers.isDragOver && "border-[var(--accent-strong)]"
      )}
    >
      <span
        draggable={dragHandlers.draggable}
        onDragStart={dragHandlers.onDragStart}
        onDragEnd={dragHandlers.onDragEnd}
        className="cursor-grab text-[var(--fg-faint)] hover:text-[var(--fg-muted)] active:cursor-grabbing"
        title="Drag to reorder"
      >
        <GripVertical className="h-4 w-4" />
      </span>

      {/* Field */}
      <select
        value={cond.field}
        onChange={(e) => setField(e.target.value)}
        className="h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)]"
      >
        {FIELD_GROUPS.map((g) => (
          <optgroup key={g} label={g}>
            {FIELDS.filter((f) => f.group === g).map((f) => (
              <option key={f.key} value={f.key}>
                {f.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>

      {/* Operator */}
      <select
        value={cond.op}
        onChange={(e) => onChange({ ...cond, op: e.target.value as FilterOp })}
        className="h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)]"
      >
        {ops.map((o) => (
          <option key={o.op} value={o.op}>
            {o.label}
          </option>
        ))}
      </select>

      {/* Value(s) */}
      {type === "number" && cond.op === "between" && (
        <div className="flex items-center gap-1">
          <input
            type="number"
            value={cond.min ?? ""}
            placeholder="min"
            onChange={(e) => onChange({ ...cond, min: e.target.value === "" ? null : Number(e.target.value) })}
            className="h-8 w-20 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)] tnum"
          />
          <span className="text-[var(--fg-faint)]">–</span>
          <input
            type="number"
            value={cond.max ?? ""}
            placeholder="max"
            onChange={(e) => onChange({ ...cond, max: e.target.value === "" ? null : Number(e.target.value) })}
            className="h-8 w-20 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)] tnum"
          />
        </div>
      )}
      {type === "number" && cond.op !== "between" && !NO_VALUE_OPS.has(cond.op) && (
        <input
          type="number"
          value={typeof cond.value === "number" ? cond.value : (cond.value as string) ?? ""}
          placeholder="value"
          onChange={(e) => onChange({ ...cond, value: e.target.value === "" ? null : Number(e.target.value) })}
          className="h-8 w-24 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)] tnum"
        />
      )}
      {type === "enum" && (cond.op === "in" || cond.op === "not_in") && (
        <div className="flex flex-wrap items-center gap-1">
          {enumOptions.length === 0 && <span className="text-xs text-[var(--fg-faint)]">no values</span>}
          {enumOptions.map((v) => {
            const on = selectedValues.includes(v);
            return (
              <button
                key={v}
                type="button"
                onClick={() => toggleValue(v)}
                className={cn(
                  "rounded px-1.5 py-0.5 text-[11px] font-mono transition-colors",
                  on
                    ? "bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                    : "border border-[var(--border)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
                )}
              >
                {v.replace(/_/g, " ")}
              </button>
            );
          })}
        </div>
      )}

      <button
        type="button"
        onClick={onRemove}
        title="Remove condition"
        className="ml-auto rounded p-1 text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)]"
      >
        <Trash2 className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

function GroupEditor({
  group,
  rows,
  onChange,
  onRemove,
  depth,
}: {
  group: FilterGroup;
  rows: CandidateRow[];
  onChange: (g: FilterGroup) => void;
  onRemove?: () => void;
  depth: number;
}) {
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [overIdx, setOverIdx] = useState<number | null>(null);

  const setLogic = (logic: GroupLogic) => onChange({ ...group, logic });

  const addCondition = () => {
    const firstKey = FIELDS[0].key;
    onChange({ ...group, conditions: [...group.conditions, newCondition(firstKey, defaultOp(fieldType(firstKey)))] });
  };
  const addGroup = () => onChange({ ...group, groups: [...group.groups, emptyGroup("ANY")] });

  const updateCondition = (id: string, c: FilterCondition) =>
    onChange({ ...group, conditions: group.conditions.map((x) => (x.id === id ? c : x)) });
  const removeCondition = (id: string) =>
    onChange({ ...group, conditions: group.conditions.filter((x) => x.id !== id) });

  const updateSubGroup = (id: string, g: FilterGroup) =>
    onChange({ ...group, groups: group.groups.map((x) => (x.id === id ? g : x)) });
  const removeSubGroup = (id: string) =>
    onChange({ ...group, groups: group.groups.filter((x) => x.id !== id) });

  const reorder = (from: number, to: number) => {
    if (from === to) return;
    const next = [...group.conditions];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    onChange({ ...group, conditions: next });
  };

  return (
    <div
      className={cn(
        "rounded-[var(--radius-md)] border p-2.5",
        depth === 0
          ? "border-[var(--border-strong)] bg-[var(--surface-2)]"
          : "border-[var(--border)] bg-[var(--surface-1)]"
      )}
    >
      <div className="mb-2 flex items-center gap-2">
        <span className="text-[11px] uppercase tracking-wide text-[var(--fg-faint)]">Match</span>
        <div className="inline-flex overflow-hidden rounded border border-[var(--border)]">
          {(["ALL", "ANY"] as GroupLogic[]).map((l) => (
            <button
              key={l}
              type="button"
              onClick={() => setLogic(l)}
              className={cn(
                "px-2.5 py-1 text-[11px] font-semibold transition-colors",
                group.logic === l
                  ? "bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                  : "bg-[var(--surface-1)] text-[var(--fg-muted)] hover:text-[var(--fg)]"
              )}
            >
              {l === "ALL" ? "ALL (and)" : "ANY (or)"}
            </button>
          ))}
        </div>
        <span className="text-[11px] text-[var(--fg-faint)]">of the following</span>
        {onRemove && (
          <button
            type="button"
            onClick={onRemove}
            title="Remove group"
            className="ml-auto rounded p-1 text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)]"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      <div className="space-y-1.5">
        {group.conditions.map((c, i) => (
          <ConditionEditor
            key={c.id}
            cond={c}
            rows={rows}
            onChange={(nc) => updateCondition(c.id, nc)}
            onRemove={() => removeCondition(c.id)}
            dragHandlers={{
              draggable: true,
              onDragStart: () => setDragIdx(i),
              onDragOver: (e) => {
                e.preventDefault();
                if (overIdx !== i) setOverIdx(i);
              },
              onDrop: () => {
                if (dragIdx != null) reorder(dragIdx, i);
                setDragIdx(null);
                setOverIdx(null);
              },
              onDragEnd: () => {
                setDragIdx(null);
                setOverIdx(null);
              },
              isDragOver: overIdx === i && dragIdx != null && dragIdx !== i,
            }}
          />
        ))}

        {group.groups.map((g) => (
          <GroupEditor
            key={g.id}
            group={g}
            rows={rows}
            onChange={(ng) => updateSubGroup(g.id, ng)}
            onRemove={() => removeSubGroup(g.id)}
            depth={depth + 1}
          />
        ))}
      </div>

      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          onClick={addCondition}
          className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-2 py-1 text-[12px] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
        >
          <Plus className="h-3.5 w-3.5" /> Condition
        </button>
        {depth < 2 && (
          <button
            type="button"
            onClick={addGroup}
            className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-2 py-1 text-[12px] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
          >
            <FolderPlus className="h-3.5 w-3.5" /> Group
          </button>
        )}
      </div>
    </div>
  );
}

export function FilterBuilder({
  value,
  rows,
  onChange,
}: {
  value: FilterGroup;
  rows: CandidateRow[];
  onChange: (g: FilterGroup) => void;
}) {
  return <GroupEditor group={value} rows={rows} onChange={onChange} depth={0} />;
}
