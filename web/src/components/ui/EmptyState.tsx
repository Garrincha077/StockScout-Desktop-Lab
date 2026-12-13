import { type LucideIcon, Inbox } from "lucide-react";
import { cn } from "@/lib/ui";

export function EmptyState({
  icon: Icon = Inbox,
  title,
  hint,
  action,
  className,
}: {
  icon?: LucideIcon;
  title: string;
  hint?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center text-center py-16 px-6 animate-fade-in", className)}>
      <div className="grid h-12 w-12 place-items-center rounded-full bg-[var(--surface-2)] text-[var(--fg-faint)] mb-3">
        <Icon className="h-6 w-6" strokeWidth={1.75} />
      </div>
      <div className="text-sm font-medium text-[var(--fg)]">{title}</div>
      {hint && <div className="mt-1 text-xs text-[var(--fg-muted)] max-w-sm">{hint}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
