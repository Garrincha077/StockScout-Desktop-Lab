"use client";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/ui";

export type ContextMenuItem =
  | { type?: "item"; label: string; onClick: () => void; icon?: ReactNode; danger?: boolean; active?: boolean; disabled?: boolean }
  | { type: "separator" }
  | { type: "label"; label: string };

/**
 * Cursor-anchored context menu — portals to <body>, closes on outside-click /
 * Esc / scroll / item click, and clamps itself inside the viewport. Mirrors the
 * Modal portal pattern + Dropdown outside-click/Esc pattern.
 */
export function ContextMenu({
  x,
  y,
  items,
  onClose,
}: {
  x: number;
  y: number;
  items: ContextMenuItem[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x, y });

  // Clamp into the viewport once measured.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const { width, height } = el.getBoundingClientRect();
    const pad = 8;
    const nx = Math.min(x, window.innerWidth - width - pad);
    const ny = Math.min(y, window.innerHeight - height - pad);
    setPos({ x: Math.max(pad, nx), y: Math.max(pad, ny) });
  }, [x, y, items]);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onEsc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    // Capture phase so a click anywhere (incl. the chart canvas) dismisses it.
    document.addEventListener("mousedown", onDoc, true);
    document.addEventListener("keydown", onEsc);
    window.addEventListener("scroll", onClose, true);
    window.addEventListener("resize", onClose);
    return () => {
      document.removeEventListener("mousedown", onDoc, true);
      document.removeEventListener("keydown", onEsc);
      window.removeEventListener("scroll", onClose, true);
      window.removeEventListener("resize", onClose);
    };
  }, [onClose]);

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      ref={ref}
      style={{ left: pos.x, top: pos.y }}
      className="fixed z-[120] min-w-[200px] rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--surface-2)] p-1 shadow-[var(--shadow-lg)] animate-rise"
      onContextMenu={(e) => e.preventDefault()}
    >
      {items.map((it, i) => {
        if (it.type === "separator") {
          return <div key={i} className="my-1 h-px bg-[var(--border)]" />;
        }
        if (it.type === "label") {
          return (
            <div key={i} className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--fg-faint)]">
              {it.label}
            </div>
          );
        }
        return (
          <button
            key={i}
            disabled={it.disabled}
            onClick={() => {
              if (it.disabled) return;
              it.onClick();
              onClose();
            }}
            className={cn(
              "flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-[13px] transition-colors disabled:opacity-40 disabled:cursor-not-allowed",
              it.danger
                ? "text-[var(--red)] hover:bg-[var(--red)]/10"
                : "text-[var(--fg-muted)] hover:bg-[var(--surface-3)] hover:text-[var(--fg)]",
              it.active && "text-[var(--fg)]"
            )}
          >
            {it.icon && <span className="shrink-0 text-[var(--fg-faint)]">{it.icon}</span>}
            <span className="truncate">{it.label}</span>
            {it.active && <span className="ml-auto text-[var(--accent-strong)]">✓</span>}
          </button>
        );
      })}
    </div>,
    document.body
  );
}
