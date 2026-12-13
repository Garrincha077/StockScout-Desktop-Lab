"use client";

import { useEffect, useState } from "react";
import type { TradePlan } from "@/lib/types";
import { calculateRiskReward, positionSizingGate } from "@/lib/tradePlan";

const STORAGE_KEY = "scout.rr.account";

function loadSaved(): { accountSize?: string; riskPct?: string } {
  if (typeof window === "undefined") return {};
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

type Props = {
  tradePlan: TradePlan | null | undefined;
};

export function RiskRewardCalculator({ tradePlan }: Props) {
  // Lazy initialise from localStorage (no setState-in-effect).
  const [accountSize, setAccountSize] = useState<string>(() => {
    const v = loadSaved().accountSize;
    return v ? String(v) : "50000";
  });
  const [riskPct, setRiskPct] = useState<string>(() => {
    const v = loadSaved().riskPct;
    return v ? String(v) : "1.0";
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ accountSize, riskPct })
    );
  }, [accountSize, riskPct]);

  const calc = calculateRiskReward(
    parseFloat(accountSize),
    parseFloat(riskPct),
    tradePlan
  );
  const sizingGate = positionSizingGate(tradePlan);

  return (
    <section>
      <h3 className="text-[11px] uppercase tracking-wider text-[var(--fg-muted)] font-semibold mb-2">
        Risk / Reward
      </h3>
      <div className="space-y-2 text-sm">
        {!sizingGate.allowed ? (
          <p className="rounded border border-[var(--border)] bg-[var(--surface-1)] p-2 text-xs text-[var(--fg-muted)]">
            {sizingGate.reason}
          </p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2">
              <label className="flex flex-col gap-1">
                <span className="text-[10px] uppercase text-[var(--fg-faint)] tracking-wide">
                  Account ($)
                </span>
                <input
                  type="number"
                  className="input font-mono"
                  value={accountSize}
                  onChange={(e) => setAccountSize(e.target.value)}
                  min={1000}
                  step={1000}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-[10px] uppercase text-[var(--fg-faint)] tracking-wide">
                  Risk per trade (%)
                </span>
                <input
                  type="number"
                  className="input font-mono"
                  value={riskPct}
                  onChange={(e) => setRiskPct(e.target.value)}
                  min={0.1}
                  max={5}
                  step={0.1}
                />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1 border-t border-[var(--border-subtle)] pt-2 text-[12px] font-mono">
              <Row label="Referentni ulaz" value={`$${sizingGate.entryLevel.toFixed(2)}`} />
              <Row label="Tactical stop" value={`$${sizingGate.stopLevel.toFixed(2)}`} accent="red" />
            </div>
          </>
        )}
        {sizingGate.allowed && calc ? (
          <div className="grid grid-cols-2 gap-x-3 gap-y-1 pt-2 border-t border-[var(--border-subtle)] text-[12px] font-mono">
            <Row label="Shares" value={calc.shares.toLocaleString()} />
            <Row
              label="Position"
              value={`$${Math.round(calc.positionValue).toLocaleString()} (${calc.pctOfAccount.toFixed(1)}%)`}
            />
            <Row
              label="Stop dist."
              value={`$${calc.stopDistance.toFixed(2)}`}
            />
            <Row label="1R" value={`$${Math.round(calc.riskDollars)}`} />
            <Row
              label="Target 2R"
              value={`$${calc.target2R.toFixed(2)}`}
              accent="green"
            />
            <Row
              label="Profit 2R"
              value={`+$${Math.round(calc.profit2R).toLocaleString()}`}
              accent="green"
            />
            <Row
              label="Target 3R"
              value={`$${calc.target3R.toFixed(2)}`}
              accent="green"
            />
            <Row
              label="Profit 3R"
              value={`+$${Math.round(calc.profit3R).toLocaleString()}`}
              accent="green"
            />
          </div>
        ) : sizingGate.allowed ? (
          <p className="text-[var(--fg-faint)] text-xs">
            Provjeri veličinu računa i postotak rizika.
          </p>
        ) : null}
      </div>
    </section>
  );
}

function Row({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: "green" | "red";
}) {
  return (
    <>
      <span className="text-[var(--fg-faint)]">{label}</span>
      <span
        className="text-right"
        style={{
          color:
            accent === "green"
              ? "var(--green)"
              : accent === "red"
                ? "var(--red)"
                : undefined,
        }}
      >
        {value}
      </span>
    </>
  );
}
