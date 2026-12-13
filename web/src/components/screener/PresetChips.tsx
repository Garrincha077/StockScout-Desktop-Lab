"use client";

import { Wand2, X } from "lucide-react";
import { cn } from "@/lib/ui";
import type { SavedScreen } from "@/lib/screener/savedScreens";

/**
 * One-click strategy-preset launcher. Renders the built-in screens as clickable
 * chips above the screener filter bar so the famous-trader presets (Minervini,
 * Weinstein, Qullamaggie, Oliver Kell, ...) are discoverable without opening the
 * Screens modal. Built-ins are grouped: "Strategy" (trader presets) vs the
 * original workflow "Screens". Clicking a chip loads that screen; clicking the
 * active chip (or Clear) resets to the default view.
 */

const GROUP_ORDER = ["Personal", "Screens", "Strategy"];

export function PresetChips({
  screens,
  activeId,
  onSelect,
  onClear,
}: {
  screens: SavedScreen[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onClear: () => void;
}) {
  if (screens.length === 0) return null;

  const groups = GROUP_ORDER.map((label) => ({
    label,
    items: screens.filter((s) => (s.group ?? "Screens") === label),
  })).filter((g) => g.items.length > 0);

  return (
    <div className="space-y-1.5">
      {groups.map(({ label, items }, gi) => (
        <div key={label} className="flex items-start gap-2">
          <span className="mt-1 inline-flex w-[58px] shrink-0 items-center gap-1 text-[11px] font-medium uppercase tracking-wide text-[var(--fg-faint)]">
            {gi === 0 ? <Wand2 className="h-3.5 w-3.5" /> : null}
            {label}
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            {items.map((s) => {
              const active = s.id === activeId;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => (active ? onClear() : onSelect(s.id))}
                  title={`Load the "${s.name}" screen`}
                  aria-pressed={active}
                  className={cn(
                    "inline-flex min-h-9 items-center rounded-full border px-2.5 text-[12px] font-medium transition-colors",
                    active
                      ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg,#fff)]"
                      : "border-[var(--border)] bg-[var(--surface-1)] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
                  )}
                >
                  {s.name}
                </button>
              );
            })}
            {gi === groups.length - 1 && activeId && (
              <button
                type="button"
                onClick={onClear}
                title="Clear preset"
                className="inline-flex h-7 items-center gap-1 rounded-full px-2 text-[12px] text-[var(--fg-faint)] hover:text-[var(--red)]"
              >
                <X className="h-3.5 w-3.5" /> Clear
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
