"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  ArrowLeftRight,
  Flame,
  Gauge,
  LayoutDashboard,
  Radar,
  Rocket,
  ShieldCheck,
  Target,
  TimerReset,
  TrendingUp,
  Zap,
  type LucideIcon,
} from "lucide-react";
import { api } from "@/lib/api";
import type { CandidateRow, DiffEntry, StageRow, TradeStatus } from "@/lib/types";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { displayRunLabel, runHref } from "@/lib/runs";
import { fmtDollarVol, fmtPrice, fmtScore, regimeSubLabel, regimeTooltip, setupLabel, setupTooltip } from "@/lib/format";
import { cn } from "@/lib/ui";
import { Badge, diffVariant, type Variant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { isEntryReady, tradePlanStatus } from "@/lib/tradePlan";
import { WatchStar, rsRatingColor, scoreHeatStyle } from "./table/cells";
import { Card, CardHeader, KpiCard } from "./ui/Card";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { KpiSkeleton, TableSkeleton } from "./ui/Skeleton";
import { MarketStressDetails } from "./MarketStressDetails";
import { WEEKLY_BASE_REVIEW_FILTER, WEEKLY_BASE_REVIEW_DESCRIPTION } from "@/lib/weeklyBaseReview";
import { matchRow, type Row } from "@/lib/screener/filters";
import { saveReviewQueue } from "@/lib/personalReview";
import { usePersonalHy } from "@/lib/personalHy";
import { withPersonalHyStress } from "@/lib/personalMarketStress";

type DecisionLabel = "Act Now" | "Near Trigger" | "Watch Closely" | "Wait Pullback" | "Avoid/Noise";

const REGIME_TONE: Record<string, "green" | "yellow" | "red" | "default"> = {
  confirmed_uptrend: "green",
  under_pressure: "yellow",
  correction: "red",
  unknown: "default",
};

const DECISION_META: Record<DecisionLabel, { variant: Variant; title: string }> = {
  "Act Now": {
    variant: "green",
    title: "Trade plan is entry ready: trigger, extension and structural risk permit sizing.",
  },
  "Near Trigger": {
    variant: "accent",
    title: "Trade plan is waiting for its trigger; do not size a position yet.",
  },
  "Watch Closely": {
    variant: "neutral",
    title: "Constructive base, accumulation, squeeze, or Stage 1 recovery. Track before trigger.",
  },
  "Wait Pullback": {
    variant: "yellow",
    title: "Trade plan requires a retest or a cleaner entry; do not chase an extended trigger.",
  },
  "Avoid/Noise": {
    variant: "red",
    title: "Structural risk is too large or a reliable trade plan is unavailable.",
  },
};

const SECTION_LIMIT = 8;

function scoreOf(row: CandidateRow) {
  return row.focus_score ?? row.score ?? 0;
}

function launchScore(row: CandidateRow) {
  return Math.max(row.ema_stack_launch_score ?? 0, row.rwb_squeeze_score ?? 0, row.long_base_score ?? 0);
}

function accumulationScore(row: CandidateRow) {
  return Math.max(row.accumulation_score ?? 0, row.institutional_footprint_score ?? 0, row.long_base_score ?? 0, row.crash_base_score ?? 0);
}

function hasLongBaseFootprint(row: CandidateRow) {
  return (
    (row.demand_spike_count ?? 0) >= 2
    && (row.low_volume_pullback_count ?? 0) >= 2
    && row.support_hold_after_demand === true
  );
}

function isExtendedLeader(row: CandidateRow) {
  return (
    row.actionability === "extended_too_late"
    || row.ema_stack_phase === "extended_leader"
    || row.rwb_squeeze_phase === "extended"
    || row.long_base_phase === "extended"
  );
}

function isStage2Confirmed(stage: StageRow | undefined) {
  return (
    stage?.substage === "2A_confirmed_breakout"
    || (stage?.substage === "2A_fresh_breakout" && stage.volume_confirms === true)
  );
}

function isStage2Context(stage: StageRow | undefined) {
  return stage?.stage === 2 && !["2_extended", "2C_extended_advance"].includes(stage.substage ?? "");
}

function isStage1Recovery(stage: StageRow | undefined) {
  return stage?.stage === 1 && ["1-recovery", "1A_early_base", "1B_mature_base", "1C_pre_breakout"].includes(stage.substage ?? "");
}

function isSecularRecovery(row: CandidateRow, stage: StageRow | undefined) {
  const s = row.weinstein_stage ?? stage?.stage;
  const substage = row.weinstein_substage ?? stage?.substage;
  const origin = row.weinstein_stage_origin ?? stage?.stage_origin;
  const context = row.long_term_context ?? stage?.long_term_context;
  return s === 1 && substage === "1C_pre_breakout" && origin === "from_decline" && context === "secular_recovery";
}

function secularRecoveryRank(row: CandidateRow, stage: StageRow | undefined) {
  const recovery = row.secular_recovery_score ?? stage?.secular_recovery_score ?? 0;
  const rs = row.rs_rating ?? stage?.rs_rating ?? 0;
  // `quality * 0.35` used to sit here. This list is 1C_pre_breakout names, and
  // 1C is the worst case in the whole sign table: the rank correlation between
  // `stage_quality_score` and the same-date excess is −0.60 in sample and
  // −0.66 held out over 14 levels and 14,169 records. The term was pushing the
  // list the wrong way. It measures confidence in the classification, not how
  // good the stock is — see stage_classifier.py:793, which divides it by 100
  // and calls the result exactly that.
  const mansfield = row.mansfield_rs ?? stage?.mansfield_rs ?? 0;
  const ext = row.weinstein_ext_pct ?? stage?.ext_pct ?? 0;
  const drawdown = row.long_term_drawdown_pct ?? stage?.long_term_drawdown_pct ?? row.drawdown_5y_pct ?? 0;
  const nearResistance = (row.near_secular_resistance ?? stage?.near_secular_resistance) ? 8 : 0;
  const extensionPenalty = ext > 45 ? 24 : ext > 35 ? 14 : ext > 25 ? 6 : 0;
  return (
    recovery * 1.15
    + rs * 0.18
    + Math.min(12, drawdown / 8)
    + Math.max(-8, Math.min(8, mansfield))
    + nearResistance
    - extensionPenalty
  );
}

function isValidatedLong(row: CandidateRow, stage: StageRow | undefined) {
  return (
    isStage2Confirmed(stage)
    || row.primary_setup === "minervini"
    || row.primary_setup === "high_rs"
    || row.accumulation_phase === "breakout_ready"
    || row.ema_stack_phase === "stack_thrust"
    || row.long_base_phase === "launching"
    || row.special_alert_level === "tier1_trendline_breakout"
    || (row.long_base_phase === "accumulating" && hasLongBaseFootprint(row))
  );
}

function isLaunchTriggered(row: CandidateRow) {
  return (
    ["early_ignition", "stack_thrust", "follow_through"].includes(row.ema_stack_phase ?? "")
    || ["thrusting", "trendline_breakout", "confirmed"].includes(row.rwb_squeeze_phase ?? "")
    || row.long_base_phase === "launching"
  );
}

function isLaunchWatch(row: CandidateRow) {
  return (
    row.ema_stack_phase === "coil_watch"
    || row.rwb_squeeze_phase === "watch_squeeze"
    || ["drying_up", "compression", "accumulating"].includes(row.long_base_phase ?? "")
  );
}

function isAccumulationWatch(row: CandidateRow, stage: StageRow | undefined) {
  return (
    isStage1Recovery(stage)
    || (row.accumulation_score ?? 0) >= 55
    || (row.institutional_footprint_score ?? 0) >= 55
    || (row.long_base_score ?? 0) >= 50
    || (row.crash_base_score ?? 0) >= 50
    || (row.special_alert_level ?? "").startsWith("tier")
    || row.accumulation_phase === "tightening"
    || row.accumulation_phase === "transitioning"
    || hasLongBaseFootprint(row)
  );
}

function decisionFor(row: CandidateRow, stage: StageRow | undefined): DecisionLabel {
  const readiness = tradePlanStatus(row);
  if (readiness === "not_tradeable") return "Avoid/Noise";
  if (readiness === "wait_for_retest") return "Wait Pullback";
  // This is intentionally the only branch allowed to expose the “Act Now”
  // decision. `actionability` remains useful detector context, but it cannot
  // promote a name past the trade-plan readiness gate.
  if (isEntryReady(row) && !isExtendedLeader(row) && isValidatedLong(row, stage)) {
    return "Act Now";
  }
  if (readiness === "trigger_pending") return "Near Trigger";
  if (row.actionability === "watch" || row.actionability === "forming" || isLaunchWatch(row) || isAccumulationWatch(row, stage)) {
    return "Watch Closely";
  }
  return "Avoid/Noise";
}

function primaryPhase(row: CandidateRow, stage?: StageRow) {
  if (row.primary_setup === "long_base_launch") return row.long_base_phase;
  if (row.primary_setup === "accumulation_base") return row.accumulation_phase;
  if (row.primary_setup === "crash_base_stage1") return row.crash_base_phase;
  if (["guppy", "rwb_squeeze_thrust"].includes(row.primary_setup ?? "")) return row.rwb_squeeze_phase;
  if (["ema_stack_launch", "ema_cross"].includes(row.primary_setup ?? "")) return row.ema_stack_phase;
  return (
    row.ema_stack_phase
    ?? row.rwb_squeeze_phase
    ?? row.long_base_phase
    ?? row.crash_base_phase
    ?? row.accumulation_phase
    ?? stage?.substage
    ?? row.actionability
  );
}

function pretty(value: string | null | undefined) {
  if (!value) return "-";
  return value.replace(/_/g, " ");
}

function postureFor(regimeState: string, stressLevel?: number, stressComplete = false) {
  if (!stressComplete) {
    return { label: "Context incomplete", tone: "yellow" as const, text: "Review the missing/dated stress inputs before interpreting market risk." };
  }
  if (regimeState === "confirmed_uptrend" && (stressLevel ?? 0) <= 1) {
    return {
      label: "Constructive",
      tone: "green" as const,
      text: "Trend and recorded stress inputs are constructive; still review entry risk.",
    };
  }
  if (regimeState === "confirmed_uptrend" || regimeState === "under_pressure") {
    return {
      label: "Selective",
      tone: "yellow" as const,
      text: "Selective only: Stage 2 confirmed, high RS, clean risk.",
    };
  }
  if (regimeState === "correction") {
    return {
      label: "Defensive",
      tone: "red" as const,
      text: "Watchlist building; fresh longs only exceptional.",
    };
  }
  return {
    label: "Watch-only",
    tone: "default" as const,
    text: "Regime unclear. Keep position size and expectations modest.",
  };
}

function diffFor(row: CandidateRow, diffMap: Map<string, DiffEntry>) {
  const diff = diffMap.get(row.ticker.toUpperCase());
  return diff && diff.status !== "unchanged" ? diff : null;
}

function candidateSort(a: CandidateRow, b: CandidateRow) {
  return (
    scoreOf(b) - scoreOf(a)
    || (b.rs_rating ?? -1) - (a.rs_rating ?? -1)
    || (b.avg_dollar_volume_50d ?? -1) - (a.avg_dollar_volume_50d ?? -1)
  );
}

function CandidateTile({
  row,
  date,
  returnHref,
  stage,
  diff,
  decision,
  queueTickers,
}: {
  row: CandidateRow;
  date: string;
  returnHref: string;
  stage?: StageRow;
  diff: DiffEntry | null;
  decision: DecisionLabel;
  queueTickers: string[];
}) {
  const meta = DECISION_META[decision];
  const phase = primaryPhase(row, stage);
  const recovery = isSecularRecovery(row, stage);
  const recoveryScore = row.secular_recovery_score ?? stage?.secular_recovery_score;
  const breakoutLevel = row.weinstein_resistance_zone_high ?? stage?.resistance_zone_high;
  const supportLevel = row.weinstein_support_zone_low ?? stage?.support_zone_low;
  return (
    <div className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 transition-colors hover:border-[var(--border-strong)]">
      <div className="flex min-w-0 items-start gap-2">
        <WatchStar ticker={row.ticker} />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Link prefetch={false}
              href={buildDetailHref(date, row.ticker, returnHref)}
              onClick={() => saveReviewQueue(date, returnHref, queueTickers)}
              className="inline-flex min-h-9 items-center font-mono text-sm font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)]"
            >
              {row.ticker}
            </Link>
            <Badge variant={meta.variant} size="sm" title={meta.title}>{decision}</Badge>
            <TradeStatusBadge tradePlan={row.trade_plan} compact />
            {diff && <Badge variant={diffVariant(diff.status)} size="sm">{diff.status}</Badge>}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--fg-muted)]">
            <span title={setupTooltip(row.primary_setup)}>{setupLabel(row.primary_setup)}</span>
            <span className="capitalize">{pretty(phase)}</span>
            {stage && <span className="font-mono">Stage {stage.stage}{stage.substage ? `/${stage.substage}` : ""}</span>}
            {recovery && recoveryScore != null && <span className="font-mono text-[var(--accent-strong)]">Recovery {fmtScore(recoveryScore)}</span>}
            {recovery && breakoutLevel != null && <span>BO {fmtPrice(breakoutLevel)}</span>}
            {recovery && supportLevel != null && <span>Low {fmtPrice(supportLevel)}</span>}
          </div>
          <SignalBadges row={row} compact max={4} className="mt-2" />
          <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-[var(--fg-muted)]">
            {row.weekly_base_length_bars != null && <span>Weekly base {row.weekly_base_length_bars} bars</span>}
            {row.launch_30w_slope_state && <span>30W {pretty(row.launch_30w_slope_state)}</span>}
            {row.trade_plan?.trigger_reference_level != null && <span>Daily trigger {fmtPrice(row.trade_plan.trigger_reference_level)}</span>}
            {row.trade_plan?.structural_invalidation_level != null && <span>Invalidation {fmtPrice(row.trade_plan.structural_invalidation_level)}</span>}
          </div>
        </div>
        <div className="grid shrink-0 grid-cols-3 gap-2 text-right text-[11px]">
          <div>
            <div className="text-[var(--fg-faint)]">Focus</div>
            <div className="rounded px-1.5 py-0.5 font-semibold tnum" style={scoreHeatStyle(scoreOf(row))}>{fmtScore(scoreOf(row))}</div>
          </div>
          <div>
            <div className="text-[var(--fg-faint)]">RS</div>
            <div className="font-semibold tnum" style={{ color: rsRatingColor(row.rs_rating) }}>{row.rs_rating != null ? Math.round(row.rs_rating) : "-"}</div>
          </div>
          <div>
            <div className="text-[var(--fg-faint)]">$Vol</div>
            <div className="tnum text-[var(--fg-muted)]">{fmtDollarVol(row.avg_dollar_volume_50d)}</div>
          </div>
        </div>
      </div>
    </div>
  );
}

function DashboardSection({
  title,
  icon: Icon,
  rows,
  date,
  returnHref,
  stageMap,
  diffMap,
  href,
  empty,
  accent,
}: {
  title: string;
  icon: LucideIcon;
  rows: CandidateRow[];
  date: string;
  returnHref: string;
  stageMap: Map<string, StageRow>;
  diffMap: Map<string, DiffEntry>;
  href: string;
  empty: string;
  accent?: "green" | "yellow" | "red" | "accent";
}) {
  const toneClass = accent === "green"
    ? "text-[var(--green)]"
    : accent === "yellow"
      ? "text-[var(--yellow)]"
      : accent === "red"
        ? "text-[var(--red)]"
        : "text-[var(--accent-strong)]";
  return (
    <section className="min-w-0">
      <div className="mb-2 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Icon className={cn("h-4 w-4", toneClass)} />
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          <span className="tnum text-xs text-[var(--fg-faint)]">{rows.length}</span>
        </div>
        <Link prefetch={false} href={href} className="inline-flex items-center gap-1 text-xs text-[var(--fg-muted)] hover:text-[var(--accent-strong)]">
          Open <ArrowRight className="h-3 w-3" />
        </Link>
      </div>
      {rows.length === 0 ? (
        <div className="rounded-[var(--radius-md)] border border-dashed border-[var(--border)] px-4 py-6 text-center text-xs text-[var(--fg-muted)]">
          {empty}
        </div>
      ) : (
        <div className="space-y-2">
          {rows.map((row) => {
            const stage = stageMap.get(row.ticker.toUpperCase());
            return (
              <CandidateTile
                key={row.ticker}
                row={row}
                date={date}
                returnHref={returnHref}
                stage={stage}
                diff={diffFor(row, diffMap)}
                decision={decisionFor(row, stage)}
                queueTickers={rows.map((candidate) => candidate.ticker)}
              />
            );
          })}
        </div>
      )}
    </section>
  );
}

const READINESS_LANES: TradeStatus[] = [
  "entry_ready",
  "trigger_pending",
  "wait_for_retest",
  "not_tradeable",
  "insufficient_data",
];

function ReadinessLanes({
  lanes,
  date,
  returnHref,
  stageMap,
  diffMap,
}: {
  lanes: Record<TradeStatus, CandidateRow[]>;
  date: string;
  returnHref: string;
  stageMap: Map<string, StageRow>;
  diffMap: Map<string, DiffEntry>;
}) {
  return (
    <section className="min-w-0 xl:col-span-2">
      <div className="mb-2 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Target className="h-4 w-4 text-[var(--accent-strong)]" />
          <h2 className="text-sm font-semibold tracking-tight">All candidates · readiness lanes</h2>
        </div>
        <Link prefetch={false} href={runHref(date)} className="inline-flex items-center gap-1 text-xs text-[var(--fg-muted)] hover:text-[var(--accent-strong)]">
          Open screener <ArrowRight className="h-3 w-3" />
        </Link>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {READINESS_LANES.map((status) => {
          const rows = lanes[status];
          return (
            <div key={status} className="min-w-0 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-0)] p-2">
              <div className="mb-2 flex items-center justify-between gap-2">
                <TradeStatusBadge status={status} compact />
                <span className="tnum text-xs font-semibold text-[var(--fg-muted)]">{rows.length}</span>
              </div>
              {rows.length === 0 ? (
                <p className="px-1 py-3 text-xs text-[var(--fg-faint)]">No names</p>
              ) : (
                <div className="space-y-2">
                  {rows.slice(0, 3).map((row) => {
                    const stage = stageMap.get(row.ticker.toUpperCase());
                    return (
                      <CandidateTile
                        key={row.ticker}
                        row={row}
                        date={date}
                        returnHref={returnHref}
                        stage={stage}
                        diff={diffFor(row, diffMap)}
                        decision={decisionFor(row, stage)}
                        queueTickers={rows.map((candidate) => candidate.ticker)}
                      />
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function DashboardView({ date }: { date: string }) {
  const returnHref = useCurrentReturnHref();
  const personalHy = usePersonalHy(date.slice(0, 10));
  const candQ = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  const focusQ = useQuery({ queryKey: ["focus", date, 25], queryFn: () => api.focus(date, 25), retry: false });
  const stagesQ = useQuery({ queryKey: ["stages", date], queryFn: () => api.stages(date), retry: false });
  const diffQ = useQuery({ queryKey: ["diff", date], queryFn: () => api.diff(date), retry: false });
  const diffContextQ = useQuery({ queryKey: ["diff-context", date], queryFn: () => api.diffContext(date), retry: false });
  const statsQ = useQuery({ queryKey: ["run-stats", date], queryFn: () => api.runStats(date), retry: false });

  const rows = useMemo(() => candQ.data ?? [], [candQ.data]);
  const stageMap = useMemo(() => {
    const m = new Map<string, StageRow>();
    for (const stage of stagesQ.data ?? []) m.set(stage.ticker.toUpperCase(), stage);
    return m;
  }, [stagesQ.data]);
  const diffMap = useMemo(() => {
    const m = new Map<string, DiffEntry>();
    for (const diff of diffQ.data ?? []) m.set(diff.ticker.toUpperCase(), diff);
    return m;
  }, [diffQ.data]);

  const stats = statsQ.data as Record<string, unknown> | undefined;
  const regime = stats?.regime as Record<string, unknown> | undefined;
  const regimeState = (regime?.state as string) ?? "unknown";
  const stress = withPersonalHyStress(regime?.stress as Record<string, unknown> | undefined, personalHy.reading, date.slice(0, 10));
  const stressLevel = stress?.level as number | undefined;
  const stressComplete = stats?.partial === false && stats?.release_eligible === true && stress?.data_status === "complete" && stress?.level_provisional !== true;
  const posture = postureFor(regimeState, stressLevel, stressComplete);

  const dashboard = useMemo(() => {
    const sortedRows = rows.slice().sort(candidateSort);
    const weeklyBases = sortedRows.filter((row) => matchRow(row as Row, WEEKLY_BASE_REVIEW_FILTER) && !isExtendedLeader(row));
    const focusRows = (focusQ.data ?? [])
      .slice()
      .sort(candidateSort)
      .slice(0, 25);

    const readinessLanes: Record<TradeStatus, CandidateRow[]> = {
      entry_ready: [],
      trigger_pending: [],
      wait_for_retest: [],
      not_tradeable: [],
      insufficient_data: [],
    };
    for (const row of sortedRows) readinessLanes[tradePlanStatus(row)].push(row);

    const reviewQueue = weeklyBases
      .filter((row) => {
        const status = tradePlanStatus(row);
        return (
          status === "entry_ready"
          || (status === "trigger_pending" && (row.distance_to_trigger_pct ?? Number.NEGATIVE_INFINITY) >= -5)
        );
      })
      .sort((a, b) => {
        const readinessOrder = (row: CandidateRow) => tradePlanStatus(row) === "entry_ready" ? 0 : 1;
        return readinessOrder(a) - readinessOrder(b)
          || Math.abs(a.distance_to_trigger_atr ?? Number.POSITIVE_INFINITY) - Math.abs(b.distance_to_trigger_atr ?? Number.POSITIVE_INFINITY)
          || candidateSort(a, b);
      })
      .slice(0, SECTION_LIMIT);

    const leaders = rows
      .filter((row) => {
        const stage = stageMap.get(row.ticker.toUpperCase());
        return (
          isStage2Context(stage)
          || isStage2Confirmed(stage)
          || row.primary_setup === "minervini"
          || row.primary_setup === "high_rs"
          || (row.rs_rating ?? 0) >= 85
        );
      })
      .sort((a, b) => {
        const sa = stageMap.get(a.ticker.toUpperCase());
        const sb = stageMap.get(b.ticker.toUpperCase());
        const wa = (isStage2Confirmed(sa) ? 500 : 0) + (a.primary_setup === "minervini" ? 300 : 0) + (a.primary_setup === "high_rs" ? 150 : 0);
        const wb = (isStage2Confirmed(sb) ? 500 : 0) + (b.primary_setup === "minervini" ? 300 : 0) + (b.primary_setup === "high_rs" ? 150 : 0);
        return wb - wa || candidateSort(a, b);
      })
      .slice(0, SECTION_LIMIT);

    const accumulation = rows
      .filter((row) => {
        const stage = stageMap.get(row.ticker.toUpperCase());
        return !isExtendedLeader(row) && (
          isAccumulationWatch(row, stage)
          || row.accumulation_phase === "breakout_ready"
          || row.long_base_phase === "launching"
        );
      })
      .sort((a, b) => accumulationScore(b) - accumulationScore(a) || candidateSort(a, b))
      .slice(0, SECTION_LIMIT);

    const secularRecovery = rows
      .filter((row) => {
        const stage = stageMap.get(row.ticker.toUpperCase());
        return isSecularRecovery(row, stage);
      })
      .sort((a, b) => {
        const sa = stageMap.get(a.ticker.toUpperCase());
        const sb = stageMap.get(b.ticker.toUpperCase());
        return secularRecoveryRank(b, sb) - secularRecoveryRank(a, sa) || candidateSort(a, b);
      })
      .slice(0, SECTION_LIMIT);

    const launch = rows
      .filter((row) => !isExtendedLeader(row) && (launchScore(row) > 0 || isLaunchTriggered(row) || isLaunchWatch(row)))
      .sort((a, b) => {
        const wa = (isLaunchTriggered(a) ? 250 : 0) + (a.ema_stack_phase === "stack_thrust" ? 150 : 0) + (a.rwb_squeeze_phase === "thrusting" ? 50 : 0);
        const wb = (isLaunchTriggered(b) ? 250 : 0) + (b.ema_stack_phase === "stack_thrust" ? 150 : 0) + (b.rwb_squeeze_phase === "thrusting" ? 50 : 0);
        return wb - wa || launchScore(b) - launchScore(a) || candidateSort(a, b);
      })
      .slice(0, SECTION_LIMIT);

    const extended = rows
      .filter(isExtendedLeader)
      .sort((a, b) => launchScore(b) - launchScore(a) || candidateSort(a, b))
      .slice(0, SECTION_LIMIT);

    const decisions: Record<DecisionLabel, number> = {
      "Act Now": 0,
      "Near Trigger": 0,
      "Watch Closely": 0,
      "Wait Pullback": 0,
      "Avoid/Noise": 0,
    };
    for (const row of rows) {
      const stage = stageMap.get(row.ticker.toUpperCase());
      decisions[decisionFor(row, stage)] += 1;
    }

    return {
      weeklyBases: weeklyBases.slice(0, SECTION_LIMIT),
      weeklyBaseCount: weeklyBases.length,
      focusRows: focusRows.slice(0, 10),
      focusPoolCount: focusRows.length,
      readinessLanes,
      reviewQueue,
      leaders,
      secularRecovery,
      accumulation,
      launch,
      extended,
      decisions,
    };
  }, [focusQ.data, rows, stageMap]);

  const newOrUpgraded = useMemo(
    () => rows.filter((row) => {
      const diff = diffFor(row, diffMap);
      return diff?.status === "new" || diff?.status === "promoted";
    }).length,
    [diffMap, rows]
  );

  if (candQ.isLoading) {
    return (
      <div className="flex h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))] flex-col px-4 py-4 sm:px-6">
        <KpiSkeleton count={5} />
        <TableSkeleton rows={12} cols={6} />
      </div>
    );
  }

  if (candQ.error) {
    return <ErrorState message={String(candQ.error)} onRetry={() => candQ.refetch()} />;
  }

  return (
    <div className="h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))] overflow-auto px-4 py-4 sm:px-6">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Dashboard</h1>
          <div className="mt-1 text-xs text-[var(--fg-muted)]">Early weekly structures first · daily plans for timing · momentum in a separate lane</div>
        </div>
        {/* displayRunLabel, not `date`: the route param arrives percent-encoded
            ("2026-07-24%20(1)"), which the API calls pass through happily but
            which is not something to show a human. */}
        <span className="font-mono text-xs text-[var(--fg-faint)]">{displayRunLabel(date)}</span>
      </div>

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5">
        <KpiCard label="Posture" value={posture.label} sub={posture.text} icon={ShieldCheck} tone={posture.tone} />
        <KpiCard
          label="Regime"
          value={<span className="capitalize">{regimeState.replace(/_/g, " ")}</span>}
          sub={regimeSubLabel(regime)}
          title={regimeTooltip(regime) || undefined}
          icon={Activity}
          tone={REGIME_TONE[regimeState] ?? "default"}
        />
        <KpiCard
          label="Stress"
          value={stressLevel != null ? `${stressLevel} ${stressComplete ? pretty(stress?.label as string | undefined) : "provisional"}` : "-"}
          sub={stress?.weekly_rsi != null ? `RSI ${Math.round(stress.weekly_rsi as number)}` : undefined}
          icon={Gauge}
          tone={stressLevel != null && stressLevel >= 2 ? "red" : stressLevel === 1 ? "yellow" : "default"}
        />
        <KpiCard label="Weekly review" value={dashboard.weeklyBaseCount} sub="Early Stage 1/2 structures" icon={Radar} tone="accent" />
        <KpiCard label="New/Upgraded" value={diffContextQ.data?.baseline_available ? newOrUpgraded : "—"} sub={diffContextQ.data?.baseline_available ? `vs ${diffContextQ.data.previous_run}` : "Previous session unavailable"} icon={Flame} tone={newOrUpgraded > 0 && diffContextQ.data?.baseline_available ? "yellow" : "default"} />
      </div>

      <div className="mb-4 space-y-2">
        <MarketStressDetails stress={stress} date={date} />
        {(focusQ.error || stagesQ.error || diffQ.error || statsQ.error) && <p role="status" className="text-xs leading-relaxed text-[var(--yellow)]">Some supporting context could not load. Candidate prices remain available. <button type="button" className="min-h-9 underline" onClick={() => { void focusQ.refetch(); void stagesQ.refetch(); void diffQ.refetch(); void statsQ.refetch(); }}>Retry context</button></p>}
      </div>

      <Card className="mb-4">
        <CardHeader
          title={<span className="inline-flex items-center gap-2"><LayoutDashboard className="h-3.5 w-3.5" /> Trader workflow</span>}
          action={<Badge variant={posture.tone === "green" ? "green" : posture.tone === "red" ? "red" : "yellow"}>{posture.label}</Badge>}
        />
        <div className="grid gap-2 p-3 md:grid-cols-6">
          {[
            "Read regime",
            "Review weekly bases",
            "Check daily triggers",
            "Review retest lane",
            "Build watchlist",
            "Save review notes",
          ].map((step, idx) => (
            <div key={step} className="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-0)] px-3 py-2 text-xs text-[var(--fg-muted)]">
              <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-[var(--accent-bg)] text-[10px] font-semibold text-[var(--accent-strong)]">{idx + 1}</span>
              <span>{step}</span>
            </div>
          ))}
        </div>
      </Card>

      <div className="mb-5 grid gap-3 md:grid-cols-5">
        {(Object.keys(dashboard.decisions) as DecisionLabel[]).map((label) => {
          const meta = DECISION_META[label];
          return (
            <div key={label} className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2" title={meta.title}>
              <div className="mb-1 flex items-center justify-between gap-2">
                <Badge variant={meta.variant} size="sm">{label}</Badge>
                <span className="tnum text-sm font-semibold">{dashboard.decisions[label]}</span>
              </div>
              <div className="text-[11px] text-[var(--fg-muted)]">{meta.title}</div>
            </div>
          );
        })}
      </div>

      {rows.length === 0 ? (
        <EmptyState title="No candidates for this run" hint="Choose another saved session. The nightly workflow publishes completed reports here." />
      ) : (
        <div className="grid gap-5 xl:grid-cols-2">
          <div className="xl:col-span-2">
            <p className="mb-3 text-xs leading-relaxed text-[var(--fg-muted)]">{WEEKLY_BASE_REVIEW_DESCRIPTION}</p>
            <DashboardSection
              title={`Weekly Base Review (${dashboard.weeklyBaseCount})`}
              icon={Radar}
              rows={dashboard.weeklyBases}
              date={date}
              returnHref={returnHref}
              stageMap={stageMap}
              diffMap={diffMap}
              href={`${runHref(date)}?screen=builtin_weekly_base_review`}
              empty="No structures match this review filter. Open the screener and adjust the duration, 30W direction or RS conditions."
              accent="accent"
            />
          </div>
          <DashboardSection
            title="Weekly bases · daily timing"
            icon={Rocket}
            rows={dashboard.reviewQueue}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date)}
            empty="No weekly-review bases are entry-ready or within 5% below their daily trigger."
            accent="green"
          />
          <DashboardSection
            title={`A-List Focus Top 25 (${dashboard.focusPoolCount})`}
            icon={Target}
            rows={dashboard.focusRows}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date)}
            empty="No Focus candidates available."
            accent="green"
          />
          <DashboardSection
            title="Momentum lane · Stage 2 / Minervini Leaders"
            icon={TrendingUp}
            rows={dashboard.leaders}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date, "/stages")}
            empty="No clean Stage 2 or Minervini leaders in this run."
            accent="green"
          />
          <DashboardSection
            title="Secular Recovery Watch"
            icon={ArrowLeftRight}
            rows={dashboard.secularRecovery}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date, "/stages")}
            empty="No late Stage 1 secular recovery candidates in this run."
            accent="accent"
          />
          <DashboardSection
            title="Accumulation & Long Base"
            icon={Radar}
            rows={dashboard.accumulation}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date, "/accumulation")}
            empty="No high-footprint accumulation bases in this run."
            accent="accent"
          />
          <DashboardSection
            title="Launch Radar"
            icon={Zap}
            rows={dashboard.launch}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date, "/launch")}
            empty="No EMA/RWB/long-base launch candidates in this run."
            accent="yellow"
          />
          <DashboardSection
            title="Extended Leaders"
            icon={TimerReset}
            rows={dashboard.extended}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
            href={runHref(date, "/launch")}
            empty="No extended leaders flagged. Nice and tidy."
            accent="red"
          />
          <ReadinessLanes
            lanes={dashboard.readinessLanes}
            date={date}
            returnHref={returnHref}
            stageMap={stageMap}
            diffMap={diffMap}
          />
          <section className="min-w-0">
            <div className="mb-2 flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-[var(--fg-muted)]" />
              <h2 className="text-sm font-semibold tracking-tight">Quick Notes</h2>
            </div>
            <div className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--surface-1)] p-4 text-sm text-[var(--fg-muted)]">
              Start with the Weekly Base Review, inspect long-term overhead resistance, then check the daily trigger and invalidation. Focus and momentum lanes remain available as separate review pools. The detected base length does not yet measure the age of the whole trend.
              <div className="mt-3 flex flex-wrap gap-2 text-xs">
                <Badge variant="green" icon={Rocket}>Validated trigger</Badge>
                <Badge variant="accent" icon={Radar}>Footprint watch</Badge>
                <Badge variant="yellow" icon={Zap}>Explosive watch</Badge>
                <Badge variant="red" icon={TimerReset}>Wait pullback</Badge>
              </div>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
