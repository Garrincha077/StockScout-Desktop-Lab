"use client";

import { cn } from "@/lib/ui";

export type Segment<T extends string> = {
  id: T;
  label: string;
  count?: number;
  tone?: "default" | "green" | "yellow" | "red" | "accent";
  title?: string;
};

const TONE: Record<string, string> = {
  default: "text-[var(--fg)]",
  green: "text-[var(--green)]",
  yellow: "text-[var(--yellow)]",
  red: "text-[var(--red)]",
  accent: "text-[var(--accent-strong)]",
};

export function SegmentedControl<T extends string>({
  segments,
  value,
  onChange,
  className,
}: {
  segments: Segment<T>[];
  value: T;
  onChange: (id: T) => void;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "inline-flex items-center gap-0.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] p-0.5",
        className
      )}
      role="tablist"
    >
      {segments.map((s) => {
        const active = s.id === value;
        return (
          <button
            key={s.id}
            role="tab"
            aria-selected={active}
            title={s.title}
            onClick={() => onChange(s.id)}
            className={cn(
              "px-3 py-1 text-xs rounded-[var(--radius-sm)] transition-colors font-medium",
              active
                ? "bg-[var(--surface-3)] text-[var(--fg)] shadow-[var(--shadow-sm)]"
                : "text-[var(--fg-muted)] hover:text-[var(--fg)]"
            )}
          >
            {s.label}
            {s.count != null && (
              <span className={cn("ml-1.5 tnum", active ? TONE[s.tone ?? "default"] : "text-[var(--fg-faint)]")}>
                {s.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
