import type { OhlcvBar, TradePlan } from "@/lib/types";
import {
  isStructuralLevelInChartRange,
  tradeReasonLabel,
  triggerStateLabel,
} from "@/lib/tradePlan";
import { fmtPrice } from "@/lib/format";
import { Card, CardHeader } from "./ui/Card";
import { TradeStatusBadge } from "./TradeStatusBadge";

function fmtPct(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? "—" : `${value.toFixed(1)}%`;
}

function fmtAtr(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? "—" : `${value.toFixed(2)} ATR`;
}

function PlanRow({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <span className="text-[var(--fg-faint)]">{label}</span>
      <span className="text-right font-mono text-[var(--fg)]">{children}</span>
    </div>
  );
}

export function TradeReadinessCard({
  tradePlan,
  bars,
}: {
  tradePlan?: TradePlan | null;
  bars: OhlcvBar[];
}) {
  if (!tradePlan) {
    return (
      <Card>
        <CardHeader title="Spremnost za ulaz" />
        <div className="space-y-2 p-4 text-xs">
          <TradeStatusBadge />
          <p className="text-[var(--fg-muted)]">
            Nema pouzdanog trade plana. Legacy trigger i invalidacija nisu dovoljni za sizing.
          </p>
        </div>
      </Card>
    );
  }

  const structuralLevel = tradePlan.structural_invalidation_level;
  const structuralOffChart =
    structuralLevel != null &&
    bars.length > 0 &&
    !isStructuralLevelInChartRange(structuralLevel, bars);
  const tacticalStop =
    tradePlan.status === "entry_ready" ? tradePlan.tactical_stop_level : null;

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex items-center gap-2">
            Spremnost za ulaz
            <TradeStatusBadge tradePlan={tradePlan} />
          </span>
        }
      />
      <div className="space-y-3 p-4 text-xs">
        <div className="grid gap-2">
          <PlanRow label="Stanje triggera">
            {triggerStateLabel(tradePlan.trigger_state)}
          </PlanRow>
          <PlanRow label="Ulazni trigger">
            {fmtPrice(tradePlan.trigger_reference_level)}
          </PlanRow>
          <PlanRow label="Referentni ulaz">
            {fmtPrice(tradePlan.entry_reference_level)}
          </PlanRow>
          <PlanRow label="Strukturna invalidacija">
            <span className="text-[var(--yellow)]">
              {fmtPrice(structuralLevel)} · {fmtPct(tradePlan.entry_risk_pct)}
            </span>
          </PlanRow>
          {structuralOffChart && (
            <div className="rounded border border-[var(--yellow)]/30 bg-[var(--yellow-bg)] px-2 py-1.5 text-[var(--yellow)]">
              Strukturna invalidacija je izvan grafa i nije nacrtana kako ne bi spljoštila cijenu.
            </div>
          )}
          <PlanRow label="Tactical stop">
            {tacticalStop != null ? (
              <span className="text-[var(--red)]">
                {fmtPrice(tacticalStop)} · {fmtPct(tradePlan.tactical_risk_pct)}
              </span>
            ) : (
              <span className="inline-block max-w-48 text-[var(--fg-muted)]">
                Nije definiran — sizing onemogućen
              </span>
            )}
          </PlanRow>
          <PlanRow label="Extension">{fmtAtr(tradePlan.extension_atr)}</PlanRow>
        </div>

        {tradePlan.reason_codes.length > 0 && (
          <ul className="space-y-1 border-t border-[var(--border-subtle)] pt-2 text-[var(--fg-muted)]">
            {tradePlan.reason_codes.map((code) => (
              <li key={code}>· {tradeReasonLabel(code)}</li>
            ))}
          </ul>
        )}
        <p className="text-[10px] text-[var(--fg-faint)]">
          {tradePlan.source} · trade plan v{tradePlan.version}
        </p>
      </div>
    </Card>
  );
}
