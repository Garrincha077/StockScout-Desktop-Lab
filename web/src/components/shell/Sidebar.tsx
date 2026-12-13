"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { LineChart, Layers, Star, Settings, ChevronsLeft, X, Radar, Zap, CircleHelp, LayoutDashboard, BellRing, Bell, Grid3x3, Rocket, TrendingUp, Smartphone, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/ui";
import { useWatchlist } from "@/lib/watchlist";
import { NAV_HELP_BY_KEY } from "@/lib/helpText";
import { decodeRunId, runHref } from "@/lib/runs";
import { Tooltip } from "@/components/ui/Tooltip";

type NavItem = { href: string; label: string; helpKey: string; icon: LucideIcon; match: (p: string) => boolean; badge?: number };

export function Sidebar({
  date,
  collapsed,
  mobileOpen,
  onClose,
  onToggleCollapse,
}: {
  date: string;
  collapsed: boolean;
  mobileOpen: boolean;
  onClose: () => void;
  onToggleCollapse: () => void;
}) {
  const drawerRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!mobileOpen) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    drawerRef.current?.querySelector<HTMLElement>("button, a")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab") return;
      const elements = drawerRef.current?.querySelectorAll<HTMLElement>("a[href], button:not([disabled])");
      if (!elements?.length) return;
      const first = elements[0], last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.body.style.overflow = previousOverflow; document.removeEventListener("keydown", onKey); previousFocus?.focus(); };
  }, [mobileOpen, onClose]);
  const rawPathname = usePathname() ?? "";
  const pathname = (() => {
    try {
      return decodeURIComponent(rawPathname);
    } catch {
      return rawPathname;
    }
  })();
  const { count } = useWatchlist();
  const runId = decodeRunId(date);
  const runBase = runHref(runId);

  const items: NavItem[] = [
    { href: `${runBase}/dashboard`, label: "Dashboard", helpKey: "dashboard", icon: LayoutDashboard, match: (p) => p.endsWith("/dashboard") },
    { href: runBase, label: "Screener", helpKey: "screener", icon: LineChart, match: (p) => p === `/runs/${runId}` },
    { href: `${runBase}/swing-trade`, label: "Swing Trade", helpKey: "swing-trade", icon: TrendingUp, match: (p) => p.endsWith("/swing-trade") },
    { href: `${runBase}/accumulation`, label: "Accumulation", helpKey: "accumulation", icon: Radar, match: (p) => p.endsWith("/accumulation") },
    { href: `${runBase}/crash-bases`, label: "Crash Bases", helpKey: "crash-bases", icon: BellRing, match: (p) => p.endsWith("/crash-bases") },
    { href: `${runBase}/launch`, label: "Launch", helpKey: "launch", icon: Zap, match: (p) => p.endsWith("/launch") },
    { href: `${runBase}/stages`, label: "Stages", helpKey: "stages", icon: Layers, match: (p) => p.endsWith("/stages") },
    { href: `${runBase}/groups`, label: "Groups", helpKey: "groups", icon: Grid3x3, match: (p) => p.endsWith("/groups") },
    { href: `${runBase}/etfs`, label: "ETFs", helpKey: "etfs", icon: Layers, match: (p) => p.includes("/etfs") },
    { href: `${runBase}/ipos`, label: "IPOs", helpKey: "ipos", icon: Rocket, match: (p) => p.includes("/ipos") },
    { href: `${runBase}/macro`, label: "Macro", helpKey: "macro", icon: TrendingUp, match: (p) => p.includes("/macro") },
    { href: `${runBase}/watchlist`, label: "Watchlist", helpKey: "watchlist", icon: Star, match: (p) => p.endsWith("/watchlist"), badge: count },
    { href: `${runBase}/alerts`, label: "Alerts", helpKey: "alerts", icon: Bell, match: (p) => p.endsWith("/alerts") },
    { href: `${runBase}/help`, label: "Help", helpKey: "help", icon: CircleHelp, match: (p) => p.endsWith("/help") },
    { href: `/settings`, label: "Snapshot info", helpKey: "settings", icon: Settings, match: (p) => p.startsWith("/settings") },
    { href: "/install", label: "Install app", helpKey: "install", icon: Smartphone, match: (p) => p === "/install" },
  ];

  return (
    <>
      {/* Mobile backdrop */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 bg-black/60 md:hidden animate-fade-in" onClick={onClose} aria-hidden />
      )}
      <aside
        ref={drawerRef}
        role={mobileOpen ? "dialog" : undefined}
        aria-modal={mobileOpen || undefined}
        aria-label="StockScout navigation"
        className={cn(
          "z-50 flex flex-col border-r border-[var(--border)] bg-[var(--surface-0)] transition-all duration-200",
          // desktop
          "hidden md:flex md:sticky md:top-0 md:h-screen",
          collapsed ? "md:w-[var(--sidebar-w-collapsed)]" : "md:w-[var(--sidebar-w)]",
          // mobile drawer
          mobileOpen && "!flex fixed inset-y-0 left-0 h-[100dvh] w-[var(--sidebar-w)]"
        )}
      >
        {/* Brand */}
        <div className="flex shrink-0 items-center gap-2 h-[var(--topbar-h)] px-4 border-b border-[var(--border)]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/icons/stockscout-v2-192.png" width={32} height={32} alt="" className="h-8 w-8 shrink-0 rounded-lg" />
          {!collapsed && (
            <div className="flex flex-col leading-none">
              <span className="text-sm font-semibold tracking-tight">Scout</span>
              <span className="text-[10px] text-[var(--fg-faint)]">stock screener</span>
            </div>
          )}
          <button onClick={onClose} className="ml-auto grid h-11 w-11 place-items-center md:hidden text-[var(--fg-muted)] hover:text-[var(--fg)]" aria-label="Close menu">
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Nav */}
        <nav className="min-h-0 flex-1 overflow-y-auto p-2 pb-[max(8px,env(safe-area-inset-bottom))] space-y-1">
          {items.map((it) => {
            const active = it.match(pathname);
            const help = it.helpKey === "settings" ? "Saved snapshot details. Desktop administration is unavailable in this preview." : NAV_HELP_BY_KEY[it.helpKey]?.text;
            return (
              <Tooltip
                key={it.href}
                content={help}
                side="right"
                wrapperClassName="w-full"
                className="max-w-[280px]"
              >
                <Link prefetch={false}
                  href={it.href}
                  aria-current={active ? "page" : undefined}
                  onClick={onClose}
                  aria-label={collapsed && help ? `${it.label}: ${help}` : it.label}
                  className={cn(
                    "group flex items-center gap-3 rounded-[var(--radius-md)] px-3 py-2 text-[13px] font-medium transition-colors",
                    active
                      ? "bg-[var(--accent-bg)] text-[var(--accent-strong)]"
                      : "text-[var(--fg-muted)] hover:bg-[var(--surface-2)] hover:text-[var(--fg)]",
                    collapsed && "justify-center px-0"
                  )}
                >
                  <it.icon className="h-[18px] w-[18px] shrink-0" strokeWidth={2} />
                  {!collapsed && <span className="flex-1">{it.label}</span>}
                  {!collapsed && it.badge != null && it.badge > 0 && (
                    <span className="tnum rounded-full bg-[var(--surface-3)] px-1.5 py-0.5 text-[10px] text-[var(--fg-muted)]">
                      {it.badge}
                    </span>
                  )}
                </Link>
              </Tooltip>
            );
          })}
        </nav>

        {/* Collapse toggle (desktop only) */}
        <button
          onClick={onToggleCollapse}
          className="hidden md:flex items-center gap-2 m-2 px-3 py-2 rounded-[var(--radius-md)] text-[12px] text-[var(--fg-faint)] hover:bg-[var(--surface-2)] hover:text-[var(--fg)] transition-colors"
        >
          <ChevronsLeft className={cn("h-4 w-4 transition-transform", collapsed && "rotate-180")} />
          {!collapsed && <span>Collapse</span>}
        </button>
      </aside>
    </>
  );
}
