"use client";

import { useCallback, useState } from "react";
import { ApiStatusBanner } from "@/components/ApiStatusBanner";
import { SnapshotBanner } from "@/components/SnapshotBanner";
import type { RunSummary } from "@/lib/types";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { AutomaticConditionChecks } from "../AutomaticConditionChecks";

export function AppShell({
  date,
  runs,
  children,
}: {
  date: string;
  runs: RunSummary[];
  children: React.ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const closeMobileMenu = useCallback(() => setMobileOpen(false), []);

  return (
    <div className="flex min-h-screen">
      <AutomaticConditionChecks />
      <Sidebar
        date={date}
        collapsed={collapsed && !mobileOpen}
        mobileOpen={mobileOpen}
        onClose={closeMobileMenu}
        onToggleCollapse={() => setCollapsed((v) => !v)}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar date={date} runs={runs} onMenuClick={() => setMobileOpen(true)} />
        <SnapshotBanner date={date} />
        <ApiStatusBanner />
        <main className="flex-1 min-h-0">{children}</main>
      </div>
    </div>
  );
}
