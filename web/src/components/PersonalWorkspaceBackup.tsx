"use client";

import { useState } from "react";
import { Download, Upload } from "lucide-react";
import { createWorkspaceBackup, parseWorkspaceBackup, replacePersonalWorkspace, summarizeWorkspace, type WorkspaceBackup } from "@/lib/personalWorkspace";
import { Modal } from "./ui/Modal";

export function PersonalWorkspaceBackup() {
  const [incoming, setIncoming] = useState<WorkspaceBackup | null>(null);
  const [message, setMessage] = useState("");
  const [savedBackup, setSavedBackup] = useState(false);
  const exportBackup = () => {
    try {
      const backup = createWorkspaceBackup(window.localStorage);
      const url = URL.createObjectURL(new Blob([JSON.stringify(backup, null, 2)], { type: "application/json" }));
      const link = document.createElement("a"); link.href = url; link.download = `stockscout-personal-${backup.exportedAt.slice(0, 10)}.json`; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSavedBackup(true); setMessage("Backup downloaded. It contains your personal notes and settings; keep it private.");
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not create backup."); }
  };
  const summary = incoming ? summarizeWorkspace(incoming) : null;
  return (
    <div className="space-y-2 px-4 pb-3 sm:px-6">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <button type="button" onClick={exportBackup} className="inline-flex min-h-10 items-center gap-1.5 rounded border border-[var(--border)] px-3"><Download className="h-3.5 w-3.5" />Back up personal workspace</button>
        <label className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded border border-[var(--border)] px-3"><Upload className="h-3.5 w-3.5" />Restore backup<input type="file" accept=".json,application/json" className="sr-only" onChange={async (e) => {
          const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
          try { if (file.size > 10000000) throw new Error("Backup exceeds 10 MB."); setIncoming(parseWorkspaceBackup(await file.text())); setSavedBackup(false); setMessage(""); }
          catch (error) { setIncoming(null); setMessage(error instanceof Error ? error.message : "Could not read backup."); }
        }} /></label>
        <span className="text-[var(--fg-faint)]">Move watchlists, notes, drawings, screens and preferences between devices.</span>
      </div>
      {message ? <p role="status" className="text-xs text-[var(--fg-muted)]">{message}</p> : null}
      <Modal open={incoming !== null} onClose={() => setIncoming(null)} title="Preview personal workspace restore" width="md">
        {incoming && summary ? <div className="space-y-4 text-sm">
          <p>Backup from {new Date(incoming.exportedAt).toLocaleString()}.</p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
            {Object.entries(summary).map(([name, count]) => <div key={name} className="flex justify-between gap-2"><dt>{name === "hyReadings" ? "Personal HY readings" : name === "privateFundamentals" ? "Private fundamental tickers" : name}</dt><dd className="font-mono">{count}</dd></div>)}
          </dl>
          <p className="text-[var(--fg-muted)]">Replacing will overwrite personal data and preferences in this browser. Nothing is uploaded to the server. Download the current workspace first if you want to keep it.</p>
          <div className="flex flex-wrap gap-2"><button type="button" onClick={exportBackup} className="min-h-10 rounded border border-[var(--border)] px-3">{savedBackup ? "Current backup downloaded" : "Back up current workspace"}</button><button type="button" className="min-h-10 rounded bg-[var(--accent)] px-3 text-[var(--accent-fg,#fff)]" onClick={() => {
            try { replacePersonalWorkspace(window.localStorage, incoming); window.location.reload(); }
            catch (error) { setMessage(error instanceof Error ? error.message : "Could not restore backup."); setIncoming(null); }
          }}>Replace this browser&apos;s workspace</button><button type="button" className="min-h-10 px-2" onClick={() => setIncoming(null)}>Cancel</button></div>
        </div> : null}
      </Modal>
    </div>
  );
}
