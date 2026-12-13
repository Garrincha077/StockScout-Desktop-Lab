import type { CandidateRow, OhlcvBar, TradePlan, TradeStatus, TriggerState } from "./types";

export type TradeStatusTone = "green" | "blue" | "yellow" | "red" | "neutral";

export const TRADE_STATUS_META: Record<
  TradeStatus,
  { label: string; shortLabel: string; tone: TradeStatusTone }
> = {
  entry_ready: {
    label: "Spreman za ulaz",
    shortLabel: "Ulaz spreman",
    tone: "green",
  },
  trigger_pending: {
    label: "Čeka trigger",
    shortLabel: "Čeka trigger",
    tone: "blue",
  },
  wait_for_retest: {
    label: "Čeka retest",
    shortLabel: "Čeka retest",
    tone: "yellow",
  },
  not_tradeable: {
    label: "Nije za ulaz",
    shortLabel: "Nije za ulaz",
    tone: "red",
  },
  insufficient_data: {
    label: "Nema dovoljno podataka",
    shortLabel: "Nema podataka",
    tone: "neutral",
  },
};

const TRIGGER_STATE_LABELS: Record<TriggerState, string> = {
  pending: "ispod triggera",
  fresh: "svježe iznad triggera",
  extended: "previše udaljen od triggera",
  unavailable: "trigger nije dostupan",
};

const REASON_LABELS: Record<string, string> = {
  missing_price: "Trenutačna cijena nije dostupna.",
  invalid_price: "Trenutačna cijena nije valjana.",
  missing_trigger: "Ulazni trigger nije dostupan.",
  invalid_trigger: "Ulazni trigger nije valjan.",
  missing_atr: "ATR nije dostupan pa se extension ne može provjeriti.",
  invalid_atr: "ATR nije valjan pa se extension ne može provjeriti.",
  missing_invalidation: "Strukturna invalidacija nije dostupna.",
  missing_structural_invalidation: "Strukturna invalidacija nije dostupna.",
  invalid_invalidation: "Strukturna invalidacija nije valjana.",
  invalid_structural_invalidation: "Strukturna invalidacija nije valjana.",
  invalid_entry_reference: "Referentna ulazna cijena nije valjana.",
  structural_risk_above_limit: "Rizik do strukturne invalidacije prelazi dopuštenih 10%.",
  entry_risk_above_limit: "Rizik do strukturne invalidacije prelazi dopuštenih 10%.",
  risk_above_10_pct: "Rizik do strukturne invalidacije prelazi dopuštenih 10%.",
  trigger_pending: "Cijena još nije potvrdila ulazni trigger.",
  trigger_not_reached: "Cijena još nije potvrdila ulazni trigger.",
  extended_above_trigger: "Cijena je više od 0,5 ATR iznad triggera; čeka se retest.",
  extension_above_half_atr: "Cijena je više od 0,5 ATR iznad triggera; čeka se retest.",
  fresh_trigger: "Trigger je potvrđen bez prevelikog extensiona.",
  entry_ready: "Trigger, extension i strukturni rizik zadovoljavaju pravila za sizing.",
};

export function tradeStatusLabel(status: TradeStatus, compact = false) {
  const meta = TRADE_STATUS_META[status];
  return compact ? meta.shortLabel : meta.label;
}

export function triggerStateLabel(state: TriggerState) {
  return TRIGGER_STATE_LABELS[state];
}

export function tradeReasonLabel(code: string) {
  return REASON_LABELS[code] ?? `${code.replace(/_/g, " ")}.`;
}

/**
 * The nested plan is the sole authority for readiness decisions.  The flat
 * `trade_status` field is intentionally not consulted here: it only exists
 * for visual filtering and export, and is a server-side projection of this
 * same plan.
 */
export function tradePlanStatus(row: Pick<CandidateRow, "trade_plan">): TradeStatus {
  return row.trade_plan?.status ?? "insufficient_data";
}

export function isEntryReady(row: Pick<CandidateRow, "trade_plan">) {
  return tradePlanStatus(row) === "entry_ready";
}

export type PositionSizingGate =
  | { allowed: true; entryLevel: number; stopLevel: number }
  | { allowed: false; reason: string };

/**
 * The single frontend gate for position sizing. Legacy candidate levels are
 * intentionally not accepted here, so callers cannot accidentally fall back
 * to a clamped headline invalidation or the current price.
 */
export function positionSizingGate(
  tradePlan: TradePlan | null | undefined
): PositionSizingGate {
  if (!tradePlan) {
    return {
      allowed: false,
      reason: "Trade plan nije dostupan — sizing je onemogućen.",
    };
  }
  if (tradePlan.status !== "entry_ready") {
    return {
      allowed: false,
      reason: `${tradeStatusLabel(tradePlan.status)} — sizing je onemogućen.`,
    };
  }

  const entryLevel = tradePlan.entry_reference_level;
  const stopLevel = tradePlan.tactical_stop_level;
  if (entryLevel == null || !Number.isFinite(entryLevel) || entryLevel <= 0) {
    return {
      allowed: false,
      reason: "Referentni ulaz nije valjan — sizing je onemogućen.",
    };
  }
  if (stopLevel == null || !Number.isFinite(stopLevel)) {
    return {
      allowed: false,
      reason: "Tactical stop nije definiran — sizing je onemogućen.",
    };
  }
  if (stopLevel <= 0 || stopLevel >= entryLevel) {
    return {
      allowed: false,
      reason: "Tactical stop nije ispod ulaza — sizing je onemogućen.",
    };
  }
  return { allowed: true, entryLevel, stopLevel };
}

export type RiskRewardResult = {
  riskDollars: number;
  stopDistance: number;
  shares: number;
  positionValue: number;
  target2R: number;
  target3R: number;
  profit2R: number;
  profit3R: number;
  pctOfAccount: number;
};

export function calculateRiskReward(
  accountSize: number,
  riskPct: number,
  tradePlan: TradePlan | null | undefined
): RiskRewardResult | null {
  const gate = positionSizingGate(tradePlan);
  if (
    !gate.allowed ||
    !Number.isFinite(accountSize) ||
    !Number.isFinite(riskPct) ||
    accountSize <= 0 ||
    riskPct <= 0
  ) {
    return null;
  }

  const riskDollars = accountSize * (riskPct / 100);
  const stopDistance = gate.entryLevel - gate.stopLevel;
  const shares = Math.floor(riskDollars / stopDistance);
  const positionValue = shares * gate.entryLevel;
  const target2R = gate.entryLevel + stopDistance * 2;
  const target3R = gate.entryLevel + stopDistance * 3;
  return {
    riskDollars,
    stopDistance,
    shares,
    positionValue,
    target2R,
    target3R,
    profit2R: shares * (target2R - gate.entryLevel),
    profit3R: shares * (target3R - gate.entryLevel),
    pctOfAccount: (positionValue / accountSize) * 100,
  };
}

/**
 * Price lines participate in chart autoscaling. A remote structural level can
 * therefore flatten years of candles even though it is useful as text. Draw it
 * only when it is inside the candle high/low range expanded by 10% on each side.
 */
export function isStructuralLevelInChartRange(
  level: number | null | undefined,
  bars: Pick<OhlcvBar, "high" | "low">[],
  margin = 0.1
) {
  if (level == null || !Number.isFinite(level) || bars.length === 0) return false;

  let minLow = Number.POSITIVE_INFINITY;
  let maxHigh = Number.NEGATIVE_INFINITY;
  for (const bar of bars) {
    if (Number.isFinite(bar.low)) minLow = Math.min(minLow, bar.low);
    if (Number.isFinite(bar.high)) maxHigh = Math.max(maxHigh, bar.high);
  }
  if (!Number.isFinite(minLow) || !Number.isFinite(maxHigh) || maxHigh < minLow) {
    return false;
  }

  const span = maxHigh - minLow;
  const padding = span > 0 ? span * margin : Math.abs(maxHigh) * margin;
  return level >= minLow - padding && level <= maxHigh + padding;
}
