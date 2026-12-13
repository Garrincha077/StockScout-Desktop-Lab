export const NAV_HELP = [
  {
    key: "dashboard",
    label: "Dashboard",
    text: "Start with early weekly bases, inspect daily timing, then review Focus and the separate momentum lane.",
  },
  {
    key: "etfs",
    label: "ETFs",
    text: "ETF stage and RS review. Each cohort shows its own source date; ETF RS percentiles belong to the ETF cohort.",
  },
  {
    key: "screener",
    label: "Screener",
    text: "Full candidate pool for score, RS, setup, status, sorting, filters and saved screens.",
  },
  {
    key: "swing-trade",
    label: "Swing Trade",
    text: "Separate end-of-day swing screens across the full stock universe. Inspect volume thrusts, daily strength, yearly doubles and new highs with explicit data coverage.",
  },
  {
    key: "accumulation",
    label: "Accumulation",
    text: "Bases with demand footprints, dry-up, long-base prep and Stage 1 to 2 context.",
  },
  {
    key: "crash-bases",
    label: "Crash Bases",
    text: "Multi-year post-crash Stage 1 bases, resistance attempts, RVOL alerts and trendline breaks.",
  },
  {
    key: "launch",
    label: "Launch",
    text: "EMA Stack, RWB and long-base launch situations where compression is resolving upward.",
  },
  {
    key: "stages",
    label: "Stages",
    text: "Range-first Weinstein stage context: bases, Stage 2 breakouts, tops and short breakdowns.",
  },
  {
    key: "groups",
    label: "Groups",
    text: "Sector and industry relative-strength rotation, rank changes and group breadth.",
  },
  {
    key: "ipos",
    label: "IPOs",
    text: "IPO-year watchlists with young leaders grouped by first-trade year.",
  },
  {
    key: "macro",
    label: "Macro",
    text: "Cross-asset returns board for market tone, risk appetite and leadership shifts.",
  },
  {
    key: "watchlist",
    label: "Watchlist",
    text: "Manually saved tickers to track across scans with notes, alerts and tags.",
  },
  {
    key: "alerts",
    label: "Alerts",
    text: "Browser-local screen, price and drawing rules. Check the selected saved session manually; no background notification is sent.",
  },
  {
    key: "help",
    label: "Help",
    text: "Short guide to the tabs, setup categories, actionability and scoring model.",
  },
  {
    key: "settings",
    label: "Settings",
    text: "Source dates, completeness, nightly workflow and browser-local personal data.",
  },
] as const;

export const NAV_HELP_BY_KEY = Object.fromEntries(NAV_HELP.map((item) => [item.key, item]));

export const SETUP_HELP = [
  {
    key: "glb",
    label: "GLB",
    text: "Green Line Breakout: price clears a major prior high from a constructive base, ideally on volume.",
  },
  {
    key: "minervini",
    label: "Minervini",
    text: "Trend Template/VCP style: strong trend, RS leadership, constructive consolidation and pivot quality.",
  },
  {
    key: "tight_breakout",
    label: "Tight Breakout",
    text: "Narrow recent action near a pivot, with volatility contraction and a breakout attempt.",
  },
  {
    key: "weinstein",
    label: "Weinstein",
    text: "Stage 1 to 2 or Stage 2 context around the 30-week SMA, resistance and volume confirmation.",
  },
  {
    key: "high_rs",
    label: "High RS",
    text: "Leadership candidate based primarily on strong relative strength versus the universe and SPY.",
  },
  {
    key: "ema_cross",
    label: "EMA Cross",
    text: "Fresh 10/20 EMA transition, useful as timing confirmation inside a broader setup.",
  },
  {
    key: "guppy",
    label: "Guppy",
    text: "Eric Wish GMMA/RWB read: short EMAs versus long EMAs, with compression as transition context.",
  },
  {
    key: "rwb_squeeze_thrust",
    label: "RWB Squeeze Thrust",
    text: "Tight weekly GMMA/RWB bands around a flat or rising 30-week SMA, then a high-volume thrust.",
  },
  {
    key: "ema_stack_launch",
    label: "EMA Stack Launch",
    text: "Weekly EMA coil/ignition ranking for explosive launches; stack thrust is strongest.",
  },
  {
    key: "ma_cluster_volume_breakout",
    label: "MA Cluster Breakout",
    text: "EMA10/20 and SMA50/150/200 compress into a narrow daily band, then price clears it on high relative volume.",
  },
  {
    key: "accumulation_base",
    label: "Accumulation",
    text: "Institutional demand footprints inside a base: support volume, up/down volume, dry-up and RS turn.",
  },
  {
    key: "long_base_launch",
    label: "Long Base Launch",
    text: "Long weekly/monthly base with demand spikes, quiet pullbacks, dry-up near pivot and upward release.",
  },
  {
    key: "crash_base_stage1",
    label: "Crash Base",
    text: "Post-crash multi-year base with repeated resistance or trendline attempts and RVOL alert tiers.",
  },
] as const;

export const SETUP_HELP_BY_KEY = Object.fromEntries(SETUP_HELP.map((item) => [item.key, item]));

export const ACTIONABILITY_HELP = [
  { key: "actionable_now", label: "Actionable now", text: "Setup has enough trigger or confirmation to research immediately." },
  { key: "near_actionable", label: "Near actionable", text: "Close to a trigger; useful for alerts and next-session review." },
  { key: "watch", label: "Watch", text: "Preparation is interesting, but it still needs thrust, pivot close, RS confirmation or better risk." },
  { key: "forming", label: "Forming", text: "Early structure is appearing before a clean trigger." },
  { key: "extended_too_late", label: "Extended", text: "Strength is real, but price is likely too far from the ideal entry area." },
  { key: "excluded", label: "Excluded", text: "Filtered out by a hard risk, stale data or false-positive rule." },
] as const;

export const FIELD_GROUP_HELP: Record<string, string> = {
  Core: "Primary ranking, price, liquidity and focus context.",
  "Relative strength": "Universe and benchmark leadership measures.",
  "Setup & base quality": "Base structure, compression, accumulation and setup quality.",
  "Volume & demand": "Demand, supply, dry-up and pocket-pivot evidence.",
  "Float & ownership": "Float, short interest and insider conviction context.",
  Classification: "Setup, sector, status and data-quality labels.",
};

export const SCORE_COMPONENTS = [
  { key: "liquidity", label: "Liquidity", text: "Dollar-volume quality. Higher means the stock is easier to trade and less likely to be noise." },
  { key: "trend", label: "Trend", text: "SMA stack and trend-template health: price above key averages and 200-day support rising." },
  { key: "relative_strength", label: "Relative strength", text: "Universe RS rating or RS-vs-SPY fallback. Higher favors market leaders." },
  { key: "setup_quality", label: "Setup quality", text: "Best triggered setup score. Rewards cleaner pivots, bases and detector confidence." },
  { key: "tightness", label: "Tightness", text: "Recent range contraction. Higher weighting favors tight bases and coiled price action." },
  { key: "volume_confirmation", label: "Volume confirmation", text: "Current volume versus the 50-day average. Higher favors demand confirmation." },
] as const;

export type ScoreWeightKey = (typeof SCORE_COMPONENTS)[number]["key"];

export const SCORE_COMPONENT_BY_KEY = Object.fromEntries(SCORE_COMPONENTS.map((item) => [item.key, item])) as Record<
  ScoreWeightKey,
  (typeof SCORE_COMPONENTS)[number]
>;

export const SCORE_PRESETS: Array<{ id: string; label: string; weights: Record<ScoreWeightKey, number> }> = [
  {
    id: "balanced",
    label: "Balanced",
    weights: { liquidity: 0.1, trend: 0.25, relative_strength: 0.2, setup_quality: 0.25, tightness: 0.1, volume_confirmation: 0.1 },
  },
  {
    id: "tight_bases",
    label: "Tight Bases",
    weights: { liquidity: 0.08, trend: 0.17, relative_strength: 0.15, setup_quality: 0.25, tightness: 0.25, volume_confirmation: 0.1 },
  },
  {
    id: "rs_leaders",
    label: "RS Leaders",
    weights: { liquidity: 0.08, trend: 0.24, relative_strength: 0.3, setup_quality: 0.23, tightness: 0.07, volume_confirmation: 0.08 },
  },
  {
    id: "launch_volume",
    label: "Launch/Volume",
    weights: { liquidity: 0.08, trend: 0.17, relative_strength: 0.18, setup_quality: 0.27, tightness: 0.1, volume_confirmation: 0.2 },
  },
];

