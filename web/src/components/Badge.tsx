import { cva, type VariantProps } from "class-variance-authority";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/ui";

const badge = cva(
  "inline-flex items-center gap-1 rounded-md border text-[11px] font-medium uppercase tracking-wide whitespace-nowrap",
  {
    variants: {
      variant: {
        neutral: "bg-[var(--surface-2)] text-[var(--fg-muted)] border-[var(--border)]",
        green: "bg-[var(--green-bg)] text-[var(--green)] border-[var(--green)]/30",
        yellow: "bg-[var(--yellow-bg)] text-[var(--yellow)] border-[var(--yellow)]/30",
        red: "bg-[var(--red-bg)] text-[var(--red)] border-[var(--red)]/30",
        blue: "bg-[var(--blue-bg)] text-[var(--accent-strong)] border-[var(--accent)]/30",
        accent: "bg-[var(--accent-bg)] text-[var(--accent-strong)] border-[var(--accent-strong)]/40",
        actionable: "bg-[var(--green-bg)] text-[var(--green)] border-[var(--green)]/30",
        near: "bg-[var(--blue-bg)] text-[var(--accent-strong)] border-[var(--accent)]/30",
        forming: "bg-[var(--accent-bg)] text-[var(--accent-strong)] border-[var(--accent-strong)]/40",
        watch: "bg-[var(--surface-2)] text-[var(--fg-muted)] border-[var(--border)]",
        excluded: "bg-[var(--red-bg)] text-[var(--red)] border-[var(--red)]/30",
        new: "bg-[var(--yellow-bg)] text-[var(--yellow)] border-[var(--yellow)]/30",
        promoted: "bg-[var(--green-bg)] text-[var(--green)] border-[var(--green)]/30",
        demoted: "bg-[var(--red-bg)] text-[var(--red)] border-[var(--red)]/30",
        dropped: "bg-[var(--surface-2)] text-[var(--fg-faint)] line-through border-[var(--border)]",
        unchanged: "bg-transparent text-[var(--fg-faint)] border-transparent",
      },
      size: {
        sm: "px-1.5 py-0.5 text-[10px]",
        md: "px-2 py-0.5 text-[11px]",
      },
    },
    defaultVariants: { variant: "neutral", size: "md" },
  }
);

export type Variant = NonNullable<VariantProps<typeof badge>["variant"]>;

export function Badge({
  children,
  variant,
  size,
  className,
  title,
  icon: Icon,
}: {
  children?: React.ReactNode;
  variant?: Variant;
  size?: "sm" | "md";
  className?: string;
  title?: string;
  icon?: LucideIcon;
}) {
  return (
    <span title={title} className={cn(badge({ variant, size }), className)}>
      {Icon && <Icon className="h-3 w-3 shrink-0" strokeWidth={2.25} />}
      {children}
    </span>
  );
}

export function actionabilityVariant(a: string): Variant {
  switch (a) {
    case "actionable_now":
      return "actionable";
    case "near_actionable":
      return "near";
    case "forming":
      return "forming";
    case "watch":
      return "watch";
    case "extended_too_late":
    case "excluded":
    case "not_valid":
      return "excluded";
    default:
      return "neutral";
  }
}

export function diffVariant(s: string): Variant {
  switch (s) {
    case "new":
      return "new";
    case "promoted":
      return "promoted";
    case "demoted":
      return "demoted";
    case "dropped":
      return "dropped";
    default:
      return "unchanged";
  }
}
