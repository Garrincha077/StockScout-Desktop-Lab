"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { Bell, Plus, Search, Trash2, Pencil } from "lucide-react";
import { useAlerts, type AlertKind, type PriceAlert, type AlertsStore } from "@/lib/alerts";
import { api } from "@/lib/api";
import { checkBrowserConditions, LAST_CHECK_KEY, CONDITION_STATUS_EVENT, readBrowserConditionError, reportBrowserConditionError, validLastCheck } from "@/lib/browserConditionChecks";
import { usePersistentState } from "@/lib/usePersistentState";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { validTicker } from "@/lib/personalReview";
import { cn } from "@/lib/ui";
import { Card } from "./ui/Card";
import { TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { Modal } from "./ui/Modal";

type ConditionRow = { kind: AlertKind; id?: string; name: string; enabled: boolean; ticker?: string; detail: string; raw: AlertsStore[AlertKind][number] };
function conditionRows(store: AlertsStore | undefined): ConditionRow[] {
  if (!store) return [];
  return [
    ...store.price.map((a) => ({ kind: "price" as const, id: a.id, name: a.name || a.ticker, enabled: a.enabled, ticker: a.ticker, detail: `${a.operator.replace(/_/g, " ")} ${a.price.toFixed(2)}`, raw: a })),
    ...store.screen.map((a) => ({ kind: "screen" as const, id: a.id, name: a.name, enabled: a.enabled, detail: "Saved screen conditions", raw: a })),
    ...store.drawing.map((a) => ({ kind: "drawing" as const, id: a.id, name: a.name || `${a.ticker} drawing`, enabled: a.enabled, ticker: a.ticker, detail: `${a.operator.replace(/_/g, " ")} · saved drawing`, raw: a })),
    ...store.watchlist.map((a) => ({ kind: "watchlist" as const, id: a.id, name: a.name || "Watchlist condition", enabled: a.enabled, detail: "Saved filter within watchlist", raw: a })),
  ].sort((a, b) => Number(b.enabled) - Number(a.enabled) || a.name.localeCompare(b.name));
}

export function AlertsView({ date }: { date: string }) {
  const returnHref = useCurrentReturnHref();
  const qc = useQueryClient();
  const { store, events, isLoading, error, savePrice, saveScreen, saveDrawing, saveWatchlist, remove } = useAlerts();
  const [tab, setTab] = useState<"conditions" | "matches">("conditions");
  const [query, setQuery] = useState("");
  const [storedLastCheck] = usePersistentState<unknown>(LAST_CHECK_KEY, null);
  const lastCheck = validLastCheck(storedLastCheck) ? storedLastCheck : null;
  const checks = lastCheck?.session === date.slice(0,10) ? lastCheck.checks : [];
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState("");
  const [checkError, setCheckError] = useState<string | null>(null);
  useEffect(() => {
    const syncError = () => setCheckError(readBrowserConditionError());
    syncError();
    window.addEventListener(CONDITION_STATUS_EVENT, syncError);
    window.addEventListener("storage", syncError);
    return () => { window.removeEventListener(CONDITION_STATUS_EVENT, syncError); window.removeEventListener("storage", syncError); };
  }, []);
  const [editor, setEditor] = useState<PriceAlert | null>(null);
  const rows = conditionRows(store);
  const enabled = rows.filter((r) => r.enabled);
  const q = query.trim().toLowerCase();
  const filtered = rows.filter((r) => `${r.name} ${r.ticker ?? ""} ${r.detail} ${r.kind}`.toLowerCase().includes(q));
  const filteredEvents = events.filter((e) => `${e.name} ${e.ticker ?? ""} ${e.kind}`.toLowerCase().includes(q));

  const toggle = async (row: ConditionRow) => {
    setMessage("");
    try {
      if (row.kind === "price") await savePrice({ ...row.raw, enabled: !row.enabled } as AlertsStore["price"][number]);
      else if (row.kind === "screen") await saveScreen({ ...row.raw, enabled: !row.enabled } as AlertsStore["screen"][number]);
      else if (row.kind === "drawing") await saveDrawing({ ...row.raw, enabled: !row.enabled } as AlertsStore["drawing"][number]);
      else await saveWatchlist({ ...row.raw, enabled: !row.enabled } as AlertsStore["watchlist"][number]);

    } catch { setMessage("Could not save condition. Browser storage may be unavailable or full."); }
  };

  const checkSnapshot = async () => {
    if (!store) return;
    setChecking(true); setMessage("");
    try {
      const health = await api.health();
      const result = await checkBrowserConditions(date, health.snapshotId ?? health.exportedAt ?? date, true);
      reportBrowserConditionError(null);
      await qc.invalidateQueries({ queryKey: ["alert-events"] });
      setMessage(result ? `Checked ${result.session}: ${result.checks.filter(c => c.status === "matched").length} matches, ${result.checks.filter(c => c.status === "unavailable").length} unavailable.` : "No enabled rules, or rules changed during this check.");
    } catch { setMessage("Check could not finish or save. Rules are preserved; check data and browser storage, then retry."); }
    finally { setChecking(false); }
  };

  return (
    <div className="flex h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))] flex-col">
      <div className="space-y-3 px-4 pb-3 pt-4 sm:px-6">
        <div className="flex flex-wrap items-center gap-2"><Bell className="h-5 w-5 text-[var(--accent-strong)]" /><h1 className="text-[15px] font-semibold">Alerts · personal conditions</h1><span className="text-xs text-[var(--fg-faint)]">{enabled.length} enabled · {rows.length} saved</span></div>
        <p className="text-xs leading-relaxed text-[var(--fg-muted)]">Conditions are checked automatically when you open this app, change a rule, or a new daily snapshot becomes available. Checks run while the app is open; rules and matches stay in this browser.</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setEditor({ ticker: "", price: 0, operator: "crossing_up", enabled: true })} className="inline-flex min-h-11 items-center gap-1.5 rounded border border-[var(--border)] px-3 text-xs"><Plus className="h-3.5 w-3.5" />New price condition</button>
          <button type="button" onClick={checkSnapshot} disabled={checking || !enabled.length} className="min-h-11 rounded bg-[var(--accent)] px-3 text-xs font-medium text-[var(--accent-fg,#fff)] disabled:opacity-40">{checking ? "Checking…" : "Check this snapshot"}</button>
          <div className="inline-flex rounded border border-[var(--border)] p-0.5">{(["conditions", "matches"] as const).map((id) => <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)} className={cn("min-h-11 rounded px-3 text-xs", tab === id ? "bg-[var(--surface-3)] text-[var(--fg)]" : "text-[var(--fg-muted)]")}>{id === "conditions" ? "Conditions" : `Recorded matches (${events.length})`}</button>)}</div>
        </div>
        <label className="flex min-h-11 w-full items-center gap-2 rounded border border-[var(--border)] bg-[var(--surface-1)] px-2"><Search className="h-4 w-4 text-[var(--fg-faint)]" /><input aria-label="Filter personal conditions" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find ticker or condition" className="min-w-0 flex-1 bg-transparent text-xs outline-none" /></label>
        {lastCheck && <p className="text-xs text-[var(--fg-muted)]">Last check: {lastCheck.session} · {new Date(lastCheck.checkedAt).toLocaleString()} · {lastCheck.checks.filter(c => c.status === "matched").length} matches · {lastCheck.checks.filter(c => c.status === "unavailable").length} unavailable</p>}
        {message ? <p role="status" className="text-xs text-[var(--fg-muted)]">{message}</p> : null}
        {checkError ? <p role="alert" className="text-xs text-[var(--yellow)]">{checkError}</p> : null}
      </div>
      <div className="flex-1 space-y-3 overflow-auto px-4 pb-6 sm:px-6">
        {isLoading ? <TableSkeleton rows={4} cols={3} /> : error ? <ErrorState message="Could not read browser-local conditions. Browser storage may be unavailable." /> : tab === "conditions" ? filtered.length ? filtered.map((row) => {
          const evidence = row.enabled ? checks.filter((c) => c.id === row.id && c.kind === row.kind) : [];
          return <Card key={`${row.kind}:${row.id}`} className="space-y-2 p-3">
            <div className="flex flex-wrap items-center gap-2"><span className="text-[10px] uppercase text-[var(--fg-faint)]">{row.kind}</span>{row.ticker ? <Link prefetch={false} href={buildDetailHref(date, row.ticker, returnHref)} className="font-mono text-sm font-semibold text-[var(--accent-strong)]">{row.ticker}</Link> : null}<span className="min-w-0 flex-1 break-words text-sm">{row.name}</span></div>
            <p className="text-xs text-[var(--fg-muted)]">{row.detail}</p>
            <div className="flex flex-wrap gap-2"><button type="button" aria-pressed={row.enabled} onClick={() => toggle(row)} className="min-h-11 rounded border border-[var(--border)] px-3 text-xs">{row.enabled ? "Enabled" : "Paused"}</button>{row.kind === "price" ? <button type="button" onClick={() => setEditor(row.raw as PriceAlert)} aria-label={`Edit ${row.name}`} className="min-h-11 rounded border border-[var(--border)] px-3"><Pencil className="h-3.5 w-3.5" /></button> : null}<button type="button" aria-label={`Delete ${row.name}`} className="min-h-11 rounded border border-[var(--border)] px-3 text-[var(--fg-faint)]" onClick={async () => { if (!row.id || !window.confirm(`Delete "${row.name}" from this browser?`)) return; try { await remove(row.kind, row.id);  } catch { setMessage("Could not delete condition."); } }}><Trash2 className="h-3.5 w-3.5" /></button></div>
            {evidence.length ? <div className="space-y-1 border-t border-[var(--border)] pt-2">{evidence.map((c, i) => <p key={i} className="text-xs" style={{ color: c.status === "matched" ? "var(--green)" : c.status === "unavailable" ? "var(--yellow)" : "var(--fg-muted)" }}>{c.status === "matched" ? "Matched" : c.status === "not_met" ? "Not met" : "Unavailable"}{c.ticker ? ` · ${c.ticker}` : ""} · {c.date}<span className="mt-1 block text-[var(--fg-faint)]">{c.explanation}</span></p>)}</div> : null}
          </Card>;
        }) : <EmptyState title={query ? "No matching conditions" : "No personal conditions yet"} hint="Add a price condition here, save a suggested condition on a ticker, or save a screen rule in Screener." icon={Bell} /> : filteredEvents.length ? filteredEvents.map((event, i) => <Card key={`${event.alert_id}:${event.date}:${event.ticker}:${i}`} className="space-y-1 p-3"><div className="flex flex-wrap items-center gap-2"><span className="text-xs text-[var(--fg-faint)]">{event.date}</span>{event.ticker ? <Link prefetch={false} href={buildDetailHref(date, event.ticker, returnHref)} className="font-mono text-sm text-[var(--accent-strong)]">{event.ticker}</Link> : null}<span className="break-words text-sm">{event.name}</span></div><p className="text-xs text-[var(--fg-muted)]">Matched during a snapshot check{event.close != null ? ` · close ${event.close.toFixed(2)}` : ""}{event.level != null ? ` · level ${event.level.toFixed(2)}` : ""}. Recorded {event.fired_at ? new Date(event.fired_at).toLocaleString() : "in this browser"}.</p></Card>) : <EmptyState title="No recorded matches" hint="Use Check this snapshot to evaluate saved conditions. Repeating a check does not duplicate the same ticker / session." icon={Bell} />}
      </div>
      <PriceConditionEditor key={editor ? editor.id ?? "new" : "closed"} condition={editor} onClose={() => setEditor(null)} onSave={async (condition) => { await savePrice(condition); setEditor(null);  setMessage("Condition saved. Automatic checking will evaluate the latest snapshot."); }} />
    </div>
  );
}

function PriceConditionEditor({ condition, onClose, onSave }: { condition: PriceAlert | null; onClose: () => void; onSave: (condition: PriceAlert) => Promise<void> }) {
  const [draft, setDraft] = useState<PriceAlert | null>(null);
  const [level, setLevel] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const current = draft ?? condition;
  const update = (patch: Partial<PriceAlert>) => { if (current) setDraft({ ...current, ...patch }); };
  return <Modal open={condition !== null} onClose={onClose} title={condition?.id ? "Edit personal price condition" : "New personal price condition"} width="sm">{current ? <form className="space-y-3 text-xs" onSubmit={async (e) => {
    e.preventDefault(); const ticker = current.ticker.trim().toUpperCase(); const raw = level ?? (current.price ? String(current.price) : ""); const price = raw.trim() ? Number(raw.replace(",", ".")) : NaN;
    if (!validTicker(ticker) || !Number.isFinite(price) || price <= 0) { setError("Use a valid ticker and a positive price level."); return; }
    setSaving(true); try { await onSave({ ...current, ticker, price }); setDraft(null); setLevel(null); setError(""); } catch { setError("Could not save condition. Browser storage may be unavailable or full."); } finally { setSaving(false); }
  }}><label className="block">Ticker<input autoComplete="off" autoCapitalize="characters" value={current.ticker} onChange={(e) => update({ ticker: e.target.value.toUpperCase() })} className="mt-1 min-h-11 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label><label className="block">Level<input inputMode="decimal" value={level ?? (current.price ? String(current.price) : "")} onChange={(e) => setLevel(e.target.value)} className="mt-1 min-h-11 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label><label className="block">Condition<select aria-label="Condition" value={current.operator} onChange={(e) => update({ operator: e.target.value as PriceAlert["operator"] })} className="mt-1 min-h-11 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2"><option value="crossing_up">Close crosses above</option><option value="crossing_down">Close crosses below</option><option value="greater_than">Close above</option><option value="less_than">Close below</option><option value="touch">Daily range touches level</option></select></label><label className="block">Name (optional)<input value={current.name ?? ""} maxLength={500} onChange={(e) => update({ name: e.target.value })} className="mt-1 min-h-11 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2" /></label><p className="text-[var(--fg-muted)]">Uses completed daily bars for the selected session. It does not watch intraday prices or send notifications.</p>{error ? <p role="alert" className="text-[var(--red)]">{error}</p> : null}<button disabled={saving} type="submit" className="min-h-11 rounded bg-[var(--accent)] px-3 text-[var(--accent-fg,#fff)]">{saving ? "Saving…" : "Save personal condition"}</button></form> : null}</Modal>;
}
