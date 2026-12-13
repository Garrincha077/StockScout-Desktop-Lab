"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Database, Smartphone } from "lucide-react";
import { api } from "@/lib/api";
import { runHref } from "@/lib/runs";
import { PrivateFundamentalsImport } from "./PrivateFundamentals";

export function SnapshotInfoView() {
  const query = useQuery({ queryKey: ["api-health"], queryFn: api.health, retry: false });
  const data = query.data;
  const moduleNames: Record<string, string> = { core: "Core scan", etfs: "ETFs & Treasury", swing: "Swing Trade", fundamentals: "Growth & Value", ipo: "IPO reference", publication: "Publication" };
  const statusNames: Record<string, string> = { complete: "Complete", partial: "Partial coverage", pending: "Awaiting enrichment", failed: "Unavailable · core preserved", gated: "Build verified before promotion" };
  return (
    <main className="mx-auto min-h-screen w-full max-w-3xl space-y-6 px-4 py-6 sm:px-6">
      <Link prefetch={false} href={data?.latest ? runHref(data.latest) : "/"} className="inline-flex min-h-11 items-center gap-2 text-sm text-[var(--accent-strong)]">
        <ArrowLeft className="h-4 w-4" /> Back to StockScout
      </Link>
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold"><Database className="h-5 w-5" /> Snapshot info</h1>
        <p className="mt-2 text-sm leading-relaxed text-[var(--fg-muted)]">This app displays completed StockScout scans from its own nightly GitHub workflow. Rankings, filters and charts come from saved market sessions; prices are end-of-day snapshots.</p>
      </div>
      <Link href="/install" prefetch={false} className="flex min-h-12 items-center gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface-1)] p-4 text-sm text-[var(--accent-strong)]"><Smartphone className="h-5 w-5" />Install StockScout on your phone<span className="ml-auto" aria-hidden>→</span></Link>
      <dl className="grid gap-4 rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--surface-1)] p-4 sm:grid-cols-2">
        <div><dt className="text-xs text-[var(--fg-muted)]">Latest saved session</dt><dd className="mt-1 break-words font-mono text-sm">{data?.sourceSession ?? data?.latest ?? (query.isLoading ? "Loading…" : "Unavailable")}</dd></div>
        <div><dt className="text-xs text-[var(--fg-muted)]">Saved reports</dt><dd className="mt-1 text-sm">{data?.runs ?? "—"}</dd></div>
        <div><dt className="text-xs text-[var(--fg-muted)]">Source completeness</dt><dd className="mt-1 text-sm">{data?.sourcePartial === true ? "Partial scan" : data?.sourcePartial === false ? "Completed scan" : "Unverified archived scan"}</dd></div>
        <div><dt className="text-xs text-[var(--fg-muted)]">Release eligibility</dt><dd className="mt-1 text-sm">{data?.releaseEligible === true ? "Eligible snapshot" : data?.releaseEligible === false ? "Research preview · not release eligible" : "Not yet verified"}</dd></div>
        {data?.exportedAt && <div><dt className="text-xs text-[var(--fg-muted)]">Exported</dt><dd className="mt-1 break-words text-sm">{data.exportedAt}</dd></div>}
        {data?.sourceCommit && <div><dt className="text-xs text-[var(--fg-muted)]">Source revision</dt><dd className="mt-1 break-all font-mono text-sm">{data.sourceCommit.slice(0, 12)}</dd></div>}
        <div><dt className="text-xs text-[var(--fg-muted)]">Private financial coverage</dt><dd className="mt-1 text-sm">{data?.fundamentals?.available ? `${data.fundamentals.coverage?.observed ?? 0}/${data.fundamentals.coverage?.universe ?? "—"} observed · refreshed ${data.fundamentals.generatedAt?.slice(0,10) ?? "—"}` : "Not published yet"}</dd></div>
      </dl>
      {data?.workflowStatus && <section className="space-y-3 rounded-[var(--radius-lg)] border border-[var(--border)] p-4">
        <h2 className="text-sm font-semibold">Nightly modules · {data.workflowStatus.sessionDate}</h2>
        <dl className="grid gap-3 sm:grid-cols-2">
          {Object.entries(data.workflowStatus.modules).map(([name, module]) => <div key={name}>
            <dt className="text-xs text-[var(--fg-muted)]">{moduleNames[name] ?? name}</dt>
            <dd className="mt-1 text-sm">{statusNames[module.status] ?? module.status}{typeof module.total === "number" && <> · {module.fresh ?? module.observed ?? 0}/{module.total}</>}</dd>
          </div>)}
        </dl>
        <p className="text-xs leading-relaxed text-[var(--fg-muted)]">The core is published first. Optional data can arrive later; each screen retains its actual source dates. Financial observations remain current references.</p>
      </section>}
      {data?.releasePolicy && <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Release requires at least {data.releasePolicy.minimumScanCoveragePct}% scan coverage and {data.releasePolicy.minimumCandidateFreshPct}% of candidates with completed-session chart data. Remaining stale or missing rows retain their warnings.</p>}
      {query.error && <p role="status" className="text-sm text-[var(--yellow)]">Snapshot details are unavailable. <button type="button" onClick={() => query.refetch()} className="underline">Retry</button></p>}
      <section className="space-y-2 text-sm leading-relaxed">
        <h2 className="font-semibold">Saved in this browser</h2>
        <p className="text-[var(--fg-muted)]">Your watchlists, chart drawings, review notes, saved screens and alert rules stay on this device and browser. They do not sync to the desktop app or another phone. Use the backup controls to carry personal data to another device.</p>
      </section>
      <section className="space-y-2 text-sm leading-relaxed">
        <h2 className="font-semibold">Nightly updates and local rules</h2>
        <p className="text-[var(--fg-muted)]">The independent GitHub workflow starts at 17:15 New York time after a trading session, with a recovery check at 20:15. Results appear after processing and publication. Alert rules are checked automatically against the latest snapshot while the app is open; the manual button checks the selected snapshot.</p>
        <a href="https://github.com/Garrincha077/StockScout-Desktop-Lab/actions" target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center text-[var(--accent-strong)] underline">Open the independent workflow</a>
      </section>
      <PrivateFundamentalsImport />
    </main>
  );
}
