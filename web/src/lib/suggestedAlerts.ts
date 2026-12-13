import type { PriceAlert, ScreenAlert } from "./alerts";
import type { FilterCondition, FilterGroup } from "./screener/filters";
import type { CandidateRow } from "./types";

export const SUGGESTED_ALERT_PREFIX = "suggestion:";

export type SuggestedAlertDefinition =
  | {
      id: string;
      code: string;
      kind: "price";
      label: string;
      description: string;
      alert: PriceAlert;
    }
  | {
      id: string;
      code: string;
      kind: "screen";
      label: string;
      description: string;
      alert: ScreenAlert;
    };

function cleanCode(code: string) {
  return code.trim().toLowerCase();
}

export function suggestionAlertId(ticker: string, code: string) {
  return `${SUGGESTED_ALERT_PREFIX}${ticker.toUpperCase()}:${cleanCode(code)}`;
}

export function isSuggestedAlertId(id?: string | null) {
  return Boolean(id?.startsWith(SUGGESTED_ALERT_PREFIX));
}

function cond(id: string, field: string, op: FilterCondition["op"], extra: Omit<FilterCondition, "id" | "field" | "op"> = {}): FilterCondition {
  return { id, field, op, ...extra };
}

function group(id: string, logic: FilterGroup["logic"], conditions: FilterCondition[] = [], groups: FilterGroup[] = []): FilterGroup {
  return { id, logic, conditions, groups };
}

function tickerScopedFilter(ticker: string, code: string, conditions: FilterCondition[] = [], groups: FilterGroup[] = []): FilterGroup {
  const safeCode = cleanCode(code).replace(/[^a-z0-9_]+/g, "_");
  return group(
    `sugg_${safeCode}`,
    "ALL",
    [cond(`sugg_${safeCode}_ticker`, "ticker", "in", { values: [ticker.toUpperCase()] }), ...conditions],
    groups
  );
}

function screen(
  row: CandidateRow,
  code: string,
  label: string,
  description: string,
  conditions: FilterCondition[] = [],
  groups: FilterGroup[] = []
): SuggestedAlertDefinition {
  const id = suggestionAlertId(row.ticker, code);
  return {
    id,
    code,
    kind: "screen",
    label,
    description,
    alert: {
      id,
      name: `Suggested: ${row.ticker} ${label}`,
      filter: tickerScopedFilter(row.ticker, code, conditions, groups),
      enabled: true,
    },
  };
}

export function buildSuggestedAlert(row: CandidateRow, rawCode: string): SuggestedAlertDefinition | null {
  const code = cleanCode(rawCode);
  const id = suggestionAlertId(row.ticker, code);
  const priceCross = /^price_crosses_([0-9.]+)$/.exec(code);
  if (priceCross) {
    const price = Number(priceCross[1]);
    if (!Number.isFinite(price)) return null;
    return {
      id,
      code,
      kind: "price",
      label: `Break above ${price.toFixed(2)}`,
      description: "Fires after a scan when the latest close crosses up through the trigger level.",
      alert: {
        id,
        name: `Suggested: ${row.ticker} break above ${price.toFixed(2)}`,
        ticker: row.ticker,
        price,
        operator: "crossing_up",
        enabled: true,
      },
    };
  }

  const stage2Breakout = /^stage2_breakout_above_([0-9.]+)$/.exec(code);
  if (stage2Breakout) {
    const price = Number(stage2Breakout[1]);
    if (!Number.isFinite(price)) return null;
    return {
      id,
      code,
      kind: "price",
      label: `Stage 2 above ${price.toFixed(2)}`,
      description: "Fires after a scan when price crosses up through the Stage 1 resistance/breakout zone.",
      alert: {
        id,
        name: `Suggested: ${row.ticker} Stage 2 above ${price.toFixed(2)}`,
        ticker: row.ticker,
        price,
        operator: "crossing_up",
        enabled: true,
      },
    };
  }

  const closeBelow = /^close_below_([0-9.]+)$/.exec(code);
  if (closeBelow) {
    const price = Number(closeBelow[1]);
    if (!Number.isFinite(price)) return null;
    return {
      id,
      code,
      kind: "price",
      label: `Strukturna invalidacija ispod ${price.toFixed(2)}`,
      description: "Fires after a scan when the latest close is below the structural invalidation level. This is not a tactical sizing stop.",
      alert: {
        id,
        name: `Suggested: ${row.ticker} structural invalidation below ${price.toFixed(2)}`,
        ticker: row.ticker,
        price,
        operator: "less_than",
        enabled: true,
      },
    };
  }

  const rangeLowTouch = /^range_low_touch_([0-9.]+)$/.exec(code);
  if (rangeLowTouch) {
    const price = Number(rangeLowTouch[1]);
    if (!Number.isFinite(price)) return null;
    return {
      id,
      code,
      kind: "price",
      label: `Range low touch ${price.toFixed(2)}`,
      description: "Fires after a scan when price touches the Stage 1 support/low-of-range area.",
      alert: {
        id,
        name: `Suggested: ${row.ticker} range low touch ${price.toFixed(2)}`,
        ticker: row.ticker,
        price,
        operator: "touch",
        enabled: true,
      },
    };
  }

  switch (code) {
    case "accumulation_phase_improves":
      return screen(row, code, "Accumulation improves", "Fires when the ticker advances into transitioning or breakout-ready accumulation.", [
        cond("accum_phase", "accumulation_phase", "in", { values: ["transitioning", "breakout_ready"] }),
      ]);
    case "stage1_to_stage2_confirmation":
      return screen(
        row,
        code,
        "Stage 2 confirmation",
        "Fires when the ticker becomes near/actionable in a leadership or Stage-2 style setup.",
        [cond("stage2_actionability", "actionability", "in", { values: ["near_actionable", "actionable_now"] })],
        [
          group("stage2_style", "ANY", [
            cond("stage2_setup", "primary_setup", "in", { values: ["weinstein", "minervini", "high_rs", "long_base_launch"] }),
            cond("stage2_long_base", "long_base_phase", "in", { values: ["launching"] }),
            cond("stage2_accum", "accumulation_phase", "in", { values: ["breakout_ready"] }),
          ]),
        ]
      );
    case "secular_recovery_stage2_confirmation":
      return screen(
        row,
        code,
        "Secular Stage 2 confirmation",
        "Fires when this recovery base becomes Stage 2 or enters a near/actionable Stage-2 style setup.",
        [],
        [
          group("secular_stage2_any", "ANY", [
            cond("secular_weinstein_stage2", "weinstein_stage", "eq", { value: 2 }),
          ], [
            group("secular_actionable_stage2_style", "ALL", [
              cond("secular_stage2_actionability", "actionability", "in", { values: ["near_actionable", "actionable_now"] }),
            ], [
              group("secular_stage2_style", "ANY", [
                cond("secular_stage2_setup", "primary_setup", "in", { values: ["weinstein", "minervini", "high_rs", "long_base_launch"] }),
                cond("secular_long_base_launch", "long_base_phase", "in", { values: ["launching"] }),
                cond("secular_accum_ready", "accumulation_phase", "in", { values: ["breakout_ready"] }),
              ]),
            ]),
          ]),
        ]
      );
    case "secular_recovery_rvol_thrust":
      return screen(
        row,
        code,
        "Secular RVOL thrust",
        "Fires when the recovery base shows weekly/daily relative-volume expansion or launch-thrust behavior.",
        [],
        [
          group("secular_rvol_any", "ANY", [
            cond("secular_weekly_rvol", "weekly_breakout_rvol", "gte", { value: 1.5 }),
            cond("secular_daily_headsup", "daily_rvol_headsup", "is_true"),
            cond("secular_volume_ratio", "volume_ratio_50d", "gte", { value: 1.5 }),
            cond("secular_rwb_thrust", "rwb_squeeze_phase", "in", { values: ["thrusting", "trendline_breakout", "confirmed"] }),
            cond("secular_ema_thrust", "ema_stack_phase", "in", { values: ["early_ignition", "stack_thrust", "follow_through"] }),
          ]),
        ]
      );
    case "long_base_launch_transition":
      return screen(row, code, "Long-base launch", "Fires when the long base transitions into launch mode.", [
        cond("long_base_phase", "long_base_phase", "in", { values: ["launching"] }),
      ]);
    case "crash_base_weekly_trendline_breakout":
      return screen(row, code, "Crash-base trendline", "Fires on the tier-1 crash-base trendline breakout alert.", [
        cond("crash_tier1", "special_alert_level", "in", { values: ["tier1_trendline_breakout"] }),
      ]);
    case "crash_base_daily_rvol_headsup":
      return screen(row, code, "Crash-base RVOL", "Fires on the tier-2 crash-base daily relative-volume heads-up.", [
        cond("crash_tier2", "special_alert_level", "in", { values: ["tier2_daily_rvol_headsup"] }),
      ]);
    case "crash_base_low_volume_pullback":
      return screen(row, code, "Crash-base dry pullback", "Fires on the tier-3 low-volume pullback alert.", [
        cond("crash_tier3", "special_alert_level", "in", { values: ["tier3_low_volume_pullback"] }),
      ]);
    case "rwb_squeeze_volume_thrust":
      return screen(row, code, "RWB thrust", "Fires when the RWB squeeze resolves into a high-volume thrust.", [
        cond("rwb_phase", "rwb_squeeze_phase", "in", { values: ["thrusting", "trendline_breakout", "confirmed"] }),
      ]);
    case "rwb_squeeze_thrust_confirmation":
      return screen(row, code, "RWB confirmation", "Fires when the RWB thrust reaches confirmation or clears trendline context.", [
        cond("rwb_confirm", "rwb_squeeze_phase", "in", { values: ["trendline_breakout", "confirmed"] }),
      ]);
    case "ema_stack_ignition_thrust":
      return screen(row, code, "EMA ignition", "Fires when the EMA stack leaves coil-watch and starts thrusting.", [
        cond("ema_ignition", "ema_stack_phase", "in", { values: ["early_ignition", "stack_thrust", "follow_through"] }),
      ]);
    case "ema_stack_launch_follow_through":
      return screen(row, code, "EMA follow-through", "Fires when the EMA stack launch holds follow-through.", [
        cond("ema_follow", "ema_stack_phase", "in", { values: ["stack_thrust", "follow_through"] }),
      ]);
    case "volume_expansion_after_dryup":
      return screen(row, code, "Volume after dry-up", "Fires when volume expands after dry-up near the pivot.", [
        cond("volume_expansion", "volume_ratio_50d", "gte", { value: 1.3 }),
      ]);
    case "fresh_ema10_20_cross":
      return screen(row, code, "Fresh EMA 10/20 cross", "Fires when the ticker appears as an EMA-cross setup.", [
        cond("ema_cross_setup", "primary_setup", "in", { values: ["ema_cross"] }),
      ]);
    case "rs_line_52w_high":
      return screen(row, code, "RS line new high", "Fires when the RS line is at a 52-week high.", [
        cond("rs_line_high", "rs_line_at_52w_high", "is_true"),
      ]);
    default:
      return null;
  }
}

export function buildSuggestedAlerts(row: CandidateRow) {
  return row.alert_suggestions.map((code) => buildSuggestedAlert(row, code)).filter((x): x is SuggestedAlertDefinition => x != null);
}
