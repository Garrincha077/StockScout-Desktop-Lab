"use client";

import { useState } from "react";
import { setupLabel, setupTooltip } from "@/lib/format";
import { Badge, actionabilityVariant } from "./Badge";

type SetupEntry = {
  setup_name: string;
  triggered: boolean;
  sub_state: string | null;
  score: number;
  trigger_level: number | null;
  invalidation_level: number | null;
  reasons: string[];
  failed_conditions: string[];
  raw_features?: Record<string, number | string | boolean | null>;
  actionability?: string;
  actionability_reason?: string;
};

export function SetupBreakdownTable({
  setups,
}: {
  setups: Record<string, SetupEntry>;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);

  // Render in canonical setup order; only include setups that returned
  // something. Sort by score desc within triggered/not-triggered.
  const order = ["glb", "minervini", "tight_breakout", "weinstein", "high_rs", "ema_cross", "guppy", "rwb_squeeze_thrust", "ema_stack_launch", "ma_cluster_volume_breakout", "accumulation_base", "long_base_launch", "crash_base_stage1"];
  const entries = order
    .map((k) => [k, setups[k]] as const)
    .filter(([, v]) => v != null)
    .sort(([, a], [, b]) => {
      if (a.triggered !== b.triggered) return a.triggered ? -1 : 1;
      return (b.score ?? 0) - (a.score ?? 0);
    });

  if (entries.length === 0) {
    return (
      <section>
        <h3 className="text-xs uppercase tracking-wider text-[var(--fg-muted)] mb-2">
          Setup breakdown
        </h3>
        <p className="text-xs text-[var(--fg-faint)]">No setups returned.</p>
      </section>
    );
  }

  return (
    <section>
      <h3 className="text-xs uppercase tracking-wider text-[var(--fg-muted)] mb-2">
        Setup breakdown
      </h3>
      <div className="space-y-1">
        {entries.map(([key, s]) => (
          <div
            key={key}
            className="border border-[var(--border)] rounded overflow-hidden"
          >
            <button
              onClick={() => setExpanded(expanded === key ? null : key)}
              className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-[var(--bg-elev-2)] transition-colors"
            >
              <span
                className={`inline-block w-1.5 h-1.5 rounded-full ${
                  s.triggered ? "bg-emerald-400" : "bg-[var(--fg-faint)]"
                }`}
              />
              <span className="font-medium text-sm flex-1" title={setupTooltip(key)}>{setupLabel(key)}</span>
              {s.actionability && (
                <Badge variant={actionabilityVariant(s.actionability)}>
                  {s.actionability.replace(/_/g, " ")}
                </Badge>
              )}
              <span className="font-mono text-xs text-[var(--fg-muted)] w-12 text-right">
                {s.score?.toFixed(1) ?? "—"}
              </span>
              <span className="text-[var(--fg-faint)] text-xs ml-1">
                {expanded === key ? "−" : "+"}
              </span>
            </button>
            {expanded === key && (
              <div className="px-3 py-3 border-t border-[var(--border)] bg-[var(--bg)] space-y-2 text-xs">
                <Row label="Sub-state" value={s.sub_state ?? "—"} mono />
                {s.actionability_reason && (
                  <Row label="Reason" value={s.actionability_reason} mono />
                )}
                {s.trigger_level != null && (
                  <Row
                    label="Detektor: ulazni trigger"
                    value={`$${s.trigger_level.toFixed(2)}`}
                    mono
                  />
                )}
                {s.invalidation_level != null && (
                  <Row
                    label="Detektor: strukturna invalidacija"
                    value={`$${s.invalidation_level.toFixed(2)}`}
                    mono
                    color="var(--red)"
                  />
                )}
                {s.reasons.length > 0 && (
                  <div>
                    <div className="text-[10px] uppercase text-[var(--fg-faint)] tracking-wide mb-1">
                      Reasons
                    </div>
                    <ul className="space-y-0.5">
                      {s.reasons.slice(0, 6).map((r, i) => (
                        <li
                          key={i}
                          className="text-[11px] text-[var(--fg-muted)] font-mono"
                        >
                          • {r}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {s.failed_conditions.length > 0 && (
                  <div>
                    <div className="text-[10px] uppercase text-[var(--fg-faint)] tracking-wide mb-1">
                      Failed conditions
                    </div>
                    <ul className="space-y-0.5">
                      {s.failed_conditions.slice(0, 6).map((c, i) => (
                        <li
                          key={i}
                          className="text-[11px] text-rose-400/80 font-mono"
                        >
                          ✗ {c}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {s.raw_features && Object.keys(s.raw_features).length > 0 && (
                  <details className="text-[11px]">
                    <summary className="cursor-pointer text-[var(--fg-faint)] hover:text-[var(--fg-muted)]">
                      raw features
                    </summary>
                    <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 mt-1 font-mono">
                      {Object.entries(s.raw_features).map(([k, v]) => (
                        <div key={k} className="flex justify-between">
                          <span className="text-[var(--fg-faint)]">{k}</span>
                          <span className="text-[var(--fg-muted)]">
                            {v == null ? "—" : String(v)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function Row({
  label,
  value,
  mono,
  color,
}: {
  label: string;
  value: string;
  mono?: boolean;
  color?: string;
}) {
  return (
    <div className="flex justify-between">
      <span className="text-[var(--fg-faint)]">{label}</span>
      <span
        className={mono ? "font-mono" : ""}
        style={{ color }}
      >
        {value}
      </span>
    </div>
  );
}
