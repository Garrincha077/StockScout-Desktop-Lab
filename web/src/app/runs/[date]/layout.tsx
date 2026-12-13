import { snapshotRepository } from "@/lib/snapshot-server";
import { redirect } from "next/navigation";
import { decodeRunId, runHref } from "@/lib/runs";
import { AppShell } from "@/components/shell/AppShell";
import type { RunSummary } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function RunLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ date: string }>;
}) {
  const date = decodeRunId((await params).date);
  let runs: RunSummary[] = [];
  try {
    runs = await snapshotRepository.runs();
  } catch {
    runs = [];
  }
  // A nightly snapshot replaces the published session. Phone bookmarks for
  // an older session should open the current report instead of empty screens.
  if (runs.length && !runs.some((run) => (run.run_id || run.date) === date)) {
    redirect(runHref(runs[0].run_id || runs[0].date));
  }

  return (
    <AppShell date={date} runs={runs}>
      {children}
    </AppShell>
  );
}
