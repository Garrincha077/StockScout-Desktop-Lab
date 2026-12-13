"use client";

import { useState } from "react";
import { Trash2, FolderOpen, Save } from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import type { SavedScreen } from "@/lib/screener/savedScreens";

/**
 * Saved-screens manager: load, save-as, and delete persisted screens
 * (filter + visible columns). Full CRUD in one modal.
 */
export function ScreensManager({
  open,
  onClose,
  screens,
  onLoad,
  onDelete,
  onSaveAs,
}: {
  open: boolean;
  onClose: () => void;
  screens: SavedScreen[];
  onLoad: (id: string) => void;
  onDelete: (id: string) => void;
  onSaveAs: (name: string) => void;
}) {
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");

  const save = () => {
    const trimmed = name.trim();
    if (!trimmed) return;
    try { onSaveAs(trimmed); setName(""); setMessage("Screen saved in this browser."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not save the screen."); }
  };

  return (
    <Modal open={open} onClose={onClose} title="Saved screens" width="md">
      {/* Save current as new */}
      <div className="mb-4 flex items-center gap-2">
        <input
          type="text"
          value={name}
          aria-label="Saved screen name"
          placeholder="Save current filter + columns as…"
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
          className="h-11 min-w-0 flex-1 rounded border border-[var(--border)] bg-[var(--surface-2)] px-3 text-[13px] text-[var(--fg)]"
        />
        <button
          type="button"
          onClick={save}
          disabled={!name.trim()}
          className="inline-flex h-11 items-center gap-1.5 rounded bg-[var(--accent)] px-3 text-[13px] font-semibold text-[var(--accent-fg,#fff)] disabled:opacity-40"
        >
          <Save className="h-4 w-4" /> Save
        </button>
      </div>
      {message && <p role="status" className="mb-3 text-xs text-[var(--fg-muted)]">{message}</p>}

      {/* Existing screens */}
      {screens.length === 0 ? (
        <p className="py-6 text-center text-[13px] text-[var(--fg-muted)]">No saved screens yet.</p>
      ) : (
        <ul className="space-y-1">
          {screens.map((s) => (
            <li
              key={s.id}
              className="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2"
            >
              <span className="flex-1 truncate text-[13px] text-[var(--fg)]">{s.name}</span>
              {s.builtin && (
                <span className="rounded border border-[var(--accent)]/40 bg-[var(--accent-bg)] px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-[var(--accent-strong)]">
                  Built-in
                </span>
              )}
              <span className="text-[11px] text-[var(--fg-faint)] tnum">{s.columns.length} cols</span>
              <button
                type="button"
                onClick={() => {
                  onLoad(s.id);
                  onClose();
                }}
                className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-2 py-1 text-[12px] text-[var(--fg-muted)] hover:border-[var(--border-strong)] hover:text-[var(--fg)]"
              >
                <FolderOpen className="h-3.5 w-3.5" /> Load
              </button>
              {!s.builtin && (
                <button
                  type="button"
                  title="Delete screen"
                  onClick={() => { try { onDelete(s.id); setMessage("Screen removed."); } catch (error) { setMessage(error instanceof Error ? error.message : "Could not remove the screen."); } }}
                  aria-label={`Delete ${s.name}`}
                  className="grid h-11 w-11 shrink-0 place-items-center rounded text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)]"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
