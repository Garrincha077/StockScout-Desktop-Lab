"use client";

import { useState } from "react";
import { Trash2, Check, Pencil, Plus } from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import type { NamedWatchlist } from "@/lib/namedWatchlists";

/**
 * Manage named watchlists: create, rename, delete and pick the active list.
 * Mirrors ScreensManager.tsx. Pure presentational — all state lives in the
 * useNamedWatchlists() store passed in via callbacks.
 */
export function WatchlistsManager({
  open,
  onClose,
  lists,
  activeId,
  onCreate,
  onRename,
  onDelete,
  onSetActive,
}: {
  open: boolean;
  onClose: () => void;
  lists: NamedWatchlist[];
  activeId: string | null;
  onCreate: (name: string) => void;
  onRename: (id: string, name: string) => void;
  onDelete: (id: string) => void;
  onSetActive: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");

  const create = () => {
    const trimmed = name.trim();
    if (!trimmed) return;
    onCreate(trimmed);
    setName("");
  };

  const startEdit = (l: NamedWatchlist) => {
    setEditingId(l.id);
    setEditName(l.name);
  };

  const commitEdit = () => {
    if (editingId && editName.trim()) onRename(editingId, editName.trim());
    setEditingId(null);
    setEditName("");
  };

  return (
    <Modal open={open} onClose={onClose} title="Watchlists" width="md">
      {/* Create new list */}
      <div className="mb-4 flex items-center gap-2">
        <input
          type="text"
          value={name}
          placeholder="New watchlist name…"
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && create()}
          className="h-9 flex-1 rounded border border-[var(--border)] bg-[var(--surface-2)] px-3 text-[13px] text-[var(--fg)]"
        />
        <button
          type="button"
          onClick={create}
          disabled={!name.trim()}
          className="inline-flex h-9 items-center gap-1.5 rounded bg-[var(--accent)] px-3 text-[13px] font-semibold text-[var(--accent-fg,#fff)] disabled:opacity-40"
        >
          <Plus className="h-4 w-4" /> New
        </button>
      </div>

      {/* Existing lists */}
      {lists.length === 0 ? (
        <p className="py-6 text-center text-[13px] text-[var(--fg-muted)]">No watchlists yet.</p>
      ) : (
        <ul className="space-y-1">
          {lists.map((l) => {
            const active = l.id === activeId;
            return (
              <li
                key={l.id}
                className="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2"
              >
                {editingId === l.id ? (
                  <input
                    type="text"
                    value={editName}
                    autoFocus
                    onChange={(e) => setEditName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") commitEdit();
                      if (e.key === "Escape") setEditingId(null);
                    }}
                    onBlur={commitEdit}
                    className="h-7 flex-1 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 text-[13px] text-[var(--fg)]"
                  />
                ) : (
                  <button
                    type="button"
                    onClick={() => onSetActive(l.id)}
                    className="flex flex-1 items-center gap-2 truncate text-left text-[13px] text-[var(--fg)]"
                  >
                    {active && <Check className="h-3.5 w-3.5 text-[var(--green)]" />}
                    <span className={active ? "font-semibold" : ""}>{l.name}</span>
                  </button>
                )}
                <span className="text-[11px] text-[var(--fg-faint)] tnum">{l.tickers.length}</span>
                <button
                  type="button"
                  title="Rename"
                  onClick={() => startEdit(l)}
                  className="rounded p-1 text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--fg)]"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  title="Delete watchlist"
                  onClick={() => { if (window.confirm(`Delete watchlist "${l.name}" and its ${l.tickers.length} saved tickers from this browser?`)) onDelete(l.id); }}
                  className="rounded p-1 text-[var(--fg-faint)] hover:bg-[var(--surface-3)] hover:text-[var(--red)]"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}
