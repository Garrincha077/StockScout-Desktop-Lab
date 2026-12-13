import { cva, type VariantProps } from "class-variance-authority";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/ui";

const button = cva(
  "inline-flex items-center justify-center gap-2 font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed select-none",
  {
    variants: {
      variant: {
        primary: "bg-[var(--accent)] text-white hover:bg-[var(--accent-strong)] active:translate-y-px",
        secondary:
          "bg-[var(--surface-2)] text-[var(--fg)] border border-[var(--border)] hover:border-[var(--border-strong)] hover:bg-[var(--surface-3)]",
        ghost: "text-[var(--fg-muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-2)]",
        danger: "bg-[var(--red)] text-white hover:opacity-90",
      },
      size: {
        sm: "h-8 px-3 text-xs rounded-[var(--radius-md)]",
        md: "h-9 px-4 text-[13px] rounded-[var(--radius-md)]",
        icon: "h-8 w-8 rounded-[var(--radius-md)]",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  }
);

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof button> & { icon?: LucideIcon };

export function Button({ className, variant, size, icon: Icon, children, ...props }: ButtonProps) {
  return (
    <button className={cn(button({ variant, size }), className)} {...props}>
      {Icon && <Icon className="h-4 w-4 shrink-0" strokeWidth={2} />}
      {children}
    </button>
  );
}
