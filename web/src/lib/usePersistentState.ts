"use client";

import { useCallback, useRef, useSyncExternalStore, type Dispatch, type SetStateAction } from "react";

const EVENT = "scout:personal-workspace";
const cache = new Map<string, { raw: string | null; value: unknown }>();

function read<T>(key: string, fallback: T): T {
  let raw: string | null;
  try { raw = window.localStorage.getItem(key); }
  catch { return (cache.get(key)?.value as T | undefined) ?? fallback; }
  const cached = cache.get(key);
  if (cached?.raw === raw) return cached.value as T;
  let value = fallback;
  try { if (raw !== null) value = JSON.parse(raw) as T; } catch { /* Invalid preferences use their default. */ }
  cache.set(key, { raw, value });
  return value;
}

/** SSR uses defaults; hydration reads storage without overwriting saved preferences. */
export function usePersistentState<T>(key: string, initialValue: T): readonly [T, Dispatch<SetStateAction<T>>] {
  const initial = useRef(initialValue);
  const subscribe = useCallback((callback: () => void) => {
    window.addEventListener("storage", callback);
    window.addEventListener(EVENT, callback);
    return () => { window.removeEventListener("storage", callback); window.removeEventListener(EVENT, callback); };
  }, []);
  const getSnapshot = useCallback(() => read(key, initial.current), [key]);
  const getServerSnapshot = useCallback(() => initial.current, []);
  const value = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const setValue: Dispatch<SetStateAction<T>> = useCallback((action: SetStateAction<T>) => {
    const next = typeof action === "function" ? (action as (previous: T) => T)(read(key, initial.current)) : action;
    const raw = JSON.stringify(next);
    let storedRaw: string | null = raw;
    try { window.localStorage.setItem(key, raw); }
    catch {
      // Preserve the in-memory update against the unchanged storage record.
      try { storedRaw = window.localStorage.getItem(key) ?? null; } catch { /* Storage reads can be blocked too. */ }
    }
    cache.set(key, { raw: storedRaw, value: next });
    window.dispatchEvent(new Event(EVENT));
  }, [key]);
  return [value, setValue] as const;
}
