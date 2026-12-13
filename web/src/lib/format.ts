import { SETUP_HELP_BY_KEY } from "./helpText";

export const fmtPrice = (v: number | null | undefined) =>
  v == null || !isFinite(v) ? "—" : `$${v.toFixed(2)}`;

export const fmtPct = (v: number | null | undefined, digits = 1) =>
  v == null || !isFinite(v) ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(digits)}%`;

export const fmtScore = (v: number | null | undefined) =>
  v == null || !isFinite(v) ? "—" : v.toFixed(1);

export const fmtDollarVol = (v: number | null | undefined) => {
  if (v == null || !isFinite(v)) return "—";
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  if (v >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
  return `$${v.toFixed(0)}`;
};

const SETUP_LABELS: Record<string, string> = {
  glb: "GLB",
  minervini: "Minervini",
  tight_breakout: "Tight Breakout",
  weinstein: "Weinstein",
  high_rs: "High RS",
  ema_cross: "EMA Cross",
  guppy: "Guppy",
  rwb_squeeze_thrust: "RWB Squeeze Thrust",
  ema_stack_launch: "EMA Stack Launch",
  ma_cluster_volume_breakout: "MA Cluster Breakout",
  accumulation_base: "Accumulation",
  long_base_launch: "Long Base Launch",
  crash_base_stage1: "Crash Base",
};

export const setupLabel = (s: string | null | undefined) => {
  if (!s) return "—";
  if (SETUP_LABELS[s]) return SETUP_LABELS[s];
  return s
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
};

export const setupTooltip = (s: string | null | undefined) => {
  if (!s) return undefined;
  return SETUP_HELP_BY_KEY[s]?.text;
};

const ACTIONABILITY_LABELS: Record<string, string> = {
  actionable_now: "Actionable",
  near_actionable: "Near",
  forming: "Forming",
  watch: "Watch",
  extended_too_late: "Extended",
  not_valid: "Not valid",
  excluded: "Excluded",
  stage_only: "Stage-only",
};

export const actionabilityLabel = (a: string | null | undefined) => {
  if (!a) return "—";
  return ACTIONABILITY_LABELS[a] ?? a.replace(/_/g, " ");
};

export const fmtShares = (v: number | null | undefined) => {
  if (v == null || !isFinite(v)) return "—";
  if (v >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)}K`;
  return `${v.toFixed(0)}`;
};

const num = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

const breadthLine = (breadth: Record<string, unknown> | undefined): string | null => {
  if (!breadth) return null;
  const state = (breadth.state as string | undefined) ?? "unknown";
  const sampleSize = num(breadth.sample_size);
  if (state === "unknown" && sampleSize == null) return null;
  const pct50 = num(breadth.pct_above_sma50);
  const pct200 = num(breadth.pct_above_sma200);
  const adv = num(breadth.advancers_pct);
  return [
    `Breadth: ${state}`,
    pct50 != null ? `${pct50.toFixed(1)}% >50SMA` : null,
    pct200 != null ? `${pct200.toFixed(1)}% >200SMA` : null,
    adv != null ? `${adv.toFixed(1)}% adv` : null,
    sampleSize != null ? `${sampleSize} names` : null,
    breadth.low_confidence === true ? "low confidence" : null,
  ]
    .filter(Boolean)
    .join(" · ");
};

export const regimeSubLabel = (regime: Record<string, unknown> | undefined): string | undefined => {
  if (!regime) return undefined;
  const guppy = regime.guppy_state as string | undefined;
  const breadth = regime.breadth as Record<string, unknown> | undefined;
  const breadthState = breadth?.state as string | undefined;
  const parts = [
    guppy,
    breadthState && breadthState !== "unknown" ? `breadth ${breadthState}` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
};

/** Multi-line breakdown of the market regime, for a hover tooltip — mirrors the
 *  market-stress tooltip so the Regime indicator is just as informative on hover. */
export const regimeTooltip = (regime: Record<string, unknown> | undefined): string | undefined => {
  if (!regime) return undefined;
  const state = ((regime.state as string) ?? "unknown").replace(/_/g, " ");
  const indexLine = (label: string, ix: Record<string, unknown> | undefined): string | null => {
    if (!ix || ix.available === false) return null;
    const sma50 = ix.above_sma50 === true ? "↑50" : ix.above_sma50 === false ? "↓50" : "·50";
    const sma200 = ix.above_sma200 === true ? "↑200" : ix.above_sma200 === false ? "↓200" : "·200";
    const dist = ix.distance_above_sma50_pct != null ? ` (${Number(ix.distance_above_sma50_pct).toFixed(1)}% vs 50)` : "";
    const dd = ix.distribution_days != null ? ` · ${ix.distribution_days} dist` : "";
    return `${label}: ${sma50} ${sma200}${dist}${dd}`;
  };
  const guppy = regime.guppy_state as string | undefined;
  const rlc = regime.rlc as number | undefined;
  const bottoming = regime.bottoming_watch === true;
  const maxDist = regime.max_distribution_days as number | undefined;
  const distPressure = regime.distribution_pressure_count as number | undefined;
  const breadth = regime.breadth as Record<string, unknown> | undefined;
  return [
    `Regime: ${state}`,
    (regime.summary as string) || null,
    guppy ? `Guppy: ${guppy}${rlc != null ? ` (RLC ${rlc})` : ""}${bottoming ? " · bottoming watch" : ""}` : null,
    breadthLine(breadth),
    indexLine("SPY", regime.spy as Record<string, unknown> | undefined),
    indexLine("QQQ", regime.qqq as Record<string, unknown> | undefined),
    maxDist != null ? `Max distribution days: ${maxDist}${distPressure ? ` · ${distPressure} index(es) pressured` : ""}` : null,
  ]
    .filter(Boolean)
    .join("\n");
};

// Plain-English explanations for each metric — shown as tooltips so a
// non-programmer can read the screener without a glossary.
export const METRIC_TOOLTIPS: Record<string, string> = {
  rs_rating:
    "Relative Strength Rating (1–99): how this stock's momentum ranks vs the whole scanned universe. 80+ = leadership (IBD-style).",
  pocket_pivot:
    "Pocket pivot: an up-day whose volume exceeds the biggest down-day volume of the prior 10 days — an early institutional accumulation footprint (Morales/Kacher).",
  up_down_vol:
    "Up/Down volume ratio (50d): volume on up-days ÷ down-days. Above 1.0 = accumulation (smart money buying).",
  insider_buying: "Recent open-market insider purchases — a conviction signal.",
  float_shares: "Tradable float. A smaller float tends to produce sharper, faster moves.",
  short_pct_float: "Short interest as % of float. High values mean squeeze potential but also crowded risk.",
  regime:
    "Market regime from SPY/QQQ trend + distribution days. Momentum setups work best in a confirmed uptrend; rankings lean gently in weaker markets.",
  guppy:
    "Guppy (Eric Wish RWB/BWR): short EMAs (3–15) vs long EMAs (30–60). RWB = short above long, fanned = uptrend. BWR = downtrend. Compression = transition/warning.",
  bottoming:
    "Bottoming watch: market is down but the short Guppy group is turning up and climbing into the long group — an early 'tide may be turning' tell. Not a confirmed uptrend.",
  stress:
    "Weekly market-stress level (0-3) from weekly RSI(14) + VIX + High-Yield credit spread. 0 calm · 1 bull-market reset · 2 cyclical bear · 3 systemic panic.",
  forming:
    "Forming: the setup is taking shape but the trigger hasn't fired yet (price approaching the pivot, or an early pocket pivot). Catch it before the breakout.",
  stage:
    "Range-first Weinstein stage. Stage 1/3 are trading ranges around the 30-week SMA; Stage 2 needs a resistance breakout, ideally on volume; Stage 4 starts after support breaks and can be shortable.",
  stage_quality:
    "How strongly the name fits the stage it was put in — not how good the stock is. Stage 1/3 rewards a real support/resistance box, repeated touches, whipsaws around the 30-week SMA and a clear origin; Stage 2/4 rewards confirmed breakout/breakdown context. Measured on 2016+ held-out dates it runs the other way to the outcome in five of seven substages (1C −0.66, 1B −0.41, 4B −0.40, 3B −0.27, 2B −0.18), because exemplifying a bad base more clearly is still a bad base. Do not sort by it expecting the best names on top.",
  stage_trade_bias:
    "Practical bias from the stage: Long Watch/Trigger, Short Watch/Trigger, Neutral Range, or Avoid when too extended.",
  stage_range_state:
    "Where price sits relative to the detected weekly range: inside the box, breaking above resistance, breaking below support, or already trending outside the box.",
  stage_range_touches:
    "Number of separated weekly close clusters near detected support and resistance. More touches usually means a more meaningful box.",
  stage_short_quality:
    "Short quality for Stage 3/4: support break, falling/flat 30-week SMA, weak relative strength, weak rally into resistance, and not too extended down.",
  mansfield:
    "Mansfield Relative Strength: the stock's price/benchmark ratio vs its own 52-week average. Above 0 = outperforming the market (confirms Stage 2 leadership); below 0 = lagging.",
  ext_vs_30w:
    "Extension vs the 30-week SMA (%). How far price sits above (+) or below (−) the long-term trend line. Large positive = extended; near 0 = hugging the MA (base/top).",
  dist_52w:
    "Distance to the 52-week high (%). 0 = at new highs; more negative = further below the yearly peak.",
  ma_direction:
    "Direction of the 30-week SMA: ↑ rising (healthy uptrend), ↓ falling (downtrend), → flat (basing or topping).",
  confidence:
    "How clearly the stock fits its assigned stage (0–100%). Lower when there's no benchmark/RS confirmation or the trend is ambiguous.",
  weeks_in_stage:
    "Weeks the price has held above the 30-week SMA (a freshness/durability cue). A brand-new Stage 2 is prime; a Stage that has run for many months may be late.",
  accumulation_score:
    "Accumulation score: combined footprint, base quality, SMA compression, and Stage 1 to 2 transition context. 70+ is a high-conviction base.",
  footprint:
    "Institutional footprint score: repeated high-volume up-days, up/down volume, pocket pivots, and dry-up after demand inside the base.",
  base_quality:
    "Base quality: longer controlled base, reasonable depth, higher lows, and not wide-and-loose.",
  sma_compression:
    "SMA compression: spread between the 10, 20, and 50-day moving averages as a % of price. Lower means price action is coiling.",
  long_base:
    "Long Base Launch: long weekly/monthly base with high-relative-volume demand weeks, quiet pullbacks, supply dry-up near pivot, and Guppy compression resolving upward.",
  crash_base:
    "Crash Base Stage 1: 60%+ post-crash drawdown, 1-3 year base, repeated resistance/trendline attempts, high-RVOL accumulation, quiet pullbacks, and 5-year trendline breakout alerts.",
  rwb_squeeze:
    "RWB Squeeze Thrust: short and long GMMA/RWB EMA bands are tight around a flat/rising 30-week SMA, then price thrusts above the band on high relative volume. Thrusting is explosive-watch until weekly calibration confirms enough samples.",
  rwb_band_width:
    "Weekly RWB band width: spread from the lowest to highest short/long GMMA EMA as a % of price. Lower means stronger compression.",
  rwb_thrust:
    "RWB thrust: current weekly up-move through/above the GMMA band, judged by relative volume and close location.",
  rwb_prior_attempts:
    "Prior RWB thrust attempts: earlier high-volume tries through the EMA band. Useful as pressure/absorption evidence, not a standalone buy trigger.",
  ema_stack_launch:
    "EMA Stack Launch: broader AEVA/CVNA-style ranking for recent EMA coil, short/long EMA compression, high-volume ignition, and extension risk. Stack Thrust is the current release-grade phase; Early Ignition is watch-only.",
  ma_cluster_volume_breakout:
    "Daily EMA10/20 and SMA50/150/200 compression followed by a high-volume breakout. The cluster is measured on the prior bar and the breakout day is excluded from RVOL20.",
  ema_stack_coil:
    "Recent coil: the best short/long EMA stack compression found in the recent weekly lookback, with recency weighting.",
  ema_stack_thrust:
    "EMA stack thrust: high-relative-volume weekly move through the short/long EMA stack, with close location and recent-high confirmation.",
  stack_thrust:
    "Stack Thrust: EMA stack/coil has resolved upward with a high-volume thrust. This is the strongest calibrated launch phase so far.",
  early_ignition:
    "Early Ignition: high-potential first thrust from a coil. Interesting for alerts/watchlist, but still low-sample in current backtests.",
  extended_leader:
    "Extended Leader: the move proves strength, but the stock is usually too far above the launch area for a fresh entry.",
  rwb_thrust_watch:
    "RWB Thrust: explosive high-volume move above a tight GMMA/RWB band. Keep as watch/alert until weekly sample confirms edge.",
  demand_supply:
    "Demand/Supply ratio: weekly volume on constructive high-volume up weeks divided by supply volume in the base. Useful only with price direction and support context.",
  dryup_near_pivot:
    "Dry-up near pivot: recent weekly relative volume is quiet while price holds near the base ceiling, often just before demand returns.",
};
