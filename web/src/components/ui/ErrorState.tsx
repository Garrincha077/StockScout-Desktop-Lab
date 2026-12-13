"use client";

import { AlertTriangle, RotateCw } from "lucide-react";
import { cn } from "@/lib/ui";
import { Button } from "./Button";

export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
  className,
}: {
  title?: string;
  message?: React.ReactNode;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center text-center py-16 px-6 animate-fade-in", className)}>
      <div className="grid h-12 w-12 place-items-center rounded-full bg-[var(--red-bg)] text-[var(--red)] mb-3">
        <AlertTriangle className="h-6 w-6" strokeWidth={1.75} />
      </div>
      <div className="text-sm font-medium text-[var(--fg)]">{title}</div>
      {message && <div className="mt-1 text-xs text-[var(--fg-muted)] max-w-md break-words">{message}</div>}
      {onRetry && (
        <Button variant="secondary" size="sm" icon={RotateCw} className="mt-4" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}
