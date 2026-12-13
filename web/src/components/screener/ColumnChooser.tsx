"use client";

import type { VisibilityState } from "@tanstack/react-table";
import { Modal } from "@/components/ui/Modal";
import { FIELD_GROUP_HELP } from "@/lib/helpText";
import { FIELDS, FIELD_GROUPS } from "@/lib/screener/fields";

/**
 * Data panel: toggle which screener columns are visible. Operates on a
 * TanStack `VisibilityState` keyed by column id (== field key).
 */
export function ColumnChooser({
  open,
  onClose,
  visibility,
  onChange,
  onReset,
}: {
  open: boolean;
  onClose: () => void;
  visibility: VisibilityState;
  onChange: (v: VisibilityState) => void;
  onReset: () => void;
}) {
  const isVisible = (key: string) => visibility[key] !== false;
  const toggle = (key: string) => onChange({ ...visibility, [key]: !isVisible(key) });

  const visibleCount = FIELDS.filter((f) => isVisible(f.key)).length;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Columns · ${visibleCount} shown`}
      width="md"
      footer={
        <>
          <button
            type="button"
            onClick={onReset}
            className="rounded border border-[var(--border)] px-3 py-1.5 text-[13px] text-[var(--fg-muted)] hover:text-[var(--fg)]"
          >
            Reset to default
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded bg-[var(--accent)] px-3 py-1.5 text-[13px] font-semibold text-[var(--accent-fg,#fff)]"
          >
            Done
          </button>
        </>
      }
    >
      <div className="space-y-4">
        {FIELD_GROUPS.map((g) => (
          <div key={g}>
            <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--fg-faint)]" title={FIELD_GROUP_HELP[g]}>
              {g}
            </div>
            <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
              {FIELDS.filter((f) => f.group === g).map((f) => (
                <label
                  key={f.key}
                  className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-[13px] hover:bg-[var(--surface-2)]"
                  title={f.hint}
                >
                  <input
                    type="checkbox"
                    checked={isVisible(f.key)}
                    onChange={() => toggle(f.key)}
                    className="accent-[var(--accent)]"
                  />
                  <span className={isVisible(f.key) ? "text-[var(--fg)]" : "text-[var(--fg-muted)]"}>
                    {f.label}
                  </span>
                </label>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Modal>
  );
}
