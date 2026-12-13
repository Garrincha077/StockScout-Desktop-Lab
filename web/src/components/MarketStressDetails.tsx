import { sourceDateStatus } from "@/lib/viewDataQuality";
import { PersonalHyEditor } from "./PersonalHyEditor";

type ComponentData = {
  value?: number | null;
  observed_at?: string | null;
  source?: string | null;
  status?: string;
  cache_used?: boolean;
};

/** Native details works with touch and keyboard, including without hover. */
export function MarketStressDetails({ stress, date }: { stress?: Record<string, unknown>; date: string }) {
  if (!stress) return null;
  const components = stress.components as Record<string, ComponentData> | undefined;
  const rows: Array<{ key: string; label: string; fallback: unknown; suffix?: string }> = [
    { key: "weekly_rsi", label: "Weekly RSI(14)", fallback: stress.weekly_rsi },
    { key: "vix", label: "VIX / volatility", fallback: stress.vix },
    { key: "hy_spread", label: "High-yield credit spread", fallback: stress.hy_spread, suffix: "%" },
  ];
  const available = rows.filter(({ key, fallback }) => {
    const item = components?.[key];
    return item?.status !== "restricted" && typeof (item?.value ?? fallback) === "number";
  }).length;
  const provisional = stress.level_provisional === true || stress.data_status !== "complete" || available < 3;
  return (
    <details className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] text-xs">
      <summary className="min-h-11 cursor-pointer px-3 py-3 font-medium text-[var(--fg-muted)]">
        Market stress inputs · {available}/3 available{provisional ? " · provisional reading" : ""}{stress.personal_hy === true ? " · personal HY" : ""}
      </summary>
      <div className="space-y-3 border-t border-[var(--border-subtle)] px-3 py-3">
        <dl className="grid gap-3 sm:grid-cols-3">
          {rows.map(({ key, label, fallback, suffix = "" }) => {
            const item = components?.[key];
            const value = item?.status === "restricted" ? null : item?.value ?? fallback;
            const observed = item?.observed_at;
            const dateState = sourceDateStatus(observed, date);
            const source = item?.source ?? (key === "vix" ? stress.vix_source as string | undefined : undefined);
            return (
              <div key={key}>
                <dt className="text-[var(--fg-faint)]">{label}</dt>
                <dd className="mt-1 font-mono text-sm text-[var(--fg)]">{typeof value === "number" && Number.isFinite(value) ? `${value.toFixed(2)}${suffix}` : "Unavailable"}</dd>
                <dd className="mt-1 break-words leading-relaxed text-[var(--fg-muted)]">
                  {item?.status === "restricted" ? "Source link only in the public app" : item?.status?.replace(/_/g, " ") ?? "Source quality not recorded"}
                  {observed ? ` · ${observed}` : " · date unknown"}
                  {dateState.state === "older" && dateState.days != null ? ` · ${dateState.days}d before session` : ""}
                  {item?.cache_used ? " · last saved observation" : ""}
                </dd>
                {source && <dd className="mt-1 break-words text-[var(--fg-faint)]">{source.replace(/_/g, " ")}</dd>}
                {key === "hy_spread" && <dd className="mt-1"><a href="https://fred.stlouisfed.org/series/BAMLH0A0HYM2" target="_blank" rel="noreferrer" className="inline-flex min-h-9 items-center text-[var(--accent-strong)] underline">Open FRED source</a></dd>}
              </div>
            );
          })}
        </dl>
        <p className="leading-relaxed text-[var(--fg-muted)]">Missing or dated inputs cannot establish a complete calm reading. A volatility estimate is identified by its source; it is not a quoted VIX observation.</p>
        <PersonalHyEditor asOf={date.slice(0, 10)} />
      </div>
    </details>
  );
}
