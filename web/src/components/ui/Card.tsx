import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/ui";

export function Card({
  children,
  className,
  hover,
}: {
  children: React.ReactNode;
  className?: string;
  hover?: boolean;
}) {
  return (
    <div
      className={cn(
        "rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--surface-1)] shadow-[var(--shadow-sm)]",
        hover && "transition-colors hover:border-[var(--border-strong)]",
        className
      )}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  action,
  className,
}: {
  title: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center justify-between px-4 py-3 border-b border-[var(--border-subtle)]", className)}>
      <h3 className="text-[11px] uppercase tracking-wider text-[var(--fg-muted)] font-semibold">{title}</h3>
      {action}
    </div>
  );
}

/** Compact KPI / metric card for the dashboard. */
export function KpiCard({
  label,
  value,
  sub,
  icon: Icon,
  tone = "default",
  className,
  title,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  icon?: LucideIcon;
  tone?: "default" | "green" | "yellow" | "red" | "accent";
  className?: string;
  title?: string;
}) {
  const toneColor: Record<string, string> = {
    default: "text-[var(--fg)]",
    green: "text-[var(--green)]",
    yellow: "text-[var(--yellow)]",
    red: "text-[var(--red)]",
    accent: "text-[var(--accent-strong)]",
  };
  const iconBg: Record<string, string> = {
    default: "bg-[var(--surface-2)] text-[var(--fg-muted)]",
    green: "bg-[var(--green-bg)] text-[var(--green)]",
    yellow: "bg-[var(--yellow-bg)] text-[var(--yellow)]",
    red: "bg-[var(--red-bg)] text-[var(--red)]",
    accent: "bg-[var(--accent-bg)] text-[var(--accent-strong)]",
  };
  return (
    <div
      title={title}
      className={cn(
        "flex items-center gap-3 rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--surface-1)] px-4 py-3 shadow-[var(--shadow-sm)] transition-colors hover:border-[var(--border-strong)]",
        className
      )}
    >
      {Icon && (
        <div className={cn("hidden sm:grid h-9 w-9 shrink-0 place-items-center rounded-[var(--radius-md)]", iconBg[tone])}>
          <Icon className="h-[18px] w-[18px]" strokeWidth={2} />
        </div>
      )}
      <div className="min-w-0">
        <div className="text-[10.5px] uppercase tracking-wider text-[var(--fg-faint)] font-semibold">{label}</div>
        <div className={cn("text-lg font-semibold leading-tight tnum break-words", toneColor[tone])}>{value}</div>
        {sub != null && <div className="mt-0.5 text-[11px] text-[var(--fg-muted)] break-words">{sub}</div>}
      </div>
    </div>
  );
}
