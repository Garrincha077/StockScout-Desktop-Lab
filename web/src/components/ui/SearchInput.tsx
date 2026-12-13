"use client";

import { Search, X } from "lucide-react";
import { cn } from "@/lib/ui";

export function SearchInput({
  value,
  onChange,
  placeholder = "Search…",
  className,
  autoFocus,
  onKeyDown,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
  autoFocus?: boolean;
  onKeyDown?: (e: React.KeyboardEvent<HTMLInputElement>) => void;
}) {
  return (
    <div
      className={cn(
        "group flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-0)] px-2.5 h-9 transition-colors focus-within:border-[var(--accent)] focus-within:shadow-[0_0_0_3px_var(--accent-bg)]",
        className
      )}
    >
      <Search className="h-4 w-4 shrink-0 text-[var(--fg-faint)]" strokeWidth={2} />
      <input
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        aria-label={placeholder}
        className="min-w-0 w-full bg-transparent text-base sm:text-[13px] text-[var(--fg)] placeholder:text-[var(--fg-faint)] outline-none"
      />
      {value && (
        <button
          onClick={() => onChange("")}
          className="shrink-0 text-[var(--fg-faint)] hover:text-[var(--fg)]"
          aria-label="Clear search"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
