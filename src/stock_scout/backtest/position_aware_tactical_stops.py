"""Capacity-constrained portfolio simulation for the tactical-stop study.

The caller supplies only historical points that the frozen primary-detector
replay already classified as ``entry_ready``.  This module neither reads the
market store nor chooses setups: it sizes static stop outcomes inside an
overlapping, no-leverage daily book.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date as calendar_date
from itertools import pairwise
from statistics import fmean, median
from typing import Any

from stock_scout.backtest.exits import HORIZON_BARS
from stock_scout.backtest.tactical_stops import (
    BOOTSTRAP_REPLICATES,
    BOOTSTRAP_SEED,
    COMPARISON_HORIZONS,
    STOP_VARIANTS,
    valid_stop,
)

INITIAL_NAV = 10_000_000.0
RISK_BUDGET_PCT = 0.005
MAX_POSITION_PCT = 0.10
LIQUIDITY_FRACTION = 0.10
GROSS_CAP_PCT = 1.00
ENTRY_COST_BPS = 20.0
EXIT_COST_BPS = 20.0
OOS_DRAWDOWN_TOLERANCE_PCT = 1.00


@dataclass(frozen=True)
class PositionAwareConfig:
    """All values locked in the position-aware preregistration."""

    initial_nav: float = INITIAL_NAV
    risk_budget_pct: float = RISK_BUDGET_PCT
    max_position_pct: float = MAX_POSITION_PCT
    liquidity_fraction: float = LIQUIDITY_FRACTION
    gross_cap_pct: float = GROSS_CAP_PCT
    entry_cost_bps: float = ENTRY_COST_BPS
    exit_cost_bps: float = EXIT_COST_BPS
    drawdown_tolerance_pct: float = OOS_DRAWDOWN_TOLERANCE_PCT

    @property
    def entry_multiplier(self) -> float:
        return 1.0 + self.entry_cost_bps / 10_000.0

    @property
    def exit_multiplier(self) -> float:
        return 1.0 - self.exit_cost_bps / 10_000.0


@dataclass(frozen=True)
class PreparedTrade:
    ticker: str
    signal_date: str
    entry: float
    stop: float
    avg_dollar_volume_50d: float
    exit_date: str
    exit_raw_price: float
    stop_out: bool
    marks: Mapping[str, float]
    attribution: Mapping[str, Any]


@dataclass
class OpenPosition:
    trade: PreparedTrade
    shares: float
    entry_cost: float
    requested_notional: float
    individual_target_notional: float
    nav_before_entry: float
    individual_cap_limited: bool
    liquidity_cap_limited: bool
    position_cap_limited: bool
    gross_scaled: bool
    binding_constraint: str | None
    last_raw_price: float


def _finite_positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _iso_date(value: Any) -> str | None:
    try:
        return calendar_date.fromisoformat(str(value)).isoformat()
    except (TypeError, ValueError):
        return None


def _round(value: float | None, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None and math.isfinite(value) else None


def _quantile(values: Sequence[float], probability: float) -> float | None:
    clean = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    position = (len(clean) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return clean[lower]
    return clean[lower] + (clean[upper] - clean[lower]) * (position - lower)


def _normalise_point(
    point: Mapping[str, Any], *, horizon: str, variant: str
) -> tuple[PreparedTrade | None, str | None]:
    """Build one fully observable static-stop trade or give its exclusion."""
    entry = _finite_positive(point.get("entry"))
    ticker = str(point.get("ticker") or "").upper()
    signal_date = _iso_date(point.get("date"))
    avg_dollar_volume_50d = _finite_positive(point.get("avg_dollar_volume_50d"))
    stops = point.get("stops")
    stop = _finite_positive(stops.get(variant)) if isinstance(stops, Mapping) else None
    _, stop_reason = valid_stop(entry, stop)
    if entry is None or not ticker or signal_date is None:
        return None, "invalid_point_identity"
    if avg_dollar_volume_50d is None:
        return None, "missing_avg_dollar_volume_50d"
    if stop_reason is not None:
        return None, stop_reason
    path, forward_dates = point.get("path"), point.get("forward_dates")
    bars = HORIZON_BARS[horizon]
    if not isinstance(path, Sequence) or isinstance(path, str) or len(path) < bars:
        return None, "incomplete_forward_path"
    if not isinstance(forward_dates, Sequence) or isinstance(forward_dates, str) or len(forward_dates) < bars:
        return None, "incomplete_forward_dates"
    ratios: list[float] = []
    dates: list[str] = []
    for raw_ratio, raw_date in zip(path[:bars], forward_dates[:bars], strict=True):
        ratio = _finite_positive(raw_ratio)
        observed_date = _iso_date(raw_date)
        if ratio is None or observed_date is None:
            return None, "invalid_forward_observation"
        ratios.append(ratio)
        dates.append(observed_date)
    if any(right <= left for left, right in pairwise(dates)):
        return None, "non_monotonic_forward_dates"

    exit_index = next((index for index, ratio in enumerate(ratios) if ratio * entry <= stop), None)
    final_index = exit_index if exit_index is not None else bars - 1
    marks = {dates[index]: entry * ratios[index] for index in range(final_index + 1)}
    return PreparedTrade(
        ticker=ticker,
        signal_date=signal_date,
        entry=entry,
        stop=float(stop),
        avg_dollar_volume_50d=avg_dollar_volume_50d,
        exit_date=dates[final_index],
        exit_raw_price=entry * ratios[final_index],
        stop_out=exit_index is not None,
        marks=marks,
        attribution=(
            dict(point["attribution"])
            if isinstance(point.get("attribution"), Mapping)
            else {}
        ),
    ), None


def _constraint_name(
    *, risk_notional: float, position_cap: float, liquidity_cap: float
) -> tuple[str | None, bool, bool, bool]:
    """Name an individual cap deterministically before same-date scaling."""
    ceiling = min(position_cap, liquidity_cap)
    individual = ceiling < risk_notional - 1e-8
    position_limited = position_cap <= liquidity_cap and position_cap < risk_notional - 1e-8
    liquidity_limited = liquidity_cap <= position_cap and liquidity_cap < risk_notional - 1e-8
    if not individual:
        return None, False, False, False
    if position_limited and liquidity_limited:
        return "position_and_liquidity_cap", True, True, True
    if liquidity_limited:
        return "liquidity_cap", True, True, False
    return "position_cap", True, False, True


def _example_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    if not rows:
        return {"largest_gain": None, "largest_loss": None, "first_size_limited": None}

    def stable(row: Mapping[str, Any]) -> tuple[str, str]:
        return str(row["ticker"]), str(row["date"])

    constrained = [row for row in rows if row["binding_constraint"] is not None]
    return {
        "largest_gain": min(rows, key=lambda row: (-row["net_pnl"], *stable(row))),
        "largest_loss": min(rows, key=lambda row: (row["net_pnl"], *stable(row))),
        "first_size_limited": min(constrained, key=stable) if constrained else None,
    }


def _simulate_variant(
    trades: Iterable[PreparedTrade], *, config: PositionAwareConfig, include_trade_rows: bool = False
) -> dict[str, Any]:
    """Simulate one static stop with a daily close-marked, all-cash book."""
    by_entry_date: dict[str, list[PreparedTrade]] = defaultdict(list)
    all_dates: set[str] = set()
    for trade in trades:
        by_entry_date[trade.signal_date].append(trade)
        all_dates.add(trade.signal_date)
        all_dates.update(trade.marks)
    cash = config.initial_nav
    active: list[OpenPosition] = []
    daily_equity: list[float] = [config.initial_nav]
    daily_returns: list[float] = []
    turnover = 0.0
    realized_rows: list[dict[str, Any]] = []
    date_net_pnl: dict[str, float] = {entry_date: 0.0 for entry_date in by_entry_date}
    date_nav_before: dict[str, float] = {}
    requested_count = 0
    zero_allocation_count = 0

    for observed_date in sorted(all_dates):
        survivors: list[OpenPosition] = []
        for position in active:
            mark = position.trade.marks.get(observed_date)
            if mark is not None:
                position.last_raw_price = mark
            if observed_date != position.trade.exit_date:
                survivors.append(position)
                continue
            exit_fill = position.trade.exit_raw_price * config.exit_multiplier
            proceeds = position.shares * exit_fill
            cash += proceeds
            turnover += proceeds
            net_pnl = proceeds - position.entry_cost
            date_net_pnl[position.trade.signal_date] += net_pnl
            realized_rows.append(
                {
                    "ticker": position.trade.ticker,
                    "date": position.trade.signal_date,
                    "entry": _round(position.trade.entry),
                    "entry_fill": _round(position.trade.entry * config.entry_multiplier),
                    "stop": _round(position.trade.stop),
                    "allocated_dollars": _round(position.entry_cost, 2),
                    "requested_dollars": _round(position.requested_notional, 2),
                    "exit_date": observed_date,
                    "exit_fill": _round(exit_fill),
                    "stop_out": position.trade.stop_out,
                    "net_pnl": _round(net_pnl, 2),
                    "net_return_pct": _round(net_pnl / position.entry_cost * 100.0, 6),
                    "binding_constraint": position.binding_constraint,
                    "individual_cap_limited": position.individual_cap_limited,
                    "liquidity_cap_limited": position.liquidity_cap_limited,
                    "position_cap_limited": position.position_cap_limited,
                    "gross_scaled": position.gross_scaled,
                    "attribution": dict(position.trade.attribution),
                }
            )
        active = survivors

        nav_before_entries = cash + sum(
            position.shares * position.last_raw_price for position in active
        )
        entrants = sorted(by_entry_date.get(observed_date, []), key=lambda trade: trade.ticker)
        if entrants:
            date_nav_before[observed_date] = nav_before_entries
            requested_count += len(entrants)
            requests: list[tuple[PreparedTrade, float, float, bool, bool, bool, str | None]] = []
            for trade in entrants:
                entry_fill = trade.entry * config.entry_multiplier
                risk_per_share = entry_fill - trade.stop * config.exit_multiplier
                if risk_per_share <= 0:
                    # A valid raw level should not get here, but do not manufacture size.
                    zero_allocation_count += 1
                    continue
                risk_notional = (
                    config.risk_budget_pct * nav_before_entries / risk_per_share * entry_fill
                )
                position_cap = config.max_position_pct * nav_before_entries
                liquidity_cap = config.liquidity_fraction * trade.avg_dollar_volume_50d
                target = min(risk_notional, position_cap, liquidity_cap)
                binding, individual, liquidity_limited, position_limited = _constraint_name(
                    risk_notional=risk_notional,
                    position_cap=position_cap,
                    liquidity_cap=liquidity_cap,
                )
                requests.append(
                    (trade, risk_notional, target, individual, liquidity_limited, position_limited, binding)
                )
            total_requested = sum(request[2] for request in requests)
            gross_exposure = sum(position.shares * position.last_raw_price for position in active)
            gross_capacity = max(
                config.gross_cap_pct * nav_before_entries - gross_exposure,
                0.0,
            )
            available_cash = min(max(cash, 0.0), gross_capacity)
            scale = min(1.0, available_cash / total_requested) if total_requested else 0.0
            for trade, risk_notional, target, individual, liquidity_limited, position_limited, binding in requests:
                entry_cost = target * scale
                if entry_cost <= 1e-6:
                    zero_allocation_count += 1
                    continue
                shares = entry_cost / (trade.entry * config.entry_multiplier)
                cash -= entry_cost
                gross_scaled = scale < 1.0 - 1e-10
                effective_binding = "same_date_gross_cap" if gross_scaled and binding is None else binding
                active.append(
                    OpenPosition(
                        trade=trade,
                        shares=shares,
                        entry_cost=entry_cost,
                        requested_notional=risk_notional,
                        individual_target_notional=target,
                        nav_before_entry=nav_before_entries,
                        individual_cap_limited=individual,
                        liquidity_cap_limited=liquidity_limited,
                        position_cap_limited=position_limited,
                        gross_scaled=gross_scaled,
                        binding_constraint=effective_binding,
                        last_raw_price=trade.entry,
                    )
                )

        equity = cash + sum(position.shares * position.last_raw_price for position in active)
        previous_equity = daily_equity[-1]
        daily_returns.append(equity / previous_equity - 1.0)
        daily_equity.append(equity)

    high_water = config.initial_nav
    drawdowns: list[float] = []
    for equity in daily_equity:
        high_water = max(high_water, equity)
        drawdowns.append(equity / high_water - 1.0)
    completed = len(realized_rows)
    individual_limited = sum(row["individual_cap_limited"] for row in realized_rows)
    liquidity_limited = sum(row["liquidity_cap_limited"] for row in realized_rows)
    gross_scaled = sum(row["gross_scaled"] for row in realized_rows)
    date_returns = {
        observed_date: _round(date_net_pnl[observed_date] / nav_before, 10)
        for observed_date, nav_before in date_nav_before.items()
        if nav_before > 0
    }
    ending_nav = daily_equity[-1]
    summary = {
        "ending_nav": _round(ending_nav, 2),
        "net_return_pct": _round((ending_nav / config.initial_nav - 1.0) * 100.0, 6),
        "completed_trades": completed,
        "requested_signals": requested_count,
        "zero_allocation_signals": zero_allocation_count,
        "net_expectancy_pct": _round(
            fmean(row["net_return_pct"] for row in realized_rows) if realized_rows else None,
            6,
        ),
        "median_daily_return_pct": _round(median(daily_returns) * 100.0 if daily_returns else None, 6),
        "max_drawdown_pct": _round(min(drawdowns) * 100.0 if drawdowns else None, 6),
        "tail_loss_5pct": _round(_quantile(daily_returns, 0.05) * 100.0 if daily_returns else None, 6),
        "turnover_pct": _round(turnover / config.initial_nav * 100.0, 6),
        "individual_cap_limited_rate": _round(individual_limited / completed if completed else None, 6),
        "liquidity_cap_limited_rate": _round(liquidity_limited / completed if completed else None, 6),
        "same_date_gross_scaled_rate": _round(gross_scaled / completed if completed else None, 6),
        "date_returns": date_returns,
        "examples": _example_rows(realized_rows),
    }
    if include_trade_rows:
        summary["trade_rows"] = realized_rows
    return summary


def prepare_position_aware_trades(
    raw_points: Iterable[Mapping[str, Any]],
    *,
    horizon: str,
    variant: str = "structural_invalidation",
) -> tuple[list[PreparedTrade], dict[str, int]]:
    """Return one stop's valid cohort with duplicate-key protection.

    The existing four-stop report uses a common cohort for fair stop
    comparison.  Attribution needs only the incumbent structural stop, so this
    public helper deliberately validates that one frozen stop and preserves the
    exact replayer points supplied by the caller.
    """
    if variant not in STOP_VARIANTS:
        raise ValueError(f"unknown stop variant: {variant}")
    trades: list[PreparedTrade] = []
    exclusions: dict[str, int] = defaultdict(int)
    seen: set[tuple[str, str]] = set()
    for raw_point in raw_points:
        key = (str(raw_point.get("ticker") or "").upper(), str(raw_point.get("date") or ""))
        if key in seen:
            raise ValueError(f"duplicate point in position-aware cohort: {key[0]}|{key[1]}")
        seen.add(key)
        trade, reason = _normalise_point(raw_point, horizon=horizon, variant=variant)
        if trade is None:
            exclusions[reason or "invalid_point"] += 1
        else:
            trades.append(trade)
    return trades, dict(sorted(exclusions.items()))


def simulate_position_aware_trades(
    trades: Iterable[PreparedTrade],
    *,
    config: PositionAwareConfig | None = None,
    include_trade_rows: bool = False,
) -> dict[str, Any]:
    """Run one static-stop book from already validated historical trades."""
    return _simulate_variant(
        trades,
        config=config or PositionAwareConfig(),
        include_trade_rows=include_trade_rows,
    )


def _bootstrap_net_ev_delta(date_deltas: Mapping[str, float]) -> dict[str, Any]:
    values = [float(value) for _, value in sorted(date_deltas.items())]
    if not values:
        return {"date_count": 0, "date_equal_weighted_net_ev_delta_pct": None, "ci95_pct": [None, None]}
    rng = random.Random(BOOTSTRAP_SEED)
    samples = sorted(
        fmean(values[rng.randrange(len(values))] for _ in range(len(values)))
        for _ in range(BOOTSTRAP_REPLICATES)
    )
    return {
        "date_count": len(values),
        "date_equal_weighted_net_ev_delta_pct": _round(fmean(values) * 100.0, 6),
        "ci95_pct": [
            _round(samples[int((BOOTSTRAP_REPLICATES - 1) * 0.025)] * 100.0, 6),
            _round(samples[int((BOOTSTRAP_REPLICATES - 1) * 0.975)] * 100.0, 6),
        ],
    }


def _paired_delta(
    structural: Mapping[str, Any], alternative: Mapping[str, Any]
) -> dict[str, Any]:
    structural_dates = structural["date_returns"]
    alternative_dates = alternative["date_returns"]
    common_dates = sorted(set(structural_dates) & set(alternative_dates))
    date_deltas = {
        observed_date: alternative_dates[observed_date] - structural_dates[observed_date]
        for observed_date in common_dates
    }
    delta = _bootstrap_net_ev_delta(date_deltas)
    return {
        "paired_entry_dates": common_dates,
        "alternative_completed_trades": alternative["completed_trades"],
        "structural_completed_trades": structural["completed_trades"],
        "alternative_minus_structural_max_drawdown_pct": _round(
            alternative["max_drawdown_pct"] - structural["max_drawdown_pct"]
            if alternative["max_drawdown_pct"] is not None and structural["max_drawdown_pct"] is not None
            else None,
            6,
        ),
        **delta,
    }


def _prepared_cohort(
    raw_points: Iterable[Mapping[str, Any]], *, horizon: str
) -> tuple[dict[str, list[PreparedTrade]], dict[str, int]]:
    by_variant: dict[str, list[PreparedTrade]] = {variant: [] for variant in STOP_VARIANTS}
    exclusions: dict[str, int] = defaultdict(int)
    seen: set[tuple[str, str]] = set()
    for raw_point in raw_points:
        key = (str(raw_point.get("ticker") or "").upper(), str(raw_point.get("date") or ""))
        if key in seen:
            raise ValueError(f"duplicate point in position-aware cohort: {key[0]}|{key[1]}")
        seen.add(key)
        prepared: dict[str, PreparedTrade] = {}
        reasons: list[str] = []
        for variant in STOP_VARIANTS:
            trade, reason = _normalise_point(raw_point, horizon=horizon, variant=variant)
            if trade is None:
                reasons.append(reason or "invalid_point")
            else:
                prepared[variant] = trade
        if reasons:
            for reason in sorted(set(reasons)):
                exclusions[reason] += 1
            continue
        for variant, trade in prepared.items():
            by_variant[variant].append(trade)
    return by_variant, dict(sorted(exclusions.items()))


def build_position_aware_report(
    *,
    points_by_block: Mapping[str, Iterable[Mapping[str, Any]]],
    input_summary: Mapping[str, Any],
    config: PositionAwareConfig | None = None,
) -> dict[str, Any]:
    """Run the fixed-capacity stop comparison without choosing a production stop."""
    config = config or PositionAwareConfig()
    blocks: dict[str, Any] = {}
    for block, raw_points_iterable in points_by_block.items():
        raw_points = list(raw_points_iterable)
        horizon_data: dict[str, Any] = {}
        for horizon in COMPARISON_HORIZONS:
            cohorts, exclusions = _prepared_cohort(raw_points, horizon=horizon)
            portfolios = {
                variant: _simulate_variant(cohorts[variant], config=config)
                for variant in STOP_VARIANTS
            }
            structural = portfolios["structural_invalidation"]
            paired = {
                variant: _paired_delta(structural, portfolios[variant])
                for variant in STOP_VARIANTS
                if variant != "structural_invalidation"
            }
            horizon_data[horizon] = {
                "common_cohort_records": len(cohorts["structural_invalidation"]),
                "cohort_exclusions": exclusions,
                "portfolios": portfolios,
                "paired_delta_vs_structural": paired,
            }
        blocks[block] = {
            "entry_ready_records": len(raw_points),
            "horizons": horizon_data,
        }

    oos_six_month = (blocks.get("oos", {}).get("horizons", {}).get("6m", {}))
    portfolios = oos_six_month.get("portfolios", {})
    paired = oos_six_month.get("paired_delta_vs_structural", {})
    structural_drawdown = portfolios.get("structural_invalidation", {}).get("max_drawdown_pct")
    eligible: list[str] = []
    for variant, delta in paired.items():
        alternative = portfolios[variant]
        ci95 = delta["ci95_pct"]
        drawdown_ok = (
            structural_drawdown is not None
            and alternative["max_drawdown_pct"] is not None
            and alternative["max_drawdown_pct"]
            >= structural_drawdown - config.drawdown_tolerance_pct
        )
        if (
            alternative["completed_trades"] >= 200
            and delta["date_count"] >= 24
            and (delta["date_equal_weighted_net_ev_delta_pct"] or float("-inf")) > 0.0
            and ci95[0] is not None
            and ci95[0] > 0.0
            and drawdown_ok
        ):
            eligible.append(variant)
    recommendation = {
        "status": "one_research_candidate" if len(eligible) == 1 else "retain_structural_invalidation",
        "eligible_alternatives": eligible,
        "recommended_stop": "structural_invalidation",
        "reason": (
            "Exactly one alternative cleared the locked OOS research-candidate tests; production remains structural pending fresh confirmation."
            if len(eligible) == 1
            else "No single alternative cleared every locked 6m OOS test; structural invalidation remains the production stop."
        ),
    }
    return {
        "study": {
            "preregistration": "docs/prereg/2026-08-02-position-aware-tactical-stops.md",
            "variants": list(STOP_VARIANTS),
            "horizons": list(COMPARISON_HORIZONS),
            "join_key": "(ticker, date)",
            "execution": "close breach; entry and exit fills each include 20 bp costs",
            "portfolio": {
                "initial_nav": config.initial_nav,
                "risk_budget_pct": config.risk_budget_pct,
                "max_position_pct": config.max_position_pct,
                "liquidity_fraction": config.liquidity_fraction,
                "gross_cap_pct": config.gross_cap_pct,
                "entry_cost_bps": config.entry_cost_bps,
                "exit_cost_bps": config.exit_cost_bps,
            },
            "decision": {
                "horizon": "6m",
                "minimum_completed_trades": 200,
                "minimum_entry_dates": 24,
                "bootstrap": {
                    "replicates": BOOTSTRAP_REPLICATES,
                    "seed": BOOTSTRAP_SEED,
                    "unit": "entry_date",
                },
                "max_drawdown_tolerance_pct": config.drawdown_tolerance_pct,
            },
        },
        "input": dict(input_summary),
        "blocks": blocks,
        "recommendation": recommendation,
    }


def markdown_position_aware_report(report: Mapping[str, Any]) -> str:
    """Render a compact audit-friendly report without hiding capacity constraints."""
    lines = [
        "# Position-aware tactical-stop comparison",
        "",
        f"- Pre-registration: `{report['study']['preregistration']}`",
        "- Initial NAV is $10,000,000 separately for IS and OOS; no leverage or borrowing.",
        "- Entry and exit each include 20 bp. Static stops are not moved.",
        "- OOS was previously viewed in the raw-R study: this report may reject an alternative, not promote it to production.",
    ]
    for block, block_data in report["blocks"].items():
        lines.extend(("", f"## {block.upper()}"))
        for horizon, horizon_data in block_data["horizons"].items():
            lines.extend((
                "",
                f"### {horizon} common cohort ({horizon_data['common_cohort_records']} signals)",
                "",
                "| Stop | Net return | Expectancy | Median daily | Max DD | Tail 5% | Turnover | Trades | Individual cap | Liquidity cap | Gross scaled |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ))
            for variant in STOP_VARIANTS:
                metric = horizon_data["portfolios"][variant]
                lines.append(
                    f"| {variant} | {metric['net_return_pct']}% | {metric['net_expectancy_pct']}% | "
                    f"{metric['median_daily_return_pct']}% | {metric['max_drawdown_pct']}% | "
                    f"{metric['tail_loss_5pct']}% | {metric['turnover_pct']}% | {metric['completed_trades']} | "
                    f"{metric['individual_cap_limited_rate']} | {metric['liquidity_cap_limited_rate']} | "
                    f"{metric['same_date_gross_scaled_rate']} |"
                )
            if horizon_data["cohort_exclusions"]:
                lines.append(f"\nCohort exclusions: `{horizon_data['cohort_exclusions']}`.")
            if horizon_data["paired_delta_vs_structural"]:
                lines.extend((
                    "",
                    "| Alternative | Date-equal net-EV delta | 95% bootstrap CI | DD delta | Dates | Alt trades |",
                    "|---|---:|---:|---:|---:|---:|",
                ))
                for variant, delta in horizon_data["paired_delta_vs_structural"].items():
                    lines.append(
                        f"| {variant} | {delta['date_equal_weighted_net_ev_delta_pct']}% | "
                        f"{delta['ci95_pct']}% | {delta['alternative_minus_structural_max_drawdown_pct']} pp | "
                        f"{delta['date_count']} | {delta['alternative_completed_trades']} |"
                    )
        examples = block_data["horizons"]["6m"]["portfolios"]
        lines.extend(("", "### Named 6m examples"))
        for variant in STOP_VARIANTS:
            sample = examples[variant]["examples"]
            lines.append(f"- **{variant}**")
            for label, row in sample.items():
                if row is None:
                    lines.append(f"  - {label}: none")
                else:
                    lines.append(
                        f"  - {label}: {row['ticker']} {row['date']}; allocated ${row['allocated_dollars']:,.2f}, "
                        f"stop {row['stop']}, exit {row['exit_date']} at {row['exit_fill']}, "
                        f"net P&L ${row['net_pnl']:,.2f}, constraint `{row['binding_constraint']}`"
                    )
    decision = report["recommendation"]
    lines.extend(("", "## Decision", "", f"- Status: `{decision['status']}`", f"- Production stop: `{decision['recommended_stop']}`", f"- {decision['reason']}"))
    return "\n".join(lines) + "\n"
