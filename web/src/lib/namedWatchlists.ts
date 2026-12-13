"use client";

import { useCallback, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

const KEY = "scout:mobile-preview:watchlists:v1";
const ACTIVE_KEY = "scout:mobile-preview:watchlists:active";
const LEGACY_KEY = "scout.watchlist.v1";

export type WatchlistSection = {
  id: string;
  name: string;
  order?: number;
};

export type WatchlistItem = {
  ticker: string;
  section_id?: string;
  note?: string;
  tags?: string[];
  order?: number;
  added_at?: string;
};

export type NamedWatchlist = {
  id: string;
  name: string;
  tickers: string[];
  sections?: WatchlistSection[];
  items?: WatchlistItem[];
  createdAt?: number;
  created_at?: string;
  updated_at?: string;
};

export type WatchlistsStore = {
  version?: number;
  lists: NamedWatchlist[];
  active_id: string | null;
};

const EMPTY: NamedWatchlist[] = [];

export function newId(): string {
  return `wl_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

export function parseLists(raw: string | null): NamedWatchlist[] {
  if (!raw) return EMPTY;
  try {
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return EMPTY;
    return arr
      .filter((l) => l && typeof l.id === "string" && typeof l.name === "string")
      .map((l) => {
        const items: WatchlistItem[] | undefined = Array.isArray(l.items)
          ? l.items
              .filter((it: unknown) => it && typeof (it as { ticker?: unknown }).ticker === "string")
              .map((it: unknown, i: number) => ({
                ticker: String((it as { ticker: string }).ticker).toUpperCase(),
                section_id: String((it as { section_id?: string }).section_id ?? "default"),
                note: String((it as { note?: string }).note ?? ""),
                tags: Array.isArray((it as { tags?: unknown }).tags) ? (it as { tags: unknown[] }).tags.map(String) : [],
                order: typeof (it as { order?: unknown }).order === "number" ? (it as { order: number }).order : i,
                added_at: typeof (it as { added_at?: unknown }).added_at === "string" ? (it as { added_at: string }).added_at : undefined,
              }))
          : undefined;
        const tickers: string[] = items
          ? items.map((it) => it.ticker)
          : Array.isArray(l.tickers)
            ? Array.from(new Set<string>(l.tickers.map((t: unknown) => String(t).toUpperCase())))
            : [];
        return {
          id: String(l.id),
          name: String(l.name),
          tickers,
          items,
          sections: Array.isArray(l.sections) ? l.sections : undefined,
          createdAt: typeof l.createdAt === "number" ? l.createdAt : undefined,
          created_at: typeof l.created_at === "string" ? l.created_at : undefined,
          updated_at: typeof l.updated_at === "string" ? l.updated_at : undefined,
        };
      });
  } catch {
    return EMPTY;
  }
}

export function parseLegacy(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const arr = JSON.parse(raw);
    return Array.isArray(arr)
      ? Array.from(new Set(arr.map((t) => String(t).toUpperCase())))
      : [];
  } catch {
    return [];
  }
}

export function migrate(lists: NamedWatchlist[], legacyRaw: string | null): NamedWatchlist[] {
  if (lists.length > 0) return lists;
  const legacy = parseLegacy(legacyRaw);
  if (legacy.length === 0) return lists;
  return [{ id: newId(), name: "My Watchlist", tickers: legacy, createdAt: Date.now() }];
}

export function renameList(lists: NamedWatchlist[], id: string, name: string): NamedWatchlist[] {
  const trimmed = name.trim();
  if (!trimmed) return lists;
  return lists.map((l) => (l.id === id ? { ...l, name: trimmed } : l));
}

export function removeList(lists: NamedWatchlist[], id: string): NamedWatchlist[] {
  return lists.filter((l) => l.id !== id);
}

export function toggleTickerIn(lists: NamedWatchlist[], id: string, ticker: string): NamedWatchlist[] {
  const up = ticker.toUpperCase();
  return lists.map((l) => {
    if (l.id !== id) return l;
    const idx = l.tickers.indexOf(up);
    const tickers = idx >= 0 ? l.tickers.filter((t) => t !== up) : [up, ...l.tickers];
    const items = tickers.map((t, i) => l.items?.find((it) => it.ticker === t) ?? { ticker: t, section_id: "default", note: "", tags: [], order: i });
    return { ...l, tickers, items };
  });
}

export function resolveActiveId(lists: NamedWatchlist[], stored: string | null): string | null {
  if (stored && lists.some((l) => l.id === stored)) return stored;
  return lists[0]?.id ?? null;
}

function readLocalStore(): WatchlistsStore {
  if (typeof window === "undefined") return { version: 1, lists: [], active_id: null };
  const lists = parseLists(window.localStorage.getItem(KEY));
  return { version: 1, lists, active_id: resolveActiveId(lists, window.localStorage.getItem(ACTIVE_KEY)) };
}

function writeLocalStore(store: WatchlistsStore): WatchlistsStore {
  window.localStorage.setItem(KEY, JSON.stringify(store.lists));
  const active = resolveActiveId(store.lists, store.active_id);
  if (active) window.localStorage.setItem(ACTIVE_KEY, active);
  else window.localStorage.removeItem(ACTIVE_KEY);
  return { ...store, active_id: active };
}

function updateLocalList(id: string, update: (list: NamedWatchlist) => NamedWatchlist): NamedWatchlist {
  const store = readLocalStore();
  const current = store.lists.find((list) => list.id === id);
  if (!current) throw new Error("Watchlist not found in this browser.");
  const next = { ...update(current), updated_at: new Date().toISOString() };
  writeLocalStore({ ...store, lists: store.lists.map((list) => list.id === id ? next : list) });
  return next;
}

// Preview watchlists stay in this browser; no desktop/server sync is attempted.
export const watchlistsApi = {
  get: async () => readLocalStore(),
  create: async (name: string) => {
    const store = readLocalStore();
    const list: NamedWatchlist = { id: newId(), name, tickers: [], items: [], sections: [{ id: "default", name: "Default", order: 0 }], created_at: new Date().toISOString() };
    writeLocalStore({ ...store, lists: [...store.lists, list], active_id: list.id });
    return list;
  },
  patch: async (id: string, patch: Record<string, unknown>) => {
    const { active, ...fields } = patch;
    const list = updateLocalList(id, current => ({ ...current, ...fields }));
    if (active) writeLocalStore({ ...readLocalStore(), active_id: id });
    return list;
  },
  remove: async (id: string) => {
    const store = readLocalStore();
    writeLocalStore({ ...store, lists: removeList(store.lists, id) });
    return { ok: true };
  },
  addTickers: async (id: string, tickers: string[]) => updateLocalList(id, list => {
    let result = list;
    for (const ticker of tickers) {
      if (!result.tickers.includes(ticker.toUpperCase())) result = toggleTickerIn([result], id, ticker)[0];
    }
    return result;
  }),
  removeTicker: async (id: string, ticker: string) => {
    updateLocalList(id, list => list.tickers.includes(ticker.toUpperCase()) ? toggleTickerIn([list], id, ticker)[0] : list);
    return { ok: true };
  },
  patchItem: async (id: string, ticker: string, patch: Partial<WatchlistItem>) => {
    const upper = ticker.toUpperCase();
    const list = updateLocalList(id, current => ({ ...current, items: (current.items ?? current.tickers.map(t => ({ ticker: t }))).map(item => item.ticker === upper ? { ...item, ...patch, ticker: upper } : item) }));
    const item = list.items?.find(item => item.ticker === upper);
    if (!item) throw new Error("Ticker not found in this watchlist.");
    return item;
  },
  import: async (lists: NamedWatchlist[], active_id: string | null) => writeLocalStore({ version: 1, lists, active_id }),
};

export function useNamedWatchlists() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["watchlists"], queryFn: watchlistsApi.get, retry: false });
  const store = q.data ?? { lists: [], active_id: null };
  const lists = store.lists ?? EMPTY;
  const activeId = resolveActiveId(lists, store.active_id);
  const active = lists.find((l) => l.id === activeId) ?? null;
  const invalidate = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["watchlists"] });
  }, [qc]);

  useEffect(() => {
    if (typeof window === "undefined" || q.isLoading || lists.length > 0) return;
    const named = parseLists(window.localStorage.getItem(KEY));
    const migrated = named.length > 0 ? named : migrate([], window.localStorage.getItem(LEGACY_KEY));
    if (migrated.length > 0) {
      watchlistsApi.import(migrated, window.localStorage.getItem(ACTIVE_KEY)).then(invalidate).catch(() => {});
    }
  }, [invalidate, lists.length, q.isLoading]);

  const create = useCallback(async (name: string): Promise<string> => {
    const r = await watchlistsApi.create(name.trim() || "Untitled");
    invalidate();
    return r.id;
  }, [invalidate]);

  const rename = useCallback(async (id: string, name: string) => {
    await watchlistsApi.patch(id, { name: name.trim() });
    invalidate();
  }, [invalidate]);

  const remove = useCallback(async (id: string) => {
    await watchlistsApi.remove(id);
    invalidate();
  }, [invalidate]);

  const setActive = useCallback(async (id: string) => {
    await watchlistsApi.patch(id, { active: true });
    invalidate();
  }, [invalidate]);

  const ensureActive = useCallback(async () => {
    if (activeId) return activeId;
    return create("My Watchlist");
  }, [activeId, create]);

  const toggleActive = useCallback(async (ticker: string) => {
    const id = await ensureActive();
    const up = ticker.toUpperCase();
    const current = lists.find((l) => l.id === id);
    if (current?.tickers.includes(up)) await watchlistsApi.removeTicker(id, up);
    else await watchlistsApi.addTickers(id, [up]);
    invalidate();
  }, [ensureActive, invalidate, lists]);

  const addTickers = useCallback(async (id: string, tickers: string[]) => {
    await watchlistsApi.addTickers(id, tickers);
    invalidate();
  }, [invalidate]);

  const updateItem = useCallback(async (id: string, ticker: string, patch: Partial<WatchlistItem>) => {
    await watchlistsApi.patchItem(id, ticker, patch);
    invalidate();
  }, [invalidate]);

  return { lists, activeId, active, setActive, create, rename, remove, toggleActive, addTickers, updateItem };
}
