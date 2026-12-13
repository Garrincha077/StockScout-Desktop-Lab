"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";

export function ApiStatusBanner() {
  const q = useQuery({
    queryKey: ["api-health"],
    queryFn: api.health,
    refetchInterval: (query) => (query.state.error ? 5000 : 30000),
    retry: false,
  });

  if (!q.error) return null;

  return (
    <div className="border-b border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs text-rose-100">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-rose-300" />
        <span className="font-medium">API disconnected</span>
        <span className="text-rose-100/80">
          Saved snapshot data is currently unavailable. Try refreshing this preview.
        </span>
        <button
          type="button"
          onClick={() => q.refetch()}
          className="ml-auto inline-flex items-center gap-1 rounded border border-rose-300/40 px-2 py-0.5 text-rose-50 hover:bg-rose-300/10"
        >
          <RefreshCw className="h-3 w-3" />
          Retry
        </button>
      </div>
    </div>
  );
}
