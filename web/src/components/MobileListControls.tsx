"use client";

import { createContext, useContext, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import { Modal } from "./ui/Modal";

const PHONE_QUERY = "(max-width: 767px)";
function subscribePhone(listener: () => void) {
  const query = window.matchMedia(PHONE_QUERY);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}
function phoneSnapshot() { return window.matchMedia(PHONE_QUERY).matches; }
function serverSnapshot() { return false; }

export function usePhoneLayout() {
  return useSyncExternalStore(subscribePhone, phoneSnapshot, serverSnapshot);
}

type ListContext = {
  mobile: boolean;
  sortTarget: HTMLDivElement | null;
  setSortSummary: (value: string | null) => void;
  setViewControl: (value: ReactNode) => void;
  setResultCount: (value: number | null) => void;
  setCompactView: (value: boolean) => void;
};
const Context = createContext<ListContext | null>(null);
export function useMobileListContext() { return useContext(Context); }

/** One copy of each control: inline on desktop, inside the phone dialog when opened. */
export function MobileListControls({ title, count, summary, activeCount = 0, controls, children }: {
  title: string;
  count: number;
  summary?: string;
  activeCount?: number;
  controls: ReactNode;
  children: ReactNode;
}) {
  const mobile = usePhoneLayout();
  const [open, setOpen] = useState(false);
  const [sortTarget, setSortTarget] = useState<HTMLDivElement | null>(null);
  const [sortSummary, setSortSummary] = useState<string | null>(null);
  const [viewControl, setViewControl] = useState<ReactNode>(null);
  const [resultCount, setResultCount] = useState<number | null>(null);
  const [compactView, setCompactView] = useState(false);
  const compact = mobile || compactView;
  const shown = resultCount ?? count;
  const context = useMemo(() => ({ mobile, sortTarget, setSortSummary, setViewControl, setResultCount, setCompactView }), [mobile, sortTarget]);

  return (
    <Context.Provider value={context}>
      <div className={`shrink-0 border-b border-[var(--border)] px-3 py-2 ${compact ? "" : "md:hidden"}`} data-mobile-list-header>
        <div className="flex min-w-0 items-center gap-2">
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-sm font-semibold">{title}</h1>
            <p className="truncate text-[11px] text-[var(--fg-muted)]" title={[summary, sortSummary].filter(Boolean).join(" · ")}>
              <span className="tnum">{shown.toLocaleString()} shown</span>{summary ? ` · ${summary}` : ""}{sortSummary ? ` · ${sortSummary}` : ""}
            </p>
          </div>
          {viewControl}
          <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog" aria-expanded={compact && open} className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded border border-[var(--border)] bg-[var(--surface-1)] px-3 text-xs">
            <SlidersHorizontal className="h-4 w-4" /> Controls{activeCount > 0 ? <span className="tnum text-[var(--accent-strong)]">{activeCount}</span> : null}
          </button>
        </div>
      </div>
      {!compact ? <div className="hidden shrink-0 md:block">{controls}</div> : null}
      {children}
      <Modal open={compact && open} onClose={() => setOpen(false)} title={`${title} · controls`} width="lg" footer={<button type="button" onClick={() => setOpen(false)} className="min-h-11 rounded bg-[var(--accent)] px-4 text-xs font-medium text-[var(--accent-fg,#fff)]">Show {shown.toLocaleString()} results</button>}>
        <div className="mobile-list-controls">{controls}</div>
        <div ref={setSortTarget} />
      </Modal>
    </Context.Provider>
  );
}
