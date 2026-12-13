"""Named trader screens over an already-scanned universe.

These are the same presets the browser screener offers in
`web/src/lib/screener/savedScreens.ts`, ported so the command line - and
therefore an AI assistant - can run them too. Two things differ from the
browser, and both are deliberate:

**They are written to the published rules, not copied from the UI.** The
browser's "Minervini - Trend Template" checks three conditions; the published
template has eight. Where a leg exists in the data it is included here, and
where it does not it is named in `omitted` rather than quietly dropped.

**`primary_setup` is not a trader's criterion.** It records which of this app's
twelve detectors scored highest for a name, which is an artefact of our own
ranking. A textbook trend-template stock whose top detector happened to be
`high_rs` is still a trend-template stock, so screens that filter on it in the
browser do not filter on it here. Every such removal is listed in `looser_than_ui`.

The consequence is worth stating plainly: **a persona here is neither a subset
nor a superset of its browser twin**, and the two fields on each persona are how
that difference is kept honest.

None of this is evidence. A persona is a transcription of what a trader says
they look for - it has not been measured on held-out data, it does not enter
`headline_ranking` or `focus_blend`, and it must never be reported as an edge.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from stock_scout.screener.conditions import Cond, Group, Raw, all_of, any_of

# Columns the report snapshot does not carry, derived from `ohlcv_daily` by the
# history layer in `scripts/ask_scout.py`. A persona touching any of these needs
# `--history`, which the CLI turns on for it automatically.
HISTORY_FIELDS: frozenset[str] = frozenset({
    "low_52w", "high_52w", "pct_above_52w_low",
    "sma200_now", "sma200_1mo", "sma200_rising_1mo",
    "sma50_1mo", "peak_rvol_prior", "rvol_last5", "rvol_last1",
    "adr_now", "adr_prior", "adr_ratio",
})


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    source: str
    where: Group
    order_by: tuple[str, ...]
    columns: tuple[str, ...]
    stricter_than_ui: tuple[str, ...] = ()
    looser_than_ui: tuple[str, ...] = ()
    omitted: tuple[str, ...] = ()
    ui_id: str | None = None
    # Set when the published rules happen to be exactly what the browser screen
    # already asks, so that "no declared difference" is a decision on the record
    # rather than an omission.
    matches_ui: bool = False
    _extra_history: tuple[str, ...] = field(default=(), repr=False)

    @property
    def needs_history(self) -> bool:
        blob = " ".join(
            [self.where.to_sql(), *self._extra_history, *self.order_by]
        )
        return any(h in blob for h in HISTORY_FIELDS)

    def to_sql(self) -> str:
        return self.where.to_sql()


# `risk_level` rides along on every persona. The snapshot still contains the
# names flagged `elevated` - only the outright exclusions live in a separate
# file - and a takeover pin *raises* a setup score rather than lowering it, so
# the flagged ones surface near the top of exactly these screens. Showing the
# verdict is the point; dropping them quietly would repeat the bug this tool
# was built to expose.
_CORE = ("ticker", "price", "score", "rs_rating", "distance_to_52w_high_pct",
         "primary_setup", "weinstein_substage", "risk_level",
         "avg_dollar_volume_50d")


# --- Minervini ------------------------------------------------------------

MINERVINI_TREND = Persona(
    id="minervini_trend",
    ui_id="builtin_minervini_trend",
    name="Minervini - Trend Template",
    source="Mark Minervini, 'Trade Like a Stock Market Wizard' - the 8-point trend template",
    where=all_of(
        Raw("price > sma150 AND price > sma200", "price above the 150- and 200-day"),
        Raw("sma150 > sma200", "150-day above the 200-day"),
        Raw("sma200_rising_1mo", "200-day trending up for at least a month"),
        Raw("sma50 > sma150 AND sma50 > sma200", "50-day above both longer averages"),
        Raw("price > sma50", "price above the 50-day"),
        Raw("price >= low_52w * 1.30", "at least 30% above the 52-week low"),
        Cond("distance_to_52w_high_pct", "gte", -25),
        Cond("rs_rating", "gte", 70),
    ),
    order_by=("rs_rating DESC", "score DESC"),
    columns=(*_CORE, "sma50", "sma150", "sma200", "pct_above_52w_low"),
    stricter_than_ui=(
        "price above 50/150/200-day, stacked in order (legs 1, 2, 4, 5)",
        "200-day rising for a month (leg 3, needs bar history)",
        "at least 30% above the 52-week low (leg 6, needs bar history)",
    ),
    looser_than_ui=(
        "primary_setup = 'minervini' dropped - the template describes the chart, "
        "not which of our detectors happened to score highest",
    ),
)

MINERVINI_VCP = Persona(
    id="minervini_vcp",
    ui_id="builtin_minervini_vcp",
    name="Minervini - VCP",
    source="Minervini's Volatility Contraction Pattern: successive tighter pullbacks on drying volume",
    where=all_of(
        Cond("rs_rating", "gte", 80),
        Cond("distance_to_52w_high_pct", "gte", -15),
        Cond("base_quality_score", "gte", 60),
        Cond("base_depth_pct", "lte", 35),
        Raw("price > sma50", "holding above the 50-day through the contraction"),
        any_of(
            Cond("dryup_after_accumulation", "is_true"),
            Cond("dryup_near_pivot", "is_true"),
            Cond("sma_compression_pct", "lte", 5),
        ),
    ),
    order_by=("base_quality_score DESC", "base_depth_pct ASC"),
    columns=(*_CORE, "base_quality_score", "base_depth_pct", "sma_compression_pct",
                     "dryup_near_pivot", "dryup_after_accumulation"),
    stricter_than_ui=(
        "base no deeper than 35% - a VCP contracts, it does not round out a crash",
        "price above the 50-day",
        "volume dry-up or moving-average compression required (the 'C' in VCP)",
    ),
)

# --- Weinstein ------------------------------------------------------------

WEINSTEIN_STAGE2 = Persona(
    id="weinstein_stage2",
    ui_id="builtin_weinstein_stage2",
    name="Weinstein - Stage 2 breakout",
    source="Stan Weinstein, 'Secrets for Profiting in Bull and Bear Markets' - buy the Stage 2 breakout",
    where=all_of(
        Cond("weinstein_stage", "eq", 2),
        Cond("weinstein_substage", "in", values=("2A_fresh_breakout", "2B_healthy_advance")),
        Cond("mansfield_rs", "gt", 0),
        Cond("weekly_breakout_rvol", "gte", 2.0),
        Cond("weinstein_ext_pct", "lte", 15),
        # Largely implied by the Stage 2 classification itself - measured
        # 2026-07-31, it removes 3 of 174. Kept because Weinstein states it
        # separately and the classifier is not frozen.
        Cond("launch_30w_slope_pct", "gt", 0),
    ),
    # Not stage_quality_score: measured 2026-08-01, it ranks backwards inside 2B
    # (77 is the worst value, 60 the best). RS is the one factor here with
    # held-out support.
    order_by=("rs_rating DESC", "weinstein_ext_pct ASC"),
    columns=(*_CORE, "weinstein_ext_pct", "mansfield_rs", "weekly_breakout_rvol",
                     "launch_30w_slope_pct"),
    stricter_than_ui=(
        "breakout volume at least 2x average, which is Weinstein's stated rule "
        "(the browser screen asks 1.4x). This is what does the cutting: on "
        "2026-07-31, 174 names met stage/substage/Mansfield/extension, 18 also "
        "cleared 1.4x, and 4 cleared 2x",
        "30-week average actually rising, not merely crossed (removes 3 of 174)",
    ),
)

# --- Qullamaggie ----------------------------------------------------------

QULLAMAGGIE_MOMENTUM = Persona(
    id="qullamaggie_momentum",
    ui_id="builtin_qullamaggie_momentum",
    name="Qullamaggie - Momentum",
    source="Kristjan Kullamagi's breakout method: a large prior move, then a tight consolidation",
    where=all_of(
        Cond("rs_rating", "gte", 90),
        Cond("distance_to_52w_high_pct", "gte", -25),
        Cond("avg_dollar_volume_50d", "gte", 10_000_000),
        Cond("adr_pct", "between", min=4, max=20),
        Raw("price > sma50", "consolidating above the 50-day, not under it"),
        any_of(
            Cond("ret_3m_pct", "gte", 30),
            Cond("ret_6m_pct", "gte", 50),
        ),
    ),
    order_by=("rs_rating DESC", "ret_3m_pct DESC"),
    columns=(*_CORE, "adr_pct", "ret_1m_pct", "ret_3m_pct", "ret_6m_pct", "base_depth_pct"),
    stricter_than_ui=(
        "price above the 50-day",
        "the prior move is explicit: +30% in 3 months or +50% in 6",
    ),
    looser_than_ui=(
        "primary_setup / pocket_pivot alternative dropped - the method is defined "
        "by the move and the consolidation, not by which detector fired",
    ),
)

QULLAMAGGIE_EP = Persona(
    id="qullamaggie_ep",
    ui_id="builtin_qullamaggie_ep",
    name="Qullamaggie - Episodic Pivot",
    source="Kullamagi's EP: a gap on news or earnings out of a dormant period, on huge volume",
    where=all_of(
        Cond("ret_1d_pct", "gte", 7.5),
        Cond("rvol_today", "gte", 3),
        Cond("avg_dollar_volume_50d", "gte", 20_000_000),
        Raw("peak_rvol_prior IS NULL OR peak_rvol_prior <= 5",
            "the stock was dormant before the gap, not already in play"),
    ),
    order_by=("ret_1d_pct DESC", "rvol_today DESC"),
    columns=(*_CORE, "ret_1d_pct", "rvol_today", "adr_pct", "peak_rvol_prior"),
    stricter_than_ui=(
        "quiet before the gap - no comparable volume event in the prior three "
        "months (needs bar history). An EP out of an already-active name is a "
        "continuation, which is a different trade",
    ),
)

# --- Oliver Kell ----------------------------------------------------------

KELL_RECLAIM = Persona(
    id="kell_reclaim",
    ui_id="builtin_kell_reclaim",
    name="Oliver Kell - Reclaim / EMA crossback",
    source="Oliver Kell's price cycle: the EMA crossback and wedge pop legs",
    where=all_of(
        Cond("rs_rating", "gte", 85),
        Raw("price > sma50", "back above the 50-day, which is what 'reclaim' means"),
        any_of(
            Cond("ema_stack_phase", "in",
                 values=("early_ignition", "stack_thrust", "follow_through")),
            Cond("long_base_phase", "in", values=("launching",)),
            Cond("rwb_squeeze_phase", "in", values=("thrusting", "confirmed")),
            Cond("rs_turning_up", "is_true"),
        ),
    ),
    order_by=("rs_rating DESC", "focus_score DESC"),
    columns=(*_CORE, "ema_stack_phase", "rwb_squeeze_phase", "rs_turning_up",
                     "launch_30w_slope_pct"),
    stricter_than_ui=("price actually back above the 50-day",),
    looser_than_ui=("primary_setup = 'ema_cross' dropped; the phase fields say the same thing better",),
)

KELL_52W_HIGHS = Persona(
    id="kell_52w_highs",
    ui_id="builtin_kell_52w_highs",
    name="Oliver Kell - 52-week highs",
    source="Kell on buying strength: leaders make new highs while the RS line leads",
    where=all_of(
        Cond("distance_to_52w_high_pct", "gte", -5),
        Cond("rs_line_at_52w_high", "is_true"),
        Cond("rs_rating", "gte", 85),
        Raw("price > sma50", "above the 50-day"),
    ),
    order_by=("rs_rating DESC", "distance_to_52w_high_pct DESC"),
    columns=(*_CORE, "rs_line_at_52w_high", "rs_new_high_before_price", "rs_score_weighted"),
    stricter_than_ui=("price above the 50-day",),
)

KELL_BULL_SNORT = Persona(
    id="kell_bull_snort",
    ui_id="builtin_kell_bull_snort",
    name="Oliver Kell - Bull Snort",
    source="Kell's 'bull snort': a violent volume thrust off support",
    where=all_of(
        Cond("rs_rating", "gte", 80),
        any_of(
            Cond("weekly_breakout_rvol", "gte", 2),
            Cond("daily_rvol_headsup", "is_true"),
            Cond("pocket_pivot", "is_true"),
        ),
        Cond("up_down_vol_ratio_50d", "gte", 1),
    ),
    order_by=("rs_rating DESC", "volume_ratio_50d DESC"),
    columns=(*_CORE, "up_down_vol_ratio_50d", "volume_ratio_50d", "pocket_pivot",
                     "weekly_breakout_rvol"),
    stricter_than_ui=("accumulation confirmed by up/down volume >= 1, not volume alone",),
)

KELL_DOUBLERS = Persona(
    id="kell_doublers",
    ui_id="builtin_kell_doublers",
    name="Oliver Kell - Doublers",
    source="Kell's study of stocks that doubled: what they looked like on the way up",
    where=all_of(
        Cond("ret_6m_pct", "gte", 100),
        Cond("rs_rating", "gte", 90),
    ),
    order_by=("ret_6m_pct DESC", "rs_rating DESC"),
    columns=(*_CORE, "ret_1m_pct", "ret_3m_pct", "ret_6m_pct", "adr_pct"),
    # Kell's rule here is just "it doubled, and it leads" - there is nothing to
    # add that he actually says.
    matches_ui=True,
)

# --- O'Neil ---------------------------------------------------------------

ONEIL_CANSLIM = Persona(
    id="oneil_canslim",
    ui_id="builtin_oneil_canslim",
    name="O'Neil - CAN SLIM leaders",
    source="William O'Neil, 'How to Make Money in Stocks' - the CAN SLIM checklist",
    where=all_of(
        Cond("rs_rating", "gte", 85),
        Cond("rs_line_at_52w_high", "is_true"),
        Cond("distance_to_52w_high_pct", "gte", -15),
        Cond("up_down_vol_ratio_50d", "gte", 1),
        any_of(
            Cond("institutional_footprint_score", "gte", 50),
            Cond("accumulation_score", "gte", 50),
        ),
    ),
    order_by=("rs_rating DESC", "score DESC"),
    columns=(*_CORE, "rs_line_at_52w_high", "institutional_footprint_score",
                     "up_down_vol_ratio_50d", "float_shares"),
    stricter_than_ui=(
        "the 'I' leg: institutional accumulation, via footprint or accumulation score",
        "up/down volume >= 1",
    ),
    looser_than_ui=("primary_setup in (high_rs, minervini) dropped",),
    omitted=(
        "'C' - current quarterly earnings growth >= 25%: no fundamentals in the scan",
        "'A' - annual earnings growth >= 25%: no fundamentals in the scan",
        "'M' - market direction: a run-level fact, in run_metadata.regime, not per name",
    ),
)

POCKET_PIVOT = Persona(
    id="pocket_pivot",
    ui_id="builtin_pocket_pivot",
    name="Pocket Pivot (Morales / Kacher)",
    source="Gil Morales & Chris Kacher, 'Trade Like an O'Neil Disciple' - the pocket pivot buy point",
    where=all_of(
        Cond("pocket_pivot", "is_true"),
        Cond("rs_rating", "gte", 70),
        Cond("up_down_vol_ratio_50d", "gte", 1),
        Raw("price > sma50", "a pocket pivot is constructive only above the 50-day"),
    ),
    order_by=("rs_rating DESC", "up_down_vol_ratio_50d DESC"),
    columns=(*_CORE, "pocket_pivot", "up_down_vol_ratio_50d", "volume_ratio_50d"),
    stricter_than_ui=("price above the 50-day",),
)

STAMATOUDIS_EMA = Persona(
    id="stamatoudis_ema",
    ui_id="builtin_stamatoudis_ema",
    name="Stamatoudis - 10/20 EMA momentum",
    source="Dimitri Stamatoudis: ride momentum while it holds the short EMAs",
    where=all_of(
        Cond("rs_score_3m", "gt", 0),
        Cond("avg_dollar_volume_50d", "gte", 5_000_000),
        Cond("rs_rating", "gte", 70),
        Raw("price > sma50", "trend intact"),
        any_of(
            Cond("short_ema_compression_score", "gte", 60),
            Cond("primary_setup", "in", values=("ema_cross", "tight_breakout")),
        ),
    ),
    order_by=("rs_rating DESC", "rs_score_3m DESC"),
    columns=(*_CORE, "rs_score_3m", "short_ema_compression_score", "base_depth_pct",
                     "up_down_vol_ratio_50d"),
    stricter_than_ui=("RS rating >= 70 and price above the 50-day",),
)

# --- Eric Wish (new - the data already carried these) ---------------------

WISH_GLB = Persona(
    id="wish_glb",
    name="Eric Wish - Green Line Breakout",
    source="Eric Wish (Wishing Wealth): price clears an all-time high that has held for months",
    where=all_of(
        Cond("primary_setup", "in", values=("glb",)),
        Cond("rs_rating", "gte", 70),
        Cond("distance_to_52w_high_pct", "gte", -10),
        Raw("price > sma50", "above the 50-day"),
    ),
    order_by=("rs_rating DESC", "distance_to_52w_high_pct DESC"),
    columns=(*_CORE, "guppy_compression_state", "rs_new_high_before_price", "base_age_weeks"),
)

WISH_BLUE_DOT = Persona(
    id="wish_blue_dot",
    name="Eric Wish - Blue Dot (RS line leads price)",
    source="Wish's blue dot: the RS line makes a new high before price does",
    where=all_of(
        Cond("rs_new_high_before_price", "is_true"),
        Cond("rs_rating", "gte", 80),
        Raw("price > sma50", "above the 50-day"),
    ),
    order_by=("rs_rating DESC", "distance_to_52w_high_pct DESC"),
    columns=(*_CORE, "rs_new_high_before_price", "rs_line_52w_distance_pct",
                     "guppy_compression_state"),
)


PERSONAS: tuple[Persona, ...] = (
    MINERVINI_TREND, MINERVINI_VCP,
    WEINSTEIN_STAGE2,
    QULLAMAGGIE_MOMENTUM, QULLAMAGGIE_EP,
    KELL_RECLAIM, KELL_52W_HIGHS, KELL_BULL_SNORT, KELL_DOUBLERS,
    ONEIL_CANSLIM, POCKET_PIVOT, STAMATOUDIS_EMA,
    WISH_GLB, WISH_BLUE_DOT,
)

BY_ID: dict[str, Persona] = {p.id: p for p in PERSONAS}


def get(persona_id: str) -> Persona:
    try:
        return BY_ID[persona_id]
    except KeyError:
        known = ", ".join(sorted(BY_ID))
        raise KeyError(f"unknown persona {persona_id!r}; known: {known}") from None
