"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, Check } from "lucide-react";
import { cn } from "@/lib/ui";

export type DropdownOption<T extends string> = { value: T; label: string; hint?: string; title?: string };

export function Dropdown<T extends string>({
  value,
  options,
  onChange,
  className,
  align = "left",
  buttonClassName,
}: {
  value: T;
  options: DropdownOption<T>[];
  onChange: (v: T) => void;
  className?: string;
  align?: "left" | "right";
  buttonClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onEsc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onEsc);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onEsc);
    };
  }, [open]);

  const current = options.find((o) => o.value === value);

  return (
    <div ref={ref} className={cn("relative", className)}>
      <button
        onClick={() => setOpen((v) => !v)}
        title={current?.title}
        className={cn(
          "inline-flex items-center gap-1.5 h-9 px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] text-[13px] text-[var(--fg)] hover:border-[var(--border-strong)] transition-colors",
          buttonClassName
        )}
      >
        <span className="truncate">{current?.label ?? value}</span>
        <ChevronDown className={cn("h-4 w-4 text-[var(--fg-faint)] transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div
          className={cn(
            "absolute z-50 mt-1.5 min-w-[180px] max-h-[320px] overflow-auto scrollbar-thin rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--surface-2)] p-1 shadow-[var(--shadow-lg)] animate-rise",
            align === "right" ? "right-0" : "left-0"
          )}
        >
          {options.map((o) => (
            <button
              key={o.value}
              title={o.title}
              onClick={() => {
                onChange(o.value);
                setOpen(false);
              }}
              className={cn(
                "flex w-full items-center justify-between gap-3 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-[13px] transition-colors",
                o.value === value ? "bg-[var(--surface-3)] text-[var(--fg)]" : "text-[var(--fg-muted)] hover:bg-[var(--surface-3)] hover:text-[var(--fg)]"
              )}
            >
              <span className="truncate">
                {o.label}
                {o.hint && <span className="ml-2 text-[var(--fg-faint)]">{o.hint}</span>}
              </span>
              {o.value === value && <Check className="h-3.5 w-3.5 shrink-0 text-[var(--accent-strong)]" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
