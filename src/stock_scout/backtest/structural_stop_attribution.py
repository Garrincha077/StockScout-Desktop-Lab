"""Read-only structural-stop attribution with capacity-aware segment books.

This is deliberately an explanatory study.  It receives historical points
whose primary setup and readiness were already frozen by the replay runner;
it does not rescore, select a detector, or write market data.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping
from statistics import fmean
from typing import Any

from stock_scout.backtest.position_aware_tactical_stops import (
    BOOTSTRAP_REPLICATES,
    BOOTSTRAP_SEED,
    COMPARISON_HORIZONS,
    PositionAwareConfig,
    PreparedTrade,
    prepare_position_aware_trades,
    simulate_position_aware_trades,
)

STRUCTURAL_STOP = "structural_invalidation"
MAIN_HORIZON = "6m"
DIMENSION_ORDER = (
    "primary_setup",
    "market_regime",
    "trigger_extension_atr",
    "ma_support_extension_atr",
    "structural_entry_risk_pct",
    "avg_dollar_volume_50d",
    "individual_cap_limited",
    "same_date_gross_scaled",
)
FILTER_ELIGIBLE_DIMENSIONS = (
    "market_regime",
    "trigger_extension_atr",
    "ma_support_extension_atr",
    "structural_entry_risk_pct",
    "avg_dollar_volume_50d",
)
MIN_IS_REMOVED_TRADES = 100
MIN_IS_REMOVED_DATES = 24
MIN_OOS_REMOVED_TRADES = 50
MIN_OOS_REMOVED_DATES = 12
MAX_DRAWDOWN_WORSE_PCT = 1.0

DIMENSION_DESCRIPTIONS = {
    "primary_setup": "Archived primary detector identity; attribution only, never a filter candidate.",
    "market_regime": "Existing SPY/QQQ regime reconstructed using bars through the signal date.",
    "trigger_extension_atr": "Raw entry extension from the primary trigger in ATR20 units.",
    "ma_support_extension_atr": "Entry extension from the nearest existing trend MA support in ATR20 units.",
    "structural_entry_risk_pct": "Raw structural invalidation risk at the entry reference.",
    "avg_dollar_volume_50d": "Signal-date 50-day average dollar volume.",
    "individual_cap_limited": "Full-book risk request hit the position or liquidity cap; capacity diagnostic only.",
    "same_date_gross_scaled": "Full-book request was pro-rated for same-date cash/gross capacity; diagnostic only.",
}


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _bucket(value: Any, *, boundaries: tuple[float, ...], labels: tuple[str, ...]) -> str:
    number = _finite(value)
    if number is None:
        return "missing"
    if len(labels) != len(boundaries) + 1:
        raise ValueError("bucket labels must have exactly one more item than boundaries")
    for upper, label in zip(boundaries, labels[:-1], strict=True):
        if number <= upper:
            return label
    return labels[-1]


def _attribute(trade: PreparedTrade) -> Mapping[str, Any]:
    return trade.attribution if isinstance(trade.attribution, Mapping) else {}


def _pre_entry_label(trade: PreparedTrade, dimension: str) -> str:
    value = _attribute(trade)
    if dimension == "primary_setup":
        return str(value.get("primary_setup") or "missing")
    if dimension == "market_regime":
        regime = str(value.get("market_regime") or "unknown")
        return regime if regime in {"confirmed_uptrend", "under_pressure", "correction", "unknown"} else "unknown"
    if dimension == "trigger_extension_atr":
        return _bucket(
            value.get("trigger_extension_atr"),
            boundaries=(0.10, 0.30, 0.50),
            labels=("0.00-0.10_atr", "0.10-0.30_atr", "0.30-0.50_atr", ">0.50_atr"),
        )
    if dimension == "ma_support_extension_atr":
        return _bucket(
            value.get("ma_support_extension_atr"),
            boundaries=(1.00, 3.00),
            labels=("<=1_atr", "1-3_atr", ">3_atr"),
        )
    if dimension == "structural_entry_risk_pct":
        return _bucket(
            value.get("structural_entry_risk_pct"),
            boundaries=(3.00, 6.00, 10.00),
            labels=("<=3pct", "3-6pct", "6-10pct", ">10pct"),
        )
    if dimension == "avg_dollar_volume_50d":
        return _bucket(
            value.get("avg_dollar_volume_50d"),
            boundaries=(10_000_000.0, 25_000_000.0, 50_000_000.0),
            labels=("5-10m", "10-25m", "25-50m", ">=50m"),
        )
    raise ValueError(f"not a pre-entry dimension: {dimension}")


def _row_label(row: Mapping[str, Any], dimension: str) -> str:
    attribution = row.get("attribution")
    if not isinstance(attribution, Mapping):
        attribution = {}
    trade = PreparedTrade(
        ticker=str(row["ticker"]),
        signal_date=str(row["date"]),
        entry=float(row["entry"]),
        stop=float(row["stop"]),
        avg_dollar_volume_50d=1.0,
        exit_date=str(row["exit_date"]),
        exit_raw_price=1.0,
        stop_out=bool(row["stop_out"]),
        marks={},
        attribution=attribution,
    )
    if dimension in FILTER_ELIGIBLE_DIMENSIONS or dimension == "primary_setup":
        return _pre_entry_label(trade, dimension)
    if dimension == "individual_cap_limited":
        return "limited" if row.get("individual_cap_limited") else "not_limited"
    if dimension == "same_date_gross_scaled":
        return "scaled" if row.get("gross_scaled") else "not_scaled"
    raise ValueError(f"unknown attribution dimension: {dimension}")


def _public_metrics(summary: Mapping[str, Any]) -> dict[str, Any]:
    date_returns = summary.get("date_returns") or {}
    values = [float(value) for value in date_returns.values()]
    return {
        key: summary.get(key)
        for key in (
            "ending_nav",
            "net_return_pct",
            "completed_trades",
            "requested_signals",
            "zero_allocation_signals",
            "net_expectancy_pct",
            "median_daily_return_pct",
            "max_drawdown_pct",
            "tail_loss_5pct",
            "turnover_pct",
            "individual_cap_limited_rate",
            "liquidity_cap_limited_rate",
            "same_date_gross_scaled_rate",
        )
    } | {
        "entry_date_count": len(values),
        "date_equal_weighted_net_ev_pct": round(fmean(values) * 100.0, 6) if values else None,
        "examples": summary.get("examples"),
    }


def _bootstrap_delta(date_deltas: Mapping[str, float]) -> dict[str, Any]:
    values = [float(value) for _, value in sorted(date_deltas.items())]
    if not values:
        return {"date_count": 0, "date_equal_weighted_net_ev_delta_pct": None, "ci95_pct": [None, None]}
    rng = random.Random(BOOTSTRAP_SEED)
    count = len(values)
    samples = sorted(
        fmean(values[rng.randrange(count)] for _ in range(count))
        for _ in range(BOOTSTRAP_REPLICATES)
    )
    return {
        "date_count": count,
        "date_equal_weighted_net_ev_delta_pct": round(fmean(values) * 100.0, 6),
        "ci95_pct": [
            round(samples[int((BOOTSTRAP_REPLICATES - 1) * 0.025)] * 100.0, 6),
            round(samples[int((BOOTSTRAP_REPLICATES - 1) * 0.975)] * 100.0, 6),
        ],
    }


def _book_delta(
    *,
    reference: Mapping[str, Any],
    alternative: Mapping[str, Any],
    reference_dates: Iterable[str],
) -> dict[str, Any]:
    reference_returns = reference.get("date_returns") or {}
    alternative_returns = alternative.get("date_returns") or {}
    deltas = {
        observed_date: float(alternative_returns.get(observed_date, 0.0))
        - float(reference_returns.get(observed_date, 0.0))
        for observed_date in sorted(set(reference_dates))
    }
    reference_drawdown = reference.get("max_drawdown_pct")
    alternative_drawdown = alternative.get("max_drawdown_pct")
    drawdown_delta = (
        round(float(alternative_drawdown) - float(reference_drawdown), 6)
        if reference_drawdown is not None and alternative_drawdown is not None
        else None
    )
    return {
        **_bootstrap_delta(deltas),
        "alternative_minus_reference_max_drawdown_pct": drawdown_delta,
    }


def _segment_groups(
    *, trades: list[PreparedTrade], full_rows: Iterable[Mapping[str, Any]], dimension: str
) -> tuple[dict[str, list[PreparedTrade]], dict[str, int]]:
    rows = list(full_rows)
    trade_by_key = {(trade.ticker, trade.signal_date): trade for trade in trades}
    groups: dict[str, list[PreparedTrade]] = defaultdict(list)
    membership: dict[str, int] = defaultdict(int)
    if dimension in FILTER_ELIGIBLE_DIMENSIONS or dimension == "primary_setup":
        for trade in trades:
            groups[_pre_entry_label(trade, dimension)].append(trade)
    for row in rows:
        key = (str(row["ticker"]), str(row["date"]))
        trade = trade_by_key.get(key)
        if trade is None:
            raise ValueError(f"full-book trade row missing prepared point: {key[0]}|{key[1]}")
        label = _row_label(row, dimension)
        if dimension not in FILTER_ELIGIBLE_DIMENSIONS and dimension != "primary_setup":
            groups[label].append(trade)
        membership[label] += 1
    if sum(membership.values()) != len(rows):
        raise ValueError(f"segment membership does not reconcile for {dimension}")
    return dict(groups), dict(membership)


def _segment_books(
    *,
    trades: list[PreparedTrade],
    full_rows: Iterable[Mapping[str, Any]],
    config: PositionAwareConfig,
    dimension: str,
) -> dict[str, Any]:
    groups, membership = _segment_groups(trades=trades, full_rows=full_rows, dimension=dimension)
    result: dict[str, Any] = {}
    for label, group in sorted(groups.items()):
        standalone = simulate_position_aware_trades(group, config=config)
        result[label] = {
            "full_book_membership_completed_trades": membership.get(label, 0),
            "standalone_book": _public_metrics(standalone),
        }
    return result


def _filter_book(
    *,
    trades: list[PreparedTrade],
    full_rows: list[Mapping[str, Any]],
    reference: Mapping[str, Any],
    config: PositionAwareConfig,
    dimension: str,
    label: str,
) -> dict[str, Any]:
    removed = [trade for trade in trades if _pre_entry_label(trade, dimension) == label]
    filtered = [trade for trade in trades if _pre_entry_label(trade, dimension) != label]
    alternative = simulate_position_aware_trades(filtered, config=config)
    removed_rows = [row for row in full_rows if _row_label(row, dimension) == label]
    removed_dates = {str(row["date"]) for row in removed_rows}
    return {
        "dimension": dimension,
        "removed_bucket": label,
        "removed_input_signals": len(removed),
        "removed_full_book_completed_trades": len(removed_rows),
        "removed_full_book_entry_dates": len(removed_dates),
        "filtered_book": _public_metrics(alternative),
        "delta_vs_all_signals": _book_delta(
            reference=reference,
            alternative=alternative,
            reference_dates=(trade.signal_date for trade in trades),
        ),
    }


def _filter_candidates(
    *,
    trades: list[PreparedTrade],
    full_rows: list[Mapping[str, Any]],
    reference: Mapping[str, Any],
    config: PositionAwareConfig,
) -> list[dict[str, Any]]:
    filters: list[dict[str, Any]] = []
    for dimension in FILTER_ELIGIBLE_DIMENSIONS:
        labels = sorted({_pre_entry_label(trade, dimension) for trade in trades} - {"missing", "unknown"})
        for label in labels:
            filters.append(
                _filter_book(
                    trades=trades,
                    full_rows=full_rows,
                    reference=reference,
                    config=config,
                    dimension=dimension,
                    label=label,
                )
            )
    return filters


def _is_candidate(filter_book: Mapping[str, Any]) -> bool:
    delta = filter_book["delta_vs_all_signals"]
    ci95 = delta["ci95_pct"]
    drawdown = delta["alternative_minus_reference_max_drawdown_pct"]
    return (
        filter_book["removed_full_book_completed_trades"] >= MIN_IS_REMOVED_TRADES
        and filter_book["removed_full_book_entry_dates"] >= MIN_IS_REMOVED_DATES
        and (delta["date_equal_weighted_net_ev_delta_pct"] or float("-inf")) > 0.0
        and ci95[0] is not None
        and ci95[0] > 0.0
        and drawdown is not None
        and drawdown <= MAX_DRAWDOWN_WORSE_PCT
    )


def _oos_rejection_reasons(filter_book: Mapping[str, Any]) -> list[str]:
    delta = filter_book["delta_vs_all_signals"]
    reasons: list[str] = []
    if filter_book["removed_full_book_completed_trades"] < MIN_OOS_REMOVED_TRADES:
        reasons.append("removed_oos_trade_count_below_minimum")
    if filter_book["removed_full_book_entry_dates"] < MIN_OOS_REMOVED_DATES:
        reasons.append("removed_oos_date_count_below_minimum")
    if (delta["date_equal_weighted_net_ev_delta_pct"] or float("-inf")) < 0.0:
        reasons.append("oos_net_ev_delta_negative")
    drawdown = delta["alternative_minus_reference_max_drawdown_pct"]
    if drawdown is None or drawdown > MAX_DRAWDOWN_WORSE_PCT:
        reasons.append("oos_drawdown_worse_than_limit")
    return reasons


def _nominate_hypothesis(
    *, is_filters: list[dict[str, Any]], oos_filters: list[dict[str, Any]]
) -> dict[str, Any]:
    eligible = [item for item in is_filters if _is_candidate(item)]
    if not eligible:
        return {
            "status": "no_is_filter_hypothesis",
            "reason": "No pre-entry removal filter cleared every locked IS condition.",
            "selected": None,
        }
    order = {dimension: index for index, dimension in enumerate(FILTER_ELIGIBLE_DIMENSIONS)}
    selected = min(
        eligible,
        key=lambda item: (
            -float(item["delta_vs_all_signals"]["date_equal_weighted_net_ev_delta_pct"]),
            order[item["dimension"]],
            str(item["removed_bucket"]),
        ),
    )
    target = (selected["dimension"], selected["removed_bucket"])
    oos = next(
        (item for item in oos_filters if (item["dimension"], item["removed_bucket"]) == target),
        None,
    )
    if oos is None:
        return {
            "status": "rejected_in_oos",
            "reason": "The selected IS hypothesis has no matching OOS bucket.",
            "selected": selected,
            "oos": None,
        }
    rejection_reasons = _oos_rejection_reasons(oos)
    return {
        "status": "rejected_in_oos" if rejection_reasons else "future_confirmation_required",
        "reason": (
            "OOS rejected the IS-selected hypothesis: " + ", ".join(rejection_reasons)
            if rejection_reasons
            else "IS-selected hypothesis was not rejected by OOS; it still requires a separate fresh-period confirmation."
        ),
        "selected": selected,
        "oos": oos,
        "oos_rejection_reasons": rejection_reasons,
    }


def build_structural_stop_attribution_report(
    *,
    points_by_block: Mapping[str, Iterable[Mapping[str, Any]]],
    input_summary: Mapping[str, Any],
    config: PositionAwareConfig | None = None,
) -> dict[str, Any]:
    """Build a fixed, descriptive attribution report and one IS-only nomination."""
    config = config or PositionAwareConfig()
    blocks: dict[str, Any] = {}
    filters_by_block: dict[str, list[dict[str, Any]]] = {}
    for block, raw_points in points_by_block.items():
        raw = list(raw_points)
        horizons: dict[str, Any] = {}
        for horizon in COMPARISON_HORIZONS:
            trades, exclusions = prepare_position_aware_trades(
                raw,
                horizon=horizon,
                variant=STRUCTURAL_STOP,
            )
            full = simulate_position_aware_trades(trades, config=config, include_trade_rows=True)
            full_rows = list(full.pop("trade_rows"))
            segments = {
                dimension: _segment_books(
                    trades=trades,
                    full_rows=full_rows,
                    config=config,
                    dimension=dimension,
                )
                for dimension in DIMENSION_ORDER
            }
            horizons[horizon] = {
                "structural_cohort_records": len(trades),
                "cohort_exclusions": exclusions,
                "all_signal_structural_book": _public_metrics(full),
                "segments": segments,
            }
            if horizon == MAIN_HORIZON:
                filters_by_block[block] = _filter_candidates(
                    trades=trades,
                    full_rows=full_rows,
                    reference=full,
                    config=config,
                )
        blocks[block] = {"entry_ready_records": len(raw), "horizons": horizons}

    return {
        "study": {
            "preregistration": "docs/prereg/2026-08-02-structural-stop-attribution.md",
            "join_key": "(ticker, date)",
            "stop": STRUCTURAL_STOP,
            "horizons": list(COMPARISON_HORIZONS),
            "portfolio": {
                "initial_nav": config.initial_nav,
                "risk_budget_pct": config.risk_budget_pct,
                "max_position_pct": config.max_position_pct,
                "liquidity_fraction": config.liquidity_fraction,
                "gross_cap_pct": config.gross_cap_pct,
                "entry_cost_bps": config.entry_cost_bps,
                "exit_cost_bps": config.exit_cost_bps,
            },
            "segment_order": list(DIMENSION_ORDER),
            "filter_eligible_dimensions": list(FILTER_ELIGIBLE_DIMENSIONS),
            "bootstrap": {"replicates": BOOTSTRAP_REPLICATES, "seed": BOOTSTRAP_SEED, "unit": "entry_date"},
        },
        "input": dict(input_summary),
        "blocks": blocks,
        "six_month_removal_filters": filters_by_block,
        "hypothesis": _nominate_hypothesis(
            is_filters=filters_by_block.get("is", []),
            oos_filters=filters_by_block.get("oos", []),
        ),
    }


def _format_metrics(metrics: Mapping[str, Any]) -> str:
    return (
        f"{metrics['net_return_pct']}% | {metrics['net_expectancy_pct']}% | "
        f"{metrics['median_daily_return_pct']}% | {metrics['max_drawdown_pct']}% | {metrics['tail_loss_5pct']}% | "
        f"{metrics['turnover_pct']}% | {metrics['completed_trades']} | "
        f"{metrics['date_equal_weighted_net_ev_pct']}%"
    )


def markdown_structural_stop_attribution_report(report: Mapping[str, Any]) -> str:
    """Render the preregistered segment readout and non-promotional decision."""
    lines = [
        "# Structural-stop capacity-aware attribution",
        "",
        f"- Pre-registration: `{report['study']['preregistration']}`",
        "- Structural stop only; no ranking, detector, scan, or production-rule change.",
        "- OOS can reject the IS-selected hypothesis only. A survivor still needs a fresh-period confirmation.",
        "",
        "Metric order: net return | expectancy | median daily return | max drawdown | tail loss (5%) | turnover | completed trades | date-equal net EV.",
    ]
    for block, block_data in report["blocks"].items():
        lines.extend(("", f"## {block.upper()}"))
        for horizon, horizon_data in block_data["horizons"].items():
            lines.extend((
                "",
                f"### {horizon} structural cohort ({horizon_data['structural_cohort_records']} records)",
                "",
                f"All signals: {_format_metrics(horizon_data['all_signal_structural_book'])}",
            ))
            if horizon_data["cohort_exclusions"]:
                lines.append(f"Cohort exclusions: `{horizon_data['cohort_exclusions']}`.")
            for dimension in DIMENSION_ORDER:
                lines.extend(("", f"#### {dimension}", "", "| Segment | Full-book members | Standalone metrics |", "|---|---:|---|"))
                for label, segment in horizon_data["segments"][dimension].items():
                    lines.append(
                        f"| {label} | {segment['full_book_membership_completed_trades']} | "
                        f"{_format_metrics(segment['standalone_book'])} |"
                    )
    hypothesis = report["hypothesis"]
    lines.extend(("", "## IS-selected future hypothesis", "", f"- Status: `{hypothesis['status']}`", f"- {hypothesis['reason']}"))
    selected = hypothesis.get("selected")
    if selected:
        delta = selected["delta_vs_all_signals"]
        lines.append(
            f"- IS removal: `{selected['dimension']} = {selected['removed_bucket']}`; "
            f"date-EV delta {delta['date_equal_weighted_net_ev_delta_pct']}%, CI {delta['ci95_pct']}, "
            f"DD delta {delta['alternative_minus_reference_max_drawdown_pct']} pp."
        )
    oos = hypothesis.get("oos")
    if oos:
        delta = oos["delta_vs_all_signals"]
        lines.append(
            f"- OOS check: date-EV delta {delta['date_equal_weighted_net_ev_delta_pct']}%, "
            f"CI {delta['ci95_pct']}, DD delta {delta['alternative_minus_reference_max_drawdown_pct']} pp."
        )
    return "\n".join(lines) + "\n"
