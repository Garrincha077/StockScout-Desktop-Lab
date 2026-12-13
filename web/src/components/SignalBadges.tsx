import { Rocket, BarChart3, TrendingUp, Flame, ShieldAlert, Radar, Layers, Zap, Sparkles, type LucideIcon } from "lucide-react";
import type { CandidateRow } from "@/lib/types";
import { Badge, type Variant } from "./Badge";
import { cn } from "@/lib/ui";
import { METRIC_TOOLTIPS } from "@/lib/format";

export type Signal = {
  key: string;
  label: string;
  variant: Variant;
  icon: LucideIcon;
  title: string;
};

/** Derive presentational signal chips from fields the API already returns.
 *  No screener logic — pure presentation. */
export function computeSignals(row: Partial<CandidateRow>): Signal[] {
  const out: Signal[] = [];
  const d52 = row.distance_to_52w_high_pct;
  const rs = row.rs_rating;
  const udv = row.up_down_vol_ratio_50d;
  const accum = row.accumulation_score;
  const longBase = row.long_base_score;
  const crashBase = row.crash_base_score;
  const rwb = row.rwb_squeeze_score;
  const emaStack = row.ema_stack_launch_score;
  const emaPhase = row.ema_stack_phase ?? "";
  const rwbPhase = row.rwb_squeeze_phase ?? "";
  const longBasePhase = row.long_base_phase ?? "";
  const crashPhase = row.crash_base_phase ?? "";

  if (crashBase != null && (crashBase >= 50 || (row.special_alert_level ?? "").startsWith("tier"))) {
    const variant: Variant = row.special_alert_level === "tier1_trendline_breakout" ? "green" : row.special_alert_level === "tier2_daily_rvol_headsup" ? "yellow" : "accent";
    out.push({
      key: "crash-base",
      label: row.special_alert_level === "tier1_trendline_breakout" ? "Crash TL" : row.special_alert_level === "tier2_daily_rvol_headsup" ? "Crash RVOL" : "Crash Base",
      variant,
      icon: Radar,
      title: `Crash Base score ${crashBase.toFixed(1)} (${crashPhase || "base"}) - ${METRIC_TOOLTIPS.crash_base}`,
    });
  }

  if (
    emaStack != null &&
    (emaStack >= 70 || ["early_ignition", "stack_thrust", "follow_through", "extended_leader"].includes(emaPhase))
  ) {
    const label = emaPhase === "stack_thrust" ? "Stack Thrust" : emaPhase === "early_ignition" ? "Ignition" : emaPhase === "extended_leader" ? "Extended" : "Launch";
    const variant: Variant = emaPhase === "stack_thrust" ? "green" : emaPhase === "early_ignition" ? "yellow" : emaPhase === "extended_leader" ? "red" : "accent";
    out.push({
      key: "ema-stack",
      label,
      variant,
      icon: Zap,
      title: `EMA Stack Launch score ${emaStack.toFixed(1)} (${emaPhase || "coil"}) - ${METRIC_TOOLTIPS.ema_stack_launch}`,
    });
  }
  if (
    rwb != null &&
    (rwb >= 70 || ["thrusting", "trendline_breakout", "confirmed"].includes(rwbPhase))
  ) {
    const label = rwbPhase === "thrusting" ? "RWB Thrust" : rwbPhase === "trendline_breakout" ? "RWB TL" : rwbPhase === "confirmed" ? "RWB Confirm" : "RWB";
    const variant: Variant = rwbPhase === "thrusting" ? "yellow" : rwbPhase === "trendline_breakout" || rwbPhase === "confirmed" ? "green" : "accent";
    out.push({
      key: "rwb-squeeze",
      label,
      variant,
      icon: Zap,
      title: `RWB Squeeze Thrust score ${rwb.toFixed(1)} (${rwbPhase || "squeeze"}) - ${METRIC_TOOLTIPS.rwb_squeeze}`,
    });
  }
  if (longBase != null && (longBase >= 70 || ["accumulating", "launching", "extended"].includes(longBasePhase))) {
    const variant: Variant = longBasePhase === "extended" ? "red" : longBasePhase === "launching" ? "green" : "accent";
    out.push({
      key: "longbase",
      label: longBasePhase === "launching" ? "Long Base" : longBasePhase === "accumulating" ? "LB Accum" : "LB Ext",
      variant,
      icon: Layers,
      title: `Long Base Launch score ${longBase.toFixed(1)} (${longBasePhase || "base"}) - ${METRIC_TOOLTIPS.long_base}`,
    });
  }
  if (accum != null && accum >= 70) {
    out.push({
      key: "accumulation",
      label: "Accum",
      variant: "accent",
      icon: Radar,
      title: `Accumulation score ${accum.toFixed(1)} (${row.accumulation_phase ?? "base"}) — institutional footprint candidate.`,
    });
  }
  if (row.trade_plan?.status === "entry_ready") {
    out.push({ key: "entry-ready", label: "Entry ready", variant: "green", icon: Rocket, title: "Trade plan confirms trigger, extension and structural risk are valid for sizing." });
  }
  if (row.pocket_pivot || (udv != null && udv >= 1.5)) {
    out.push({
      key: "vol",
      label: "Vol spike",
      variant: "accent",
      icon: BarChart3,
      title: row.pocket_pivot ? "Pocket pivot — institutional up-volume footprint." : `Up/down volume ${udv?.toFixed(2)} — accumulation.`,
    });
  }
  if (d52 != null && d52 > -3) {
    out.push({ key: "high52", label: "52W high", variant: "green", icon: TrendingUp, title: `${d52.toFixed(1)}% from 52-week high.` });
  }
  if (rs != null && rs >= 80) {
    out.push({ key: "rs", label: `RS ${Math.round(rs)}`, variant: "green", icon: Flame, title: `Relative Strength rating ${Math.round(rs)} — market leadership.` });
  }
  // RS line at a new 52-week high while price is not yet — the "blue dot"
  // O'Neil/Weinstein leadership tell (RS leads price into Stage 2).
  if (row.rs_new_high_before_price) {
    out.push({
      key: "rs-newhigh",
      label: "RS new high",
      variant: "green",
      icon: Sparkles,
      title: "RS line is at a new 52-week high before price — relative-strength leadership confirmed (strongest Stage-2 tell).",
    });
  } else if (row.rs_line_at_52w_high) {
    out.push({
      key: "rs-line-high",
      label: "RS@52wH",
      variant: "accent",
      icon: Sparkles,
      title: `RS line within 2% of its 52-week high${row.rs_line_52w_distance_pct != null ? ` (${row.rs_line_52w_distance_pct.toFixed(1)}%)` : ""} — leadership intact.`,
    });
  }
  // Risk level. `risk_reasons` is the backend's own wording (scoring/risk.py),
  // used verbatim where present so the badge cannot say something different
  // from what the filter acted on. Runs promoted before 2026-07-29 carry no
  // such field, hence the fallback.
  const riskReasons: string[] = [];
  if (row.risk_reasons?.length) {
    riskReasons.push(...row.risk_reasons.map((r) => r.label));
  } else {
    if (row.data_status && row.data_status !== "OK") riskReasons.push(`data ${row.data_status}`);
    if (row.m_and_a_confidence === "high") riskReasons.push("possible M&A (deal-locked)");
    else if (row.m_and_a_confidence === "medium") riskReasons.push("possible M&A");
  }
  // Short interest stays whatever the backend said, because it is not part of
  // the risk vocabulary at all - it never hides a row, it only annotates one.
  if (row.short_pct_float != null && row.short_pct_float >= 20) {
    riskReasons.push(`short ${row.short_pct_float.toFixed(0)}% of float`);
  }
  if (riskReasons.length) {
    const high = row.risk_level === "excluded" || row.data_status === "FAILED" || row.m_and_a_confidence === "high";
    out.push({ key: "risk", label: "Risk", variant: high ? "red" : "yellow", icon: ShieldAlert, title: `Risk: ${riskReasons.join("; ")}.` });
  }
  return out;
}

export function SignalBadges({
  row,
  compact,
  max,
  className,
}: {
  row: Partial<CandidateRow>;
  compact?: boolean;
  max?: number;
  className?: string;
}) {
  let signals = computeSignals(row);
  if (max != null) signals = signals.slice(0, max);
  if (!signals.length) return null;
  return (
    <div className={cn("flex items-center gap-1", compact ? "flex-nowrap md:flex-wrap" : "flex-wrap", className)}>
      {signals.map((s) => (
        <Badge key={s.key} variant={s.variant} size="sm" icon={s.icon} title={s.title}>
          {!compact && s.label}
        </Badge>
      ))}
    </div>
  );
}
