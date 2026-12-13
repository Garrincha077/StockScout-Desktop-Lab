"use client";
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { PERSONAL_EVENT } from "@/lib/personalReview";
import { checkBrowserConditions, conditionInputFingerprint, hasEnabledBrowserConditions, CONDITION_INPUT_KEYS, reportBrowserConditionError } from "@/lib/browserConditionChecks";
import { CONDITION_EVENTS_KEY } from "@/lib/localConditions";

export function AutomaticConditionChecks() {
  const qc = useQueryClient();
  useEffect(() => {
    let running = false, disposed = false, pending = false;
    let lastInputs = "";
    const check = async () => {
      if (disposed || document.visibilityState === "hidden") return;
      if (running) { pending = true; return; }
      running = true;
      try {
        lastInputs = conditionInputFingerprint();
        if (!hasEnabledBrowserConditions()) { reportBrowserConditionError(null); return; }
        const health = await api.health();
        if (health.latest && health.readOnly && health.releaseEligible !== false) {
          await checkBrowserConditions(health.latest, health.snapshotId ?? health.exportedAt ?? health.latest);
          if (!disposed) {
            reportBrowserConditionError(null);
            await Promise.all([qc.invalidateQueries({ queryKey: ["alert-events"] }), qc.invalidateQueries({ queryKey: ["alerts"] })]);
          }
        } else throw new Error("A completed, healthy daily snapshot is not available yet.");
      } catch {
        if (!disposed) reportBrowserConditionError("Automatic alert check could not finish. Rules are preserved; check snapshot availability and browser storage, then retry in Alerts.");
      }
      finally { running = false; if (pending && !disposed) { pending = false; void check(); } }
    };
    const personalChanged = () => {
      try {
        const inputs = conditionInputFingerprint();
        if (inputs === lastInputs) return;
        lastInputs = inputs;
        void qc.invalidateQueries({ queryKey: ["alerts"] });
        void check();
      } catch { reportBrowserConditionError("Automatic alert check cannot read browser storage. Rules are preserved."); }
    };
    const storageChanged = (event: StorageEvent) => {
      if (event.key === null || CONDITION_INPUT_KEYS.some(key => key === event.key)) personalChanged();
      else if (event.key === CONDITION_EVENTS_KEY) void qc.invalidateQueries({ queryKey: ["alert-events"] });
    };
    void check();
    const interval = window.setInterval(check, 300_000);
    window.addEventListener("focus", check); window.addEventListener("storage", storageChanged); window.addEventListener(PERSONAL_EVENT, personalChanged); document.addEventListener("visibilitychange", check);
    return () => { disposed = true; clearInterval(interval); window.removeEventListener("focus", check); window.removeEventListener("storage", storageChanged); window.removeEventListener(PERSONAL_EVENT, personalChanged); document.removeEventListener("visibilitychange", check); };
  }, [qc]);
  return null;
}
