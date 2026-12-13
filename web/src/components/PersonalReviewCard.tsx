"use client";

import { useState } from "react";
import { Check, Save } from "lucide-react";
import { REVIEW_LABELS, REVIEW_STATUSES, type ReviewStatus } from "@/lib/personalReview";
import { usePersonalReviews } from "@/lib/usePersonalReviews";
import { usePersistentState } from "@/lib/usePersistentState";
import { Card, CardHeader } from "./ui/Card";
import { cn } from "@/lib/ui";

/** Keyed by ticker by its caller so unsaved notes cannot follow navigation. */
export function PersonalReviewCard({ ticker, date }: { ticker: string; date: string }) {
  const { reviews, saveReview } = usePersonalReviews();
  const saved = reviews.find((r) => r.ticker === ticker.toUpperCase());
  const [draft, setDraft] = usePersistentState<{ status: ReviewStatus | null; note: string } | null>(`scout:review-draft:${ticker.toUpperCase()}`, null);
  const [message, setMessage] = useState("");
  const status = draft ? draft.status : saved?.status ?? null;
  const note = draft ? draft.note : saved?.note ?? "";
  const dirty = draft !== null;
  const save = () => {
    try {
      saveReview({ ticker, status, note, runId: date });
      setDraft(null);
      setMessage("Review saved in this browser.");
    } catch {
      setMessage("Could not save. Browser storage may be unavailable or full. Export a backup before clearing data.");
    }
  };
  return (
    <Card>
      <CardHeader title="My review" />
      <div className="space-y-3 p-4 text-xs">
        <p className="text-[var(--fg-muted)]">Your decision is separate from the scan. Opening this chart does not mark it reviewed.</p>
        <div className="grid gap-1.5" role="group" aria-label="My setup decision">
          {REVIEW_STATUSES.map((value) => (
            <button key={value} type="button" aria-pressed={status === value} onClick={() => { setDraft({ status: value, note }); setMessage(""); }}
              className={cn("min-h-10 rounded border px-3 text-left", status === value ? "border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent-strong)]" : "border-[var(--border)] text-[var(--fg-muted)]")}>
              {status === value ? <Check className="mr-1 inline h-3.5 w-3.5" /> : null}{REVIEW_LABELS[value]}
            </button>
          ))}
        </div>
        <label className="block text-[var(--fg-muted)]" htmlFor="personal-review-note">Thesis, confirmation needed, or reason to pass</label>
        <textarea id="personal-review-note" maxLength={10000} rows={4} value={note} onChange={(e) => { setDraft({ status, note: e.target.value }); setMessage(""); }}
          placeholder="What would prove or invalidate this setup?" className="w-full resize-y rounded border border-[var(--border)] bg-[var(--surface-2)] p-2 text-[var(--fg)]" />
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={save} disabled={!dirty} className="inline-flex min-h-10 items-center gap-1.5 rounded bg-[var(--accent)] px-3 font-medium text-[var(--accent-fg,#fff)] disabled:opacity-40"><Save className="h-3.5 w-3.5" />Save review</button>
          {dirty ? <button type="button" className="min-h-10 px-2 text-[var(--fg-muted)]" onClick={() => { setDraft(null); setMessage(""); }}>Discard edits</button> : null}
        </div>
        {saved ? <p className="text-[var(--fg-faint)]">Last saved for {saved.runId} · {new Date(saved.savedAt).toLocaleDateString()}</p> : null}
        <p role="status" className="text-[var(--fg-muted)]">{message || (dirty ? "Draft kept in this browser. Save review to record your decision." : "Saved only on this device. Back up from Watchlist.")}</p>
      </div>
    </Card>
  );
}
