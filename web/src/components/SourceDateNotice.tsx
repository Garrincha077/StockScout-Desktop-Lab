import { sourceDateStatus } from "@/lib/viewDataQuality";

export function SourceDateNotice({ source, selectedRun, label }: { source?: string | null; selectedRun: string; label: string }) {
  const status = sourceDateStatus(source, selectedRun);
  if (status.state === "current") return null;
  return (
    <p role="status" className="rounded-[var(--radius-md)] border border-[var(--yellow)]/30 bg-[var(--yellow-bg)] px-3 py-2 text-xs leading-relaxed text-[var(--fg-muted)]">
      {status.state === "older" ? `${label} uses data from ${status.date}, ${status.days} calendar day${status.days === 1 ? "" : "s"} before this session. Prices and classifications below belong to that date.`
        : status.state === "newer" ? `${label} shows the latest available data (${status.date}), after the selected session ${status.session}. It is not a historical snapshot for this run.`
          : `${label} has no verified source date. Freshness is unknown.`}
    </p>
  );
}
