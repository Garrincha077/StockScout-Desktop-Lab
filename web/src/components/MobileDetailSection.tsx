"use client";

import { useState, useSyncExternalStore, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

const DESKTOP_QUERY = "(min-width: 1024px)";

function subscribeDesktop(listener: () => void) {
  const query = window.matchMedia(DESKTOP_QUERY);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}

function desktopSnapshot() {
  return window.matchMedia(DESKTOP_QUERY).matches;
}

function serverSnapshot() {
  return false;
}

/** Mobile disclosure without replacing its children or duplicating desktop headings. */
export function MobileDetailSection({
  id,
  title,
  summary,
  children,
  defaultOpen = false,
}: {
  id: string;
  title: string;
  summary?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const desktop = useSyncExternalStore(subscribeDesktop, desktopSnapshot, serverSnapshot);
  const [mobileOpen, setMobileOpen] = useState(defaultOpen);

  return (
    <details
      id={id}
      open={desktop || mobileOpen}
      onToggle={(event) => {
        if (!desktop) setMobileOpen(event.currentTarget.open);
      }}
      className="group rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--surface-0)] lg:block lg:rounded-none lg:border-0 lg:bg-transparent"
      data-mobile-detail-section
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 px-3 py-2.5 lg:hidden [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">{title}</span>
          {summary != null && (
            <span className="mt-0.5 block text-xs text-[var(--fg-muted)]">{summary}</span>
          )}
        </span>
        <ChevronDown aria-hidden="true" className="h-4 w-4 shrink-0 text-[var(--fg-muted)] transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-3 border-t border-[var(--border)] p-3 lg:space-y-4 lg:border-0 lg:p-0" data-mobile-detail-body>
        {children}
      </div>
    </details>
  );
}
