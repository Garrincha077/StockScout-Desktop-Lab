"use client";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { usePersistentState } from "./usePersistentState";
import { fundamentalScores, PRIVATE_ACCESS_KEY, type FundamentalIndex } from "./fundamentalScores";
import { PRIVATE_VALUE_KEY, validValueInputs, ryanValueScore, type ValueInputs } from "./privateFundamentals";

export const FUNDAMENTAL_SOURCE_KEY = "scout:fundamentals:source:v1";
const empty: ValueInputs = { version: 1, rows: [] };
function keyIdentity(value: string) { let n = 2166136261; for (const ch of value) n = Math.imul(n ^ ch.charCodeAt(0), 16777619); return (n >>> 0).toString(16); }
export function usePrivateFundamentals() {
  const [key, setKey] = usePersistentState(PRIVATE_ACCESS_KEY, "");
  const [source, setSource] = usePersistentState<"automatic" | "manual">(FUNDAMENTAL_SOURCE_KEY, "automatic");
  const query = useQuery({
    queryKey: ["private-fundamentals", keyIdentity(key)],
    enabled: !!key && source === "automatic", retry: false, staleTime: 300_000, gcTime: 0,
    refetchInterval: 300_000, refetchIntervalInBackground: false,
    queryFn: async (): Promise<FundamentalIndex> => {
      const response = await fetch("/api/private/fundamentals", { headers: { Authorization: `Bearer ${key}` }, cache: "no-store" });
      if (!response.ok) throw new Error(response.status === 401 ? "Private access key not accepted." : "Private financial data is not available for this snapshot yet.");
      const data = await response.json();
      if (data.schemaVersion !== "stockscout-fundamentals/v2" || !Array.isArray(data.rows)) throw new Error("Unsupported private data version.");
      return data;
    },
  });
  return { ...query, key, setKey, source, setSource };
}
export function useFundamentalMap(session: string) {
  const query = usePrivateFundamentals();
  const [raw] = usePersistentState<ValueInputs>(PRIVATE_VALUE_KEY, empty);
  const validityNow = Math.max(query.dataUpdatedAt, query.errorUpdatedAt);
  const map = useMemo(() => {
    const result = new Map<string, { growth: number | null; value: number | null }>();
    if (query.source === "manual") {
      for (const r of validValueInputs(raw) ? raw.rows : []) result.set(r.ticker, { growth: null, value: ryanValueScore(r, session.slice(0, 10)).score });
    } else if (query.key) {
      for (const r of query.data?.rows ?? []) {
        const scores = fundamentalScores(r, session, query.data!.sessionDate, validityNow);
        result.set(r.ticker, { growth: scores.growth.score, value: scores.value.score });
      }
    }
    return result;
  }, [raw, query.data, validityNow, query.source, query.key, session]);
  return { map, available: query.source === "manual" || !!query.key, error: query.error, source: query.source };
}
