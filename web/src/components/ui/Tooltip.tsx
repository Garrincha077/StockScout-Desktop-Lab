"use client";

import { useState } from "react";
import { cn } from "@/lib/ui";

/** Lightweight CSS hover/focus tooltip. For long content prefer native title. */
export function Tooltip({
  content,
  children,
  side = "top",
  wrapperClassName,
  className,
}: {
  content: React.ReactNode;
  children: React.ReactNode;
  side?: "top" | "bottom" | "left" | "right";
  wrapperClassName?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  if (!content) return <>{children}</>;
  return (
    <span
      className={cn("relative inline-flex", wrapperClassName)}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      {children}
      {open && (
        <span
          role="tooltip"
          className={cn(
            "pointer-events-none absolute left-1/2 z-50 -translate-x-1/2 whitespace-normal rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--surface-3)] px-2.5 py-1.5 text-[11px] font-normal normal-case tracking-normal text-[var(--fg)] shadow-[var(--shadow-md)] w-max max-w-[260px] animate-fade-in",
            side === "top" && "bottom-full mb-1.5",
            side === "bottom" && "top-full mt-1.5",
            side === "left" && "left-auto right-full top-1/2 mr-1.5 -translate-y-1/2 translate-x-0",
            side === "right" && "left-full top-1/2 ml-1.5 -translate-y-1/2 translate-x-0",
            className
          )}
        >
          {content}
        </span>
      )}
    </span>
  );
}
