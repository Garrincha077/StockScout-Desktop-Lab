"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Flame, Gauge, Layers, Zap } from "lucide-react";
import { api } from "@/lib/api";
import { MobileListControls } from "./MobileListControls";
import type { CandidateRow } from "@/lib/types";
import { fmtDollarVol, fmtPct, fmtPrice, fmtScore, METRIC_TOOLTIPS, setupLabel, setupTooltip } from "@/lib/format";
import { Badge, actionabilityVariant } from "./Badge";
import { SignalBadges } from "./SignalBadges";
import { TradeStatusBadge } from "./TradeStatusBadge";
import { DataTable, type ScoutColumnMeta } from "./table/DataTable";
import { WatchStar, rsRatingColor, scoreHeatStyle } from "./table/cells";
import { KpiCard } from "./ui/Card";
import { KpiSkeleton, TableSkeleton } from "./ui/Skeleton";
import { EmptyState } from "./ui/EmptyState";
import { ErrorState } from "./ui/ErrorState";
import { SegmentedControl, type Segment } from "./ui/SegmentedControl";
import { Dropdown, type DropdownOption } from "./ui/Dropdown";
import { buildDetailHref, useCurrentReturnHref } from "@/lib/navigation";
import { usePersistentState } from "@/lib/usePersistentState";
import { saveReviewQueue } from "@/lib/personalReview";
import { displayRunLabel } from "@/lib/runs";
import { archetypeLabel, filterAndSortPreferred, preferredMetric } from "@/lib/maClusterResearch";
import { hasAnyPhase, uniquePhases } from "@/lib/viewDataQuality";

type PhaseFilter =
  | "focus"
  | "coil_watch"
  | "pre_breakout"
  | "one_day_thrust"
  | "weak_breakout"
  | "early_ignition"
  | "stack_thrust"
  | "follow_through"
  | "extended_leader"
  | "watch_squeeze"
  | "thrusting"
  | "trendline_breakout"
  | "confirmed"
  | "launching"
  | "accumulating"
  | "compression"
  | "launch_watch"
  | "triggered"
  | "too_late"
  | "all";

type Preset = "all" | "ema_stack" | "ma_cluster" | "preferred_ma" | "rwb" | "long_base" | "watch" | "action" | "too_late";
type SlopeFilter = "flat_up" | "upward" | "flat" | "downward" | "any";

const PHASE_LABELS: Record<string, string> = {
  coil_watch: "Coil Watch",
  pre_breakout: "MA Cluster Watch",
  one_day_thrust: "MA Cluster Thrust",
  weak_breakout: "Weak MA Breakout",
  early_ignition: "Early Ignition",
  stack_thrust: "Stack Thrust",
  follow_through: "Follow-through",
  extended_leader: "Extended Leader",
  watch_squeeze: "RWB Watch",
  thrusting: "RWB Thrust",
  trendline_breakout: "Trendline",
  confirmed: "Confirmed",
  launching: "Long Base Launch",
  accumulating: "Long Base Accum",
  compression: "Compression",
  extended: "Extended",
};

const PHASE_TOOLTIPS: Record<string, string> = {
  focus: "Release-grade launch phases plus experimental explosive watch phases. Broad setup presence alone is not enough.",
  launch_watch: "Tight EMA/RWB/base conditions before the high-volume trigger fires.",
  triggered: "Launch setups where price/volume has started to resolve upward.",
  coil_watch: "Short and long EMA stack is compressed, but price has not fired the thrust bar yet.",
  pre_breakout: "EMA10/20 and SMA50/150/200 are tightly clustered near price; wait for the volume thrust.",
  one_day_thrust: "Fresh daily breakout through at least four clustered moving averages on strong relative volume.",
  weak_breakout: "Price crossed the MA cluster, but volume, close quality, trend or structural risk still needs improvement.",
  early_ignition: "Explosive watch: early high-volume ignition from the coil. Promising, but still low-sample in calibration.",
  stack_thrust: "Release-grade edge: EMA stack/coil resolved upward with a high-volume thrust.",
  follow_through: "Post-thrust continuation. Useful leader evidence, but usually less fresh than Stack Thrust.",
  extended_leader: "Leader strength, but late entry risk. Prefer alert/pullback tracking over fresh buy now.",
  watch_squeeze: "RWB/GMMA bands are tight near a flat/up 30W SMA, but no thrust yet.",
  thrusting: "Explosive watch: high-volume RWB thrust. Needs weekly calibration before becoming release-grade.",
  trendline_breakout: "RWB thrust plus weekly resistance/trendline break.",
  confirmed: "RWB thrust with follow-through or a close near recent highs.",
  launching: "Long base resolving upward from demand footprints and quiet pullbacks.",
  accumulating: "Long base has repeated demand footprints and quiet pullbacks. Good Focus Watchlist candidate before launch.",
  compression: "Long base is coiled/compressed but trigger is not fully confirmed.",
  extended: "The setup is already extended above the EMA/base area. Treat as leader-watch, not fresh buy now.",
  too_late: "Extended leader or launch that already moved too far from the EMA/base area.",
  all: "All launch-related candidates.",
};

function launchScore(row: CandidateRow) {
  return Math.max(row.ema_stack_launch_score ?? 0, row.ma_cluster_score ?? 0, row.rwb_squeeze_score ?? 0, row.long_base_score ?? 0);
}

function launchRankScore(row: CandidateRow) {
  return Math.max(row.focus_score ?? 0, launchScore(row), row.score ?? 0);
}

function launchPhase(row: CandidateRow, preset: Preset = "all") {
  if (preset === "ema_stack") return row.ema_stack_phase ?? row.ma_cluster_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "ma_cluster") return row.ma_cluster_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "preferred_ma") return row.ma_cluster_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
  if (preset === "rwb") return row.rwb_squeeze_phase ?? row.ma_cluster_phase ?? row.ema_stack_phase ?? row.long_base_phase ?? null;
  if (preset === "long_base") return row.long_base_phase ?? row.ma_cluster_phase ?? row.ema_stack_phase ?? row.rwb_squeeze_phase ?? null;
  return row.ema_stack_phase ?? row.ma_cluster_phase ?? row.rwb_squeeze_phase ?? row.long_base_phase ?? null;
}

function launchBandWidth(row: CandidateRow, preset: Preset) {
  if (preset === "ma_cluster" || preset === "preferred_ma") return row.ma_cluster_width_pct;
  if (preset === "rwb") return row.weekly_rwb_band_width_pct ?? row.weekly_stack_width_pct;
  return row.weekly_stack_width_pct ?? row.weekly_rwb_band_width_pct;
}

function launchShortWidth(row: CandidateRow, preset: Preset) {
  if (preset === "ma_cluster" || preset === "preferred_ma") return row.ma_cluster_width_pct;
  if (preset === "rwb") return row.weekly_short_group_width_pct ?? row.weekly_short_ema_width_pct;
  return row.weekly_short_ema_width_pct ?? row.weekly_short_group_width_pct;
}

function launchLongWidth(row: CandidateRow, preset: Preset) {
  if (preset === "ma_cluster" || preset === "preferred_ma") return row.ma_cluster_width_pct;
  if (preset === "rwb") return row.weekly_long_group_width_pct ?? row.weekly_long_ema_width_pct;
  return row.weekly_long_ema_width_pct ?? row.weekly_long_group_width_pct;
}

function launchRelVolume(row: CandidateRow, preset: Preset) {
  if (preset === "preferred_ma") return preferredMetric(row, "signal_volume_ratio_50");
  if (preset === "ma_cluster") return row.ma_cluster_breakout_rel_volume_20d;
  if (preset === "rwb") return row.rwb_thrust_rel_volume ?? row.current_thrust_rel_volume;
  return row.current_thrust_rel_volume ?? row.rwb_thrust_rel_volume;
}

function launchCloseLocation(row: CandidateRow, preset: Preset) {
  if (preset === "ma_cluster") return row.ma_cluster_breakout_close_location;
  if (preset === "rwb") return row.rwb_thrust_close_location ?? row.current_thrust_close_location;
  return row.current_thrust_close_location ?? row.rwb_thrust_close_location;
}

function launchPressure(row: CandidateRow, preset: Preset) {
  if (preset === "rwb" && row.prior_rwb_thrust_attempts != null) {
    return Math.min(100, row.prior_rwb_thrust_attempts * 25);
  }
  return row.prior_pressure_score ?? (row.prior_rwb_thrust_attempts != null ? Math.min(100, row.prior_rwb_thrust_attempts * 25) : null);
}

function launchExtension(row: CandidateRow, preset: Preset) {
  if (preset === "ma_cluster") return row.ma_cluster_distance_from_top_pct;
  if (preset === "rwb") return row.rwb_extension_above_band_pct ?? row.extension_above_stack_pct;
  return row.extension_above_stack_pct ?? row.rwb_extension_above_band_pct;
}

function launchSlopeState(row: CandidateRow) {
  return row.launch_30w_slope_state ?? "unknown";
}

function slopeMatches(row: CandidateRow, filter: SlopeFilter) {
  const state = launchSlopeState(row);
  if (filter === "any") return true;
  if (filter === "flat_up") return state === "flat" || state === "upward";
  return state === filter;
}

function slopeVariant(state: string | null | undefined) {
  if (state === "upward") return "accent";
  if (state === "flat") return "neutral";
  if (state === "downward") return "red";
  return "neutral";
}

function isLaunchWatch(row: CandidateRow) {
  return (
    row.ema_stack_phase === "coil_watch"
    || ["pre_breakout", "weak_breakout"].includes(row.ma_cluster_phase ?? "")
    || row.rwb_squeeze_phase === "watch_squeeze"
    || ["drying_up", "compression", "accumulating"].includes(row.long_base_phase ?? "")
  );
}

function hasLongBaseFootprint(row: CandidateRow) {
  return (
    (row.demand_spike_count ?? 0) >= 2
    && (row.low_volume_pullback_count ?? 0) >= 2
    && row.support_hold_after_demand === true
  );
}

function isReleaseLaunch(row: CandidateRow) {
  return (
    row.ema_stack_phase === "stack_thrust"
    || ["one_day_thrust", "follow_through"].includes(row.ma_cluster_phase ?? "")
    || ["trendline_breakout", "confirmed"].includes(row.rwb_squeeze_phase ?? "")
    || row.long_base_phase === "launching"
    || (row.long_base_phase === "accumulating" && hasLongBaseFootprint(row))
  );
}

function isExplosiveWatch(row: CandidateRow) {
  return row.ema_stack_phase === "early_ignition" || row.rwb_squeeze_phase === "thrusting";
}

function isLaunchFocus(row: CandidateRow) {
  return (
    isReleaseLaunch(row)
    || isExplosiveWatch(row)
    || ((row.focus_score ?? 0) >= 70 && !isLaunchTooLate(row))
  );
}

function isLaunchTriggered(row: CandidateRow) {
  return (
    ["early_ignition", "stack_thrust", "follow_through"].includes(row.ema_stack_phase ?? "")
    || ["thrusting", "trendline_breakout", "confirmed"].includes(row.rwb_squeeze_phase ?? "")
    || row.long_base_phase === "launching"
  );
}

function isLaunchTooLate(row: CandidateRow) {
  return (
    row.ema_stack_phase === "extended_leader"
    || row.ma_cluster_phase === "extended"
    || row.rwb_squeeze_phase === "extended"
    || row.long_base_phase === "extended"
    || row.actionability === "extended_too_late"
  );
}

export function LaunchSetupsView({ date }: { date: string }) {
  const router = useRouter();
  const returnHref = useCurrentReturnHref();
  const q = useQuery({ queryKey: ["candidates", date], queryFn: () => api.candidates(date) });
  const [phase, setPhase] = usePersistentState<PhaseFilter>(`scout:view:${date}:launch:phase`, "focus");
  const [preset, setPreset] = usePersistentState<Preset>(`scout:view:${date}:launch:preset`, "all");
  const [minScore, setMinScore] = usePersistentState<string>(`scout:view:${date}:launch:minScore`, "45");
  const [preferredMinPoints, setPreferredMinPoints] = usePersistentState<string>(`scout:view:${date}:launch:preferredMinPoints`, "4");
  const [slopeFilter, setSlopeFilter] = usePersistentState<SlopeFilter>(`scout:view:${date}:launch:slope`, "flat_up");

  const rows = useMemo(() => q.data ?? [], [q.data]);
  const launchRows = useMemo(
    () => rows.filter((r) =>
      (r.ema_stack_launch_score ?? 0) > 0
      || (r.ma_cluster_score ?? 0) > 0
      || (r.rwb_squeeze_score ?? 0) > 0
      || (r.long_base_score ?? 0) > 0
      || r.ma_cluster_research?.coverage === 6
      || r.primary_setup === "ema_stack_launch"
      || r.primary_setup === "ma_cluster_volume_breakout"
      || r.primary_setup === "rwb_squeeze_thrust"
      || r.primary_setup === "long_base_launch"
    ),
    [rows]
  );

  const counts = useMemo(() => {
    const out: Record<PhaseFilter, number> = {
      focus: 0,
      coil_watch: 0,
      pre_breakout: 0,
      one_day_thrust: 0,
      weak_breakout: 0,
      early_ignition: 0,
      stack_thrust: 0,
      follow_through: 0,
      extended_leader: 0,
      watch_squeeze: 0,
      thrusting: 0,
      trendline_breakout: 0,
      confirmed: 0,
      launching: 0,
      accumulating: 0,
      compression: 0,
      launch_watch: 0,
      triggered: 0,
      too_late: 0,
      all: launchRows.length,
    };
    for (const r of launchRows) {
      for (const p of uniquePhases(r.ema_stack_phase, r.ma_cluster_phase, r.rwb_squeeze_phase, r.long_base_phase)) {
        if (p && p in out) out[p as PhaseFilter] += 1;
      }
      if (isLaunchWatch(r)) out.launch_watch += 1;
      if (isLaunchTriggered(r)) out.triggered += 1;
      if (isLaunchTooLate(r)) out.too_late += 1;
      if (isLaunchFocus(r)) out.focus += 1;
    }
    return out;
  }, [launchRows]);
  const ignitionCount = launchRows.filter((row) => hasAnyPhase([row.ema_stack_phase, row.ma_cluster_phase, row.rwb_squeeze_phase, row.long_base_phase], ["early_ignition", "stack_thrust", "one_day_thrust", "thrusting", "launching"])).length;
  const coilCount = launchRows.filter((row) => hasAnyPhase([row.ema_stack_phase, row.ma_cluster_phase, row.rwb_squeeze_phase, row.long_base_phase], ["coil_watch", "pre_breakout", "watch_squeeze", "compression"])).length;
  const clearFilters = () => { setPhase("all"); setPreset("all"); setMinScore("0"); setSlopeFilter("any"); setPreferredMinPoints("0"); };
  const changePreset = (value: Preset) => { setPreset(value); setPhase("all"); if (value === "preferred_ma") setSlopeFilter("any"); };

  const filtered = useMemo(() => {
    let out = launchRows;
    if (preset === "ema_stack") out = out.filter((r) => (r.ema_stack_launch_score ?? 0) > 0);
    if (preset === "ma_cluster") out = out.filter((r) => (r.ma_cluster_score ?? 0) > 0);
    if (preset === "preferred_ma") out = out.filter((r) => r.ma_cluster_research?.coverage === 6 && r.ma_cluster_research.points != null);
    if (preset === "rwb") out = out.filter((r) => (r.rwb_squeeze_score ?? 0) > 0);
    if (preset === "long_base") out = out.filter((r) => (r.long_base_score ?? 0) > 0);
    if (preset === "watch") out = out.filter(isLaunchWatch);
    if (preset === "action") out = out.filter(isLaunchTriggered);
    if (preset === "too_late") out = out.filter(isLaunchTooLate);
    if (phase === "focus") {
      out = out.filter(isLaunchFocus);
    } else if (phase === "launch_watch") {
      out = out.filter(isLaunchWatch);
    } else if (phase === "triggered") {
      out = out.filter(isLaunchTriggered);
    } else if (phase === "too_late") {
      out = out.filter(isLaunchTooLate);
    } else if (phase !== "all") {
      out = out.filter((r) => r.ema_stack_phase === phase || r.ma_cluster_phase === phase || r.rwb_squeeze_phase === phase || r.long_base_phase === phase);
    }
    out = out.filter((r) => slopeMatches(r, slopeFilter));
    if (preset === "preferred_ma") {
      const minimum = Number(preferredMinPoints);
      return filterAndSortPreferred(out, Number.isFinite(minimum) ? Math.max(0, minimum) : 0);
    }
    const min = Number(minScore);
    if (Number.isFinite(min) && min > 0) out = out.filter((r) => launchScore(r) >= min);
    return out.slice().sort((a, b) => launchRankScore(b) - launchRankScore(a));
  }, [launchRows, minScore, phase, preferredMinPoints, preset, slopeFilter]);

  const columns = useMemo<ColumnDef<CandidateRow, unknown>[]>(
    () => [
      {
        accessorKey: "ticker",
        header: "Ticker",
        meta: { pin: true } as ScoutColumnMeta,
        cell: ({ row, table }) => {
          const r = row.original;
          return (
            <div className="flex items-center gap-2">
              <WatchStar ticker={r.ticker} />
              <Link prefetch={false} href={buildDetailHref(date, r.ticker, returnHref)} onClick={(e) => { e.stopPropagation(); saveReviewQueue(date, returnHref, table.getRowModel().rows.map((entry) => entry.original.ticker)); }} className="font-mono font-semibold text-[var(--fg)] hover:text-[var(--accent-strong)]">
                {r.ticker}
              </Link>
              <SignalBadges row={r} compact max={2} />
            </div>
          );
        },
      },
      {
        id: "phase",
        header: "Phase",
        cell: ({ row }) => {
          const p = launchPhase(row.original, preset) ?? "coil_watch";
          const variant = isReleaseLaunch(row.original) ? "green" : isExplosiveWatch(row.original) ? "yellow" : isLaunchTooLate(row.original) ? "red" : "neutral";
          return <Badge variant={variant} title={PHASE_TOOLTIPS[p]}>{PHASE_LABELS[p] ?? p.replace(/_/g, " ")}</Badge>;
        },
      },
      {
        id: "launch_score",
        accessorFn: launchScore,
        header: "Launch",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => <span className="inline-block rounded px-1.5 py-0.5 font-semibold tnum" style={scoreHeatStyle(getValue() as number)}>{fmtScore(getValue() as number)}</span>,
      },
      { accessorKey: "focus_score", header: "Focus", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "ema_stack_launch_score", header: () => <span title={METRIC_TOOLTIPS.ema_stack_launch}>EMA stack</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "ma_cluster_score", header: () => <span title={METRIC_TOOLTIPS.ma_cluster_volume_breakout}>MA cluster</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      {
        id: "research_score",
        accessorFn: (row) => row.ma_cluster_research?.score ?? null,
        header: () => <span title="Experimental preference fit, not a win probability or confirmed edge.">Preferred</span>,
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ row }) => {
          const profile = row.original.ma_cluster_research;
          return profile?.score != null && profile.points != null
            ? <span className="font-semibold tnum">{profile.score.toFixed(1)} <span className="text-[var(--fg-faint)]">({profile.points}/6)</span></span>
            : <span className="text-[var(--fg-faint)]" title="Research score nije dostupan">-</span>;
        },
      },
      {
        id: "research_archetype",
        accessorFn: (row) => row.ma_cluster_research?.archetype ?? null,
        header: "Archetype",
        cell: ({ row }) => <Badge variant="neutral" title="Explanatory morphology; it does not change the score.">{archetypeLabel(row.original.ma_cluster_research?.archetype)}</Badge>,
      },
      { id: "pattern_risk", accessorFn: (row) => preferredMetric(row, "pattern_risk_pct"), header: "Pattern risk", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { id: "signal_range_atr", accessorFn: (row) => preferredMetric(row, "signal_range_atr20"), header: "Range/ATR", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => { const value = getValue() as number | null; return value != null ? value.toFixed(2) : "-"; } },
      { id: "prior_high_distance", accessorFn: (row) => preferredMetric(row, "distance_to_prior_52w_high_pct"), header: "Prior high", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { accessorKey: "rwb_squeeze_score", header: () => <span title={METRIC_TOOLTIPS.rwb_squeeze}>RWB</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { accessorKey: "long_base_score", header: () => <span title={METRIC_TOOLTIPS.long_base}>Long base</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { id: "launch_band_width", accessorFn: (row) => launchBandWidth(row, preset), header: () => <span title="EMA/RWB band width used by the active launch setup. Lower means tighter compression.">Band width</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { id: "launch_short_width", accessorFn: (row) => launchShortWidth(row, preset), header: () => <span title="Short-term EMA group width. Lower means the fast group is tightly coiled.">Short width</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { id: "launch_long_width", accessorFn: (row) => launchLongWidth(row, preset), header: () => <span title="Long-term EMA group width. Lower means the slow group is tightly coiled.">Long width</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      {
        accessorKey: "launch_30w_slope_state",
        header: "30W",
        cell: ({ row }) => {
          const state = launchSlopeState(row.original);
          return <Badge variant={slopeVariant(state)}>{state.replace(/_/g, " ")}</Badge>;
        },
      },
      { accessorKey: "launch_30w_slope_pct", header: "30W slope", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      { id: "launch_rel_volume", accessorFn: (row) => launchRelVolume(row, preset), header: () => <span title="Relative weekly volume on the current launch/thrust bar. For RWB rows this uses RWB thrust volume; for EMA Stack rows it uses EMA stack ignition volume.">Rel vol</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => {
        const v = getValue() as number | null;
        return <span style={{ color: v != null && v >= 1.5 ? "var(--green)" : undefined }}>{v != null ? v.toFixed(2) : "-"}</span>;
      } },
      { id: "launch_close_location", accessorFn: (row) => launchCloseLocation(row, preset), header: () => <span title="Where the weekly close sits in its high/low range. Higher means stronger thrust quality.">Close loc</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => {
        const v = getValue() as number | null;
        return <span style={{ color: v != null && v >= 0.65 ? "var(--green)" : undefined }}>{v != null ? v.toFixed(2) : "-"}</span>;
      } },
      { id: "launch_pressure", accessorFn: (row) => launchPressure(row, preset), header: () => <span title="Prior high-volume thrust attempts or pressure score before the current launch.">Pressure</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtScore(getValue() as number | null) },
      { id: "launch_extension", accessorFn: (row) => launchExtension(row, preset), header: () => <span title="Extension above the relevant EMA/RWB stack. Too high means the launch may already be late.">Ext</span>, meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPct(getValue() as number | null) },
      {
        accessorKey: "rs_rating",
        header: "RS",
        meta: { align: "right" } as ScoutColumnMeta,
        cell: ({ getValue }) => {
          const v = getValue() as number | null;
          return <span className="font-semibold" style={{ color: rsRatingColor(v) }}>{v != null ? Math.round(v) : "-"}</span>;
        },
      },
      { accessorKey: "price", header: "Price", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => fmtPrice(getValue() as number | null) },
      { accessorKey: "avg_dollar_volume_50d", header: "$Vol", meta: { align: "right" } as ScoutColumnMeta, cell: ({ getValue }) => <span className="text-[var(--fg-muted)]">{fmtDollarVol(getValue() as number | null)}</span> },
      { accessorKey: "primary_setup", header: "Setup", cell: ({ getValue }) => {
        const setup = getValue() as string | null;
        return <span className="text-[var(--fg-muted)]" title={setupTooltip(setup)}>{setupLabel(setup)}</span>;
      } },
      {
        id: "status",
        header: "Status",
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex items-center gap-1.5">
            <Badge variant={actionabilityVariant(row.original.actionability)}>{row.original.actionability.replace(/_/g, " ")}</Badge>
            <TradeStatusBadge tradePlan={row.original.trade_plan} compact />
          </div>
        ),
      },
    ],
    [date, preset, returnHref]
  );

  const segments: Segment<PhaseFilter>[] = [
    { id: "focus", label: "Focus", count: counts.focus, tone: "accent", title: PHASE_TOOLTIPS.focus },
    { id: "launch_watch", label: "Watch", count: counts.launch_watch, title: PHASE_TOOLTIPS.launch_watch },
    { id: "triggered", label: "Triggered", count: counts.triggered, tone: "green", title: PHASE_TOOLTIPS.triggered },
    { id: "stack_thrust", label: "Stack Thrust", count: counts.stack_thrust, tone: "green", title: PHASE_TOOLTIPS.stack_thrust },
    { id: "early_ignition", label: "Early Ignition", count: counts.early_ignition, tone: "yellow", title: PHASE_TOOLTIPS.early_ignition },
    { id: "coil_watch", label: "Coil", count: counts.coil_watch, title: PHASE_TOOLTIPS.coil_watch },
    { id: "pre_breakout", label: "MA Watch", count: counts.pre_breakout, title: PHASE_TOOLTIPS.pre_breakout },
    { id: "one_day_thrust", label: "MA Thrust", count: counts.one_day_thrust, tone: "green", title: PHASE_TOOLTIPS.one_day_thrust },
    { id: "weak_breakout", label: "MA Weak", count: counts.weak_breakout, tone: "yellow", title: PHASE_TOOLTIPS.weak_breakout },
    { id: "watch_squeeze", label: "RWB Watch", count: counts.watch_squeeze, title: PHASE_TOOLTIPS.watch_squeeze },
    { id: "thrusting", label: "RWB Thrust", count: counts.thrusting, tone: "yellow", title: PHASE_TOOLTIPS.thrusting },
    { id: "trendline_breakout", label: "Trendline", count: counts.trendline_breakout, tone: "green", title: PHASE_TOOLTIPS.trendline_breakout },
    { id: "confirmed", label: "Confirmed", count: counts.confirmed, tone: "green", title: PHASE_TOOLTIPS.confirmed },
    { id: "launching", label: "Long Base", count: counts.launching, tone: "green", title: PHASE_TOOLTIPS.launching },
    { id: "accumulating", label: "LB Accum", count: counts.accumulating, tone: "accent", title: PHASE_TOOLTIPS.accumulating },
    { id: "too_late", label: "Too Late", count: counts.too_late, tone: "red", title: PHASE_TOOLTIPS.too_late },
    { id: "all", label: "All", count: counts.all, title: PHASE_TOOLTIPS.all },
  ];
  const presetOptions: DropdownOption<Preset>[] = [
    { value: "all", label: "All launch setups" },
    { value: "ema_stack", label: "EMA Stack Launch", title: METRIC_TOOLTIPS.ema_stack_launch },
    { value: "ma_cluster", label: "MA Cluster Breakout", title: METRIC_TOOLTIPS.ma_cluster_volume_breakout },
    { value: "preferred_ma", label: "Preferred MA", title: "Experimental six-component preference fit; not a production rank or confirmed edge." },
    { value: "rwb", label: "RWB Squeeze Thrust", title: METRIC_TOOLTIPS.rwb_squeeze },
    { value: "long_base", label: "Long Base Launch", title: METRIC_TOOLTIPS.long_base },
    { value: "watch", label: "Launch Watch" },
    { value: "action", label: "Triggered only" },
    { value: "too_late", label: "Too late" },
  ];
  const scoreOptions: DropdownOption<string>[] = [
    { value: "45", label: "Launch score >= 45" },
    { value: "60", label: "Launch score >= 60" },
    { value: "70", label: "Launch score >= 70" },
    { value: "0", label: "Any score" },
  ];
  const preferredScoreOptions: DropdownOption<string>[] = [
    { value: "0", label: "Any research score" },
    { value: "3", label: "Research points >= 3" },
    { value: "4", label: "Research points >= 4" },
    { value: "5", label: "Research points >= 5" },
  ];
  const slopeOptions: DropdownOption<SlopeFilter>[] = [
    { value: "flat_up", label: "Flat or up 30W" },
    { value: "upward", label: "Upward 30W only" },
    { value: "flat", label: "Flat 30W only" },
    { value: "downward", label: "Downward 30W only" },
    { value: "any", label: "Any 30W slope" },
  ];

  return (
    <div className="flex flex-col overflow-hidden md:overflow-auto h-[calc(var(--scout-viewport-h)-var(--topbar-h)-var(--preview-banner-h))]">
      <MobileListControls title="Launch Setups" count={filtered.length} summary={presetOptions.find((option) => option.value === preset)?.label} activeCount={Number(phase !== "all") + Number(preset !== "all") + Number(slopeFilter !== "any") + Number(preset === "preferred_ma" ? preferredMinPoints !== "0" : minScore !== "0")} controls={<>
      <div className="px-4 sm:px-6 pt-4">
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <h1 className="text-lg font-semibold tracking-tight">Launch Setups</h1>
          <span className="text-xs font-mono text-[var(--fg-faint)]">{displayRunLabel(date)}</span>
        </div>
        {q.isLoading ? (
          <KpiSkeleton count={4} />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <KpiCard label="Launch setups" value={launchRows.length} icon={Zap} tone="accent" />
            <KpiCard label="Ignitions" value={ignitionCount} sub="Unique stocks" icon={Flame} tone="green" />
            <KpiCard label="Coils" value={coilCount} sub="Unique stocks" icon={Layers} />
            <KpiCard label="Shown" value={filtered.length} icon={Gauge} />
          </div>
        )}
      </div>

      <div className="px-4 sm:px-6 py-3 flex items-center gap-3 flex-wrap">
        <SegmentedControl segments={segments} value={phase} onChange={setPhase} />
        <Dropdown value={preset} options={presetOptions} onChange={changePreset} />
        {preset === "preferred_ma"
          ? <Dropdown value={preferredMinPoints} options={preferredScoreOptions} onChange={setPreferredMinPoints} />
          : <Dropdown value={minScore} options={scoreOptions} onChange={setMinScore} />}
        <Dropdown value={slopeFilter} options={slopeOptions} onChange={setSlopeFilter} />
        <button type="button" onClick={clearFilters} className="min-h-9 px-2 text-xs text-[var(--fg-muted)] underline">Clear filters</button>
        <span className="ml-auto text-[11px] text-[var(--fg-faint)]" title={METRIC_TOOLTIPS.ema_stack_launch}>
          EMA coil + high-volume launch
        </span>
      </div>

      </>}>
      <div className="flex min-h-0 md:min-h-[320px] flex-1 flex-col">
      {q.isLoading ? (
        <TableSkeleton rows={12} cols={10} />
      ) : q.error ? (
        <ErrorState message={String(q.error)} onRetry={() => q.refetch()} />
      ) : (
        <DataTable<CandidateRow>
          chartGrid={{ date, scope: "launch" }}
          data={filtered}
          columns={columns}
          initialSort={[{ id: preset === "preferred_ma" ? "research_score" : "focus_score", desc: true }]}
          enableSmartSort
          storageKey={`launch:${date}:${preset}`}
          getRowId={(r) => r.ticker}
          onRowClick={(r, orderedRows) => { saveReviewQueue(date, returnHref, orderedRows.map((row) => row.ticker)); router.push(buildDetailHref(date, r.ticker, returnHref)); }}
          rowClassName={(r) => (launchRankScore(r) >= 70 ? "row-best" : undefined)}
          emptyState={<EmptyState title="No launch setups here" hint="Lower the score filter or switch presets." action={<button type="button" onClick={clearFilters} className="min-h-11 px-3 text-xs text-[var(--accent-strong)] underline">Clear filters</button>} />}
        />
      )}
      </div>
      </MobileListControls>
    </div>
  );
}
