"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import type { StageMethod } from "@/lib/types";
import styles from "./StageBreadthOverview.module.css";

const methods = { stockscout: "StockScout", ma1040: "Deepvue replika", blend: "50/50" } as const;
export function useStageMethod() {
  const path = usePathname();
  const params = useSearchParams();
  const [saved, save] = usePersistentState<StageMethod>("scout:stage-method:v1", "stockscout");
  const choice = params.get("method") ?? saved;
  const method: StageMethod = choice === "ma1040" || choice === "blend" ? choice : "stockscout";
  function select(next: StageMethod) {
    const query = new URLSearchParams(params);
    query.set("method", next);
    window.history.replaceState(null, "", path + "?" + query);
    save(next);
  }
  return { method, select };
}

export function StageMethodControl({ method, select }: { method: StageMethod; select: (method: StageMethod) => void }) {
  return <div className={styles.methodControl} role="group" aria-label="Metoda faza">
    {(Object.keys(methods) as StageMethod[]).map(id =>
      <button type="button" key={id} aria-pressed={method === id} onClick={() => select(id)}>{methods[id]}</button>)}
  </div>;
}
