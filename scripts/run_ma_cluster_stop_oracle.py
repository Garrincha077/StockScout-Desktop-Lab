"""Ex-post stop-rule oracle for the frozen MA-cluster/RVOL event set.

This research harness deliberately optimizes on the full historical sample.
It never mutates the detector, ranking, production stop, market store, or scans.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.data.market_store import market_store_path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError):
        pass


@dataclass
class Accumulator:
    n: int = 0
    sum_r: float = 0.0
    sum_return: float = 0.0
    stopped: int = 0
    sum_mae_r: float = 0.0
    sum_mfe_r: float = 0.0
    risks: list[float] = field(default_factory=list)
    rs: list[float] = field(default_factory=list)
    nav_contributions: list[float] = field(default_factory=list)
    allocation_pcts: list[float] = field(default_factory=list)
    exit_reasons: dict[str, int] = field(default_factory=dict)
    binding_constraints: dict[str, int] = field(default_factory=dict)

    def add(self, row: Mapping[str, Any]) -> None:
        self.n += 1
        self.sum_r += float(row["r"])
        self.sum_return += float(row["net_return"])
        self.stopped += int(bool(row["stopped"]))
        self.sum_mae_r += float(row["mae_r"])
        self.sum_mfe_r += float(row["mfe_r"])
        self.risks.append(float(row["risk_pct"]))
        self.rs.append(float(row["r"]))
        reason = str(row["exit_reason"])
        self.exit_reasons[reason] = self.exit_reasons.get(reason, 0) + 1
        if row.get("nav_contribution") is not None:
            self.nav_contributions.append(float(row["nav_contribution"]))
            self.allocation_pcts.append(float(row["allocation_pct"]))
            constraint = str(row["binding_constraint"])
            self.binding_constraints[constraint] = self.binding_constraints.get(constraint, 0) + 1

    def summary(self) -> dict[str, Any]:
        if not self.n:
            return {"n": 0}
        ordered = sorted(self.rs)
        top_count = max(1, math.ceil(self.n * 0.01))
        without_top = ordered[:-top_count]
        positive_sum = sum(value for value in self.rs if value > 0)
        negative_sum = abs(sum(value for value in self.rs if value < 0))
        result = {
            "n": self.n,
            "mean_r": self.sum_r / self.n,
            "median_r": float(np.median(self.rs)),
            "p10_r": float(np.quantile(self.rs, 0.1)),
            "p90_r": float(np.quantile(self.rs, 0.9)),
            "p99_r": float(np.quantile(self.rs, 0.99)),
            "min_r": ordered[0],
            "max_r": ordered[-1],
            "positive_rate": sum(value > 0 for value in self.rs) / self.n,
            "profit_factor_r": positive_sum / negative_sum if negative_sum else None,
            "top_1pct_share_of_positive_r": sum(ordered[-top_count:]) / positive_sum if positive_sum else None,
            "mean_r_without_top_1pct": float(np.mean(without_top)) if without_top else None,
            "mean_net_return": self.sum_return / self.n,
            "stopout_rate": self.stopped / self.n,
            "mean_mae_r": self.sum_mae_r / self.n,
            "mean_mfe_r": self.sum_mfe_r / self.n,
            "median_risk_pct": float(np.median(self.risks)),
            "p90_risk_pct": float(np.quantile(self.risks, 0.9)),
            "exit_reason_counts": self.exit_reasons,
        }
        if self.nav_contributions:
            result.update(
                {
                    "mean_nav_contribution": float(np.mean(self.nav_contributions)),
                    "median_nav_contribution": float(np.median(self.nav_contributions)),
                    "mean_allocation_pct": float(np.mean(self.allocation_pcts)),
                    "binding_constraint_counts": self.binding_constraints,
                }
            )
        return result


def _position_size(
    outcome: Mapping[str, Any],
    event: Mapping[str, Any],
    config: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if not config:
        return dict(outcome)
    nav = float(config["initial_nav"])
    risk_budget = nav * float(config["risk_budget_pct"])
    risk_fraction = float(outcome["risk_pct"]) / 100.0
    candidates = {
        "risk_budget": risk_budget / risk_fraction,
        "position_cap": nav * float(config["max_position_pct"]),
        "adv_cap": float(event["avg_dollar_volume_50_prior"]) * float(config["max_adv_pct"]),
        "gross_cap": nav,
    }
    constraint, allocation = min(candidates.items(), key=lambda item: (item[1], item[0]))
    enriched = dict(outcome)
    enriched.update(
        {
            "allocation_dollars": allocation,
            "allocation_pct": allocation / nav,
            "nav_contribution": allocation * float(outcome["net_return"]) / nav,
            "binding_constraint": constraint,
        }
    )
    return enriched


def _float_grid(start: float, end: float, step: float) -> list[float]:
    count = round((end - start) / step)
    return [round(start + i * step, 6) for i in range(count + 1)]


def _candidate_names(spec: Mapping[str, Any]) -> list[str]:
    names = ["baseline_bundle_1pct"]
    names += [f"bundle_buffer_{value:g}pct" for value in spec["bundle_buffer_pcts"]]
    names += [
        f"fixed_risk_{value:g}pct"
        for value in _float_grid(
            spec["fixed_risk_start_pct"], spec["fixed_risk_end_pct"], spec["fixed_risk_step_pct"]
        )
    ]
    names += [
        f"signal_close_minus_{value:g}atr"
        for value in _float_grid(
            spec["atr_multiple_start"], spec["atr_multiple_end"], spec["atr_multiple_step"]
        )
    ]
    for source in ("signal_low", "confirmed_swing_low", "ema10", "ema20", "sma50"):
        names += [f"{source}_minus_{value:g}atr" for value in spec["structural_atr_buffers"]]
    for window in spec["trailing_low_windows"]:
        names += [
            f"low_{window}_minus_{value:g}atr" for value in spec["structural_atr_buffers"]
        ]
    names.append("nearest_structural")
    return list(dict.fromkeys(names))


def _atr20(daily: pd.DataFrame, pos: int) -> float | None:
    if pos < 19:
        return None
    view = daily.iloc[: pos + 1]
    previous = view["close"].shift(1)
    tr = pd.concat(
        [
            view["high"] - view["low"],
            (view["high"] - previous).abs(),
            (view["low"] - previous).abs(),
        ],
        axis=1,
    ).max(axis=1)
    value = float(tr.iloc[-20:].mean())
    return value if math.isfinite(value) and value > 0 else None


def _confirmed_swing_low(daily: pd.DataFrame, pos: int) -> float | None:
    # Two bars to the right must already be closed by the signal close.
    lows = daily["low"].to_numpy(dtype=float)
    for pivot in range(pos - 2, 1, -1):
        window = lows[pivot - 2 : pivot + 3]
        if len(window) == 5 and lows[pivot] <= float(np.min(window)):
            return float(lows[pivot])
    return None


def _level_candidates(
    daily: pd.DataFrame,
    signal_date: str,
    event: Mapping[str, Any],
    spec: Mapping[str, Any],
) -> tuple[dict[str, float | None], float | None]:
    stamp = pd.Timestamp(signal_date)
    if stamp not in daily.index:
        return {}, None
    pos = int(daily.index.get_loc(stamp))
    atr = _atr20(daily, pos)
    if atr is None:
        return {}, None
    close = float(daily["close"].iloc[pos])
    signal_low = float(daily["low"].iloc[pos])
    bundle_bottom = float(event["bundle_bottom"])
    swing = _confirmed_swing_low(daily, pos)
    prior = daily.iloc[: pos + 1]
    ema10 = float(prior["close"].ewm(span=10, adjust=False, min_periods=10).mean().iloc[-1])
    ema20 = float(prior["close"].ewm(span=20, adjust=False, min_periods=20).mean().iloc[-1])
    sma50 = float(prior["close"].rolling(50, min_periods=50).mean().iloc[-1])
    levels: dict[str, float | None] = {"baseline_bundle_1pct": float(event["research_stop"])}
    for value in spec["bundle_buffer_pcts"]:
        levels[f"bundle_buffer_{value:g}pct"] = bundle_bottom * (1.0 - float(value) / 100.0)
    for value in _float_grid(
        spec["atr_multiple_start"], spec["atr_multiple_end"], spec["atr_multiple_step"]
    ):
        levels[f"signal_close_minus_{value:g}atr"] = close - value * atr
    sources = {
        "signal_low": signal_low,
        "confirmed_swing_low": swing,
        "ema10": ema10,
        "ema20": ema20,
        "sma50": sma50,
    }
    for source, raw in sources.items():
        for value in spec["structural_atr_buffers"]:
            levels[f"{source}_minus_{value:g}atr"] = (
                None if raw is None or not math.isfinite(raw) else raw - float(value) * atr
            )
    for window in spec["trailing_low_windows"]:
        raw = float(prior["low"].iloc[-int(window) :].min()) if len(prior) >= int(window) else None
        for value in spec["structural_atr_buffers"]:
            levels[f"low_{window}_minus_{value:g}atr"] = (
                None if raw is None else raw - float(value) * atr
            )
    structural = [bundle_bottom, signal_low, swing, ema10, ema20, sma50]
    valid = [value for value in structural if value is not None and math.isfinite(value) and value < close]
    levels["nearest_structural"] = max(valid) if valid else None
    return levels, atr


def _load_daily(conn: duckdb.DuckDBPyConnection, ticker: str) -> pd.DataFrame | None:
    frame = conn.execute(
        """
        SELECT date, open, high, low, close
        FROM ohlcv_daily
        WHERE ticker = ? AND date BETWEEN DATE '2010-01-01' AND DATE '2026-08-01'
        ORDER BY date
        """,
        [ticker],
    ).fetchdf()
    if frame.empty:
        return None
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.set_index("date").sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    frame = frame.dropna(subset=["open", "high", "low", "close"])
    return frame if len(frame) >= 127 else None


def _simulate_one(
    daily: pd.DataFrame,
    signal_date: str,
    stop: float,
    horizon: int,
    slippage_bps: float,
    min_risk_pct: float,
    max_risk_pct: float,
) -> dict[str, Any] | None:
    entry_pos = int(daily.index.searchsorted(pd.Timestamp(signal_date), side="right"))
    end_pos = entry_pos + horizon - 1
    if entry_pos >= len(daily) or end_pos >= len(daily):
        return None
    raw_entry = float(daily["open"].iloc[entry_pos])
    entry = raw_entry * (1.0 + slippage_bps / 10_000.0)
    if not math.isfinite(stop) or stop <= 0 or stop >= entry:
        return None
    risk = entry - stop
    risk_pct = risk / entry * 100.0
    if risk_pct + 1e-9 < min_risk_pct or risk_pct - 1e-9 > max_risk_pct:
        return None
    window = daily.iloc[entry_pos : end_pos + 1]
    opens = window["open"].to_numpy(dtype=float)
    lows = window["low"].to_numpy(dtype=float)
    hits = np.flatnonzero((opens <= stop) | (lows <= stop))
    if len(hits):
        exit_offset = int(hits[0])
        if opens[exit_offset] <= stop:
            exit_price = opens[exit_offset] * (1.0 - slippage_bps / 10_000.0)
            reason = "gap_stop"
        else:
            exit_price = stop * (1.0 - slippage_bps / 10_000.0)
            reason = "intraday_stop"
    else:
        exit_offset = horizon - 1
        exit_price = float(window["close"].iloc[-1]) * (1.0 - slippage_bps / 10_000.0)
        reason = "horizon"
    active = window.iloc[: exit_offset + 1]
    return {
        "entry_date": daily.index[entry_pos].date().isoformat(),
        "entry_fill": entry,
        "stop": stop,
        "exit_date": daily.index[entry_pos + exit_offset].date().isoformat(),
        "r": (exit_price - entry) / risk,
        "net_return": exit_price / entry - 1.0,
        "stopped": reason != "horizon",
        "exit_reason": reason,
        "mae_r": (float(active["low"].min()) - entry) / risk,
        "mfe_r": (float(active["high"].max()) - entry) / risk,
        "risk_pct": risk_pct,
    }


def _stop_for_candidate(
    name: str,
    level: float | None,
    entry_fill: float,
) -> float | None:
    if name.startswith("fixed_risk_"):
        risk_pct = float(name.removeprefix("fixed_risk_").removesuffix("pct"))
        return entry_fill * (1.0 - risk_pct / 100.0)
    return level


def _load_spec(path: Path) -> dict[str, Any]:
    spec = json.loads(path.read_text(encoding="utf-8"))
    if not Path(spec["preregistration"]).is_file():
        raise ValueError("pre-registration must exist before the grid runs")
    return spec


def _round_tree(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _round_tree(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round_tree(item) for item in value]
    return value


def _rankings(
    metrics: Mapping[str, Any], baseline: str, minimum_coverage: float
) -> dict[str, Any]:
    baseline_3m = metrics[baseline]["full"]["3m"]["n"]
    baseline_6m = metrics[baseline]["full"]["6m"]["n"]
    rows: list[dict[str, Any]] = []
    for name, blocks in metrics.items():
        three, six = blocks["full"]["3m"], blocks["full"]["6m"]
        if not three.get("n") or not six.get("n"):
            continue
        coverage_3m = three["n"] / baseline_3m
        coverage_6m = six["n"] / baseline_6m
        rows.append(
            {
                "candidate": name,
                "mean_3m_r": three["mean_r"],
                "mean_6m_r": six["mean_r"],
                "balanced_r": min(three["mean_r"], six["mean_r"]),
                "mean_6m_net_return": six["mean_net_return"],
                "mean_6m_nav_contribution": six.get("mean_nav_contribution"),
                "coverage_3m": coverage_3m,
                "coverage_6m": coverage_6m,
                "eligible_main": min(coverage_3m, coverage_6m) >= minimum_coverage,
            }
        )
    eligible = [row for row in rows if row["eligible_main"]]

    def winner(key: str, pool: list[dict[str, Any]]) -> dict[str, Any] | None:
        return max(pool, key=lambda row: (row[key], row["coverage_6m"], row["candidate"])) if pool else None

    return {
        "coverage_constrained": {
            key: winner(key, eligible)
            for key in (
                "mean_3m_r",
                "mean_6m_r",
                "balanced_r",
                "mean_6m_net_return",
                "mean_6m_nav_contribution",
            )
            if eligible and eligible[0].get(key) is not None
        },
        "unconstrained": {
            key: winner(key, rows)
            for key in (
                "mean_3m_r",
                "mean_6m_r",
                "balanced_r",
                "mean_6m_net_return",
                "mean_6m_nav_contribution",
            )
            if rows and rows[0].get(key) is not None
        },
        "top_balanced": sorted(rows, key=lambda row: row["balanced_r"], reverse=True)[:15],
    }


def _common_feature_comparison(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}
    ordered = sorted(rows, key=lambda row: row["r"], reverse=True)
    top = ordered[: max(1, math.ceil(len(ordered) * 0.2))]
    numeric = (
        "relative_volume",
        "ma_width_pct",
        "extension_pct",
        "rs_6m",
        "overhead_pct",
        "risk_pct",
    )

    def median(group: list[dict[str, Any]], field_name: str) -> float | None:
        values = [float(row[field_name]) for row in group if row.get(field_name) is not None]
        return float(np.median(values)) if values else None

    def share(group: list[dict[str, Any]], field_name: str, value: Any = True) -> float:
        return sum(row.get(field_name) == value for row in group) / len(group)

    return {
        "definition": "top 20% of complete 6m paths by realized R versus all complete paths",
        "top_n": len(top),
        "all_n": len(rows),
        "numeric_medians": {
            field_name: {"top_20pct": median(top, field_name), "all": median(rows, field_name)}
            for field_name in numeric
        },
        "categorical_shares": {
            "weekly": {"top_20pct": share(top, "timeframe", "weekly"), "all": share(rows, "timeframe", "weekly")},
            "tier_1": {"top_20pct": share(top, "tier", 1), "all": share(rows, "tier", 1)},
            "long_base": {"top_20pct": share(top, "long_base"), "all": share(rows, "long_base")},
            "crash_base": {"top_20pct": share(top, "crash_base"), "all": share(rows, "crash_base")},
            "clear_supply": {"top_20pct": share(top, "clear_supply"), "all": share(rows, "clear_supply")},
            "trade_ready_risk": {"top_20pct": share(top, "trade_ready_risk"), "all": share(rows, "trade_ready_risk")},
        },
    }


def _trace_row(
    pair: Mapping[str, Any], outcome: Mapping[str, Any], candidate: str
) -> dict[str, Any]:
    event = pair["event"]
    row = {
        "pair_id": pair["pair_id"],
        "ticker": event["ticker"],
        "signal_date": event["signal_date"],
        "entry_date": outcome["entry_date"],
        "entry_fill": outcome["entry_fill"],
        "stop": outcome["stop"],
        "exit_date": outcome["exit_date"],
        "r": outcome["r"],
        "net_return": outcome["net_return"],
        "stopped": outcome["stopped"],
        "exit_reason": outcome["exit_reason"],
        "risk_pct": outcome["risk_pct"],
        "candidate": candidate,
        "block": pair["block"],
        "tier": event["tier"],
        "timeframe": event["timeframe"],
        "relative_volume": event["relative_volume"],
        "ma_width_pct": event["ma_width_pct"],
        "extension_pct": event["extension_pct"],
        "rs_6m": event["rs_6m"],
        "overhead_pct": event["overhead_pct"],
        "long_base": event["long_base"],
        "crash_base": event["crash_base"],
        "clear_supply": event["clear_supply"],
        "trade_ready_risk": event["trade_ready_risk"],
    }
    for field_name in (
        "allocation_dollars",
        "allocation_pct",
        "nav_contribution",
        "binding_constraint",
    ):
        if outcome.get(field_name) is not None:
            row[field_name] = outcome[field_name]
    return row


def _chart_points(daily: pd.DataFrame, trace: Mapping[str, Any]) -> list[dict[str, Any]]:
    signal = pd.Timestamp(trace["signal_date"])
    signal_pos = int(daily.index.get_loc(signal))
    end = min(len(daily), signal_pos + 127)
    start = max(0, signal_pos - 100)
    view = daily.iloc[start:end].copy()
    view["ema10"] = view["close"].ewm(span=10, adjust=False, min_periods=10).mean()
    view["ema20"] = view["close"].ewm(span=20, adjust=False, min_periods=20).mean()
    view["sma50"] = view["close"].rolling(50, min_periods=50).mean()
    return [
        {
            "date": index.date().isoformat(),
            **{
                column: (None if pd.isna(row[column]) else float(row[column]))
                for column in ("open", "high", "low", "close", "ema10", "ema20", "sma50")
            },
        }
        for index, row in view.iterrows()
    ]


def _markdown(report: Mapping[str, Any]) -> str:
    winners = report["rankings"]["coverage_constrained"]
    lines = [
        f"# {report['experiment']['experiment_id']}",
        "",
        "**Exploratory ex-post oracle - curve-fit, not a production recommendation.**",
        "",
        f"- Frozen input events: {report['input']['pair_records']} pairs",
        f"- Stop rules: {report['input']['candidate_rules']}",
        f"- Paths evaluated: {report['input']['paths_evaluated']}",
        "- Entry: next open; gap/intraday stops; 10 bps per side (25 bps stress).",
        "",
        "## Historical winners (>=90% baseline path coverage)",
        "",
        "| objective | rule | value | 3m coverage | 6m coverage |",
        "|---|---|---:|---:|---:|",
    ]
    for objective, row in winners.items():
        lines.append(
            f"| {objective} | {row['candidate']} | {row[objective]:.4f} | "
            f"{row['coverage_3m']:.1%} | {row['coverage_6m']:.1%} |"
        )
    objective = report["selection_objective"]
    selected = winners[objective]["candidate"]
    lines.extend(("", f"## Selected example rule ({objective}): `{selected}`", ""))
    lines.append("| slice | horizon | n | mean R | mean return | stopout | median risk |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for execution in ("base", "stress"):
        for block in ("full", "is", "oos"):
            for horizon in ("3m", "6m"):
                row = report["metrics"][execution][selected][block][horizon]
                lines.append(
                    f"| {execution}/{block} | {horizon} | {row.get('n', 0)} | "
                    f"{row.get('mean_r', 0):.4f} | {row.get('mean_net_return', 0):.2%} | "
                    f"{row.get('stopout_rate', 0):.1%} | {row.get('median_risk_pct', 0):.2f}% |"
                )
    lines.extend(("", "## Clairvoyant ceiling", ""))
    for horizon, row in report["clairvoyant_per_event_ceiling"].items():
        lines.append(
            f"- {horizon}: mean {row['mean_best_r']:.3f}R across {row['n']} paths. "
            "This chooses the stop after seeing each future path and is impossible to trade."
        )
    lines.extend((
        "",
        "## Interpretation",
        "",
        "The winner was selected on all 2016-2025 observations, so OOS is only a fragility slice, "
        "not an untouched validation. No production stop, detector, ranking, or report was changed.",
    ))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-pairs", type=int, default=0)
    parser.add_argument("--no-notify", action="store_true", required=True)
    args = parser.parse_args()
    if os.environ.get("STOCK_SCOUT_NO_NOTIFY") != "1":
        raise SystemExit("STOCK_SCOUT_NO_NOTIFY=1 is required")
    spec = _load_spec(args.spec)
    input_path = Path(spec["input_result"])
    digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
    if digest != spec["input_sha256"]:
        raise ValueError(f"input SHA-256 mismatch: {digest}")
    source = json.loads(input_path.read_text(encoding="utf-8"))
    pairs = source["pair_records"][: args.max_pairs or None]
    pair_ids = [row["pair_id"] for row in pairs]
    if len(pair_ids) != len(set(pair_ids)):
        raise ValueError("duplicate pair_id in frozen input")
    settings = load_config(str(args.config))
    db_path = market_store_path(settings)
    conn = duckdb.connect(str(db_path), read_only=True)
    candidates = _candidate_names(spec)
    stats: dict[str, Any] = {
        execution: {
            name: {
                block: {horizon: Accumulator() for horizon in spec["horizons"]}
                for block in ("full", "is", "oos")
            }
            for name in candidates
        }
        for execution in ("base", "stress")
    }
    oracle: dict[str, list[float]] = {horizon: [] for horizon in spec["horizons"]}
    cache: dict[str, pd.DataFrame | None] = {}
    missing_daily = 0
    missing_signal = 0
    paths_evaluated = 0
    for index, pair in enumerate(pairs, start=1):
        event = pair["event"]
        ticker = event["ticker"]
        if ticker not in cache:
            cache[ticker] = _load_daily(conn, ticker)
        daily = cache[ticker]
        if daily is None:
            missing_daily += 1
            continue
        levels, _ = _level_candidates(daily, event["signal_date"], event, spec)
        if not levels:
            missing_signal += 1
            continue
        best_for_event: dict[str, float] = {}
        for execution, bps in (
            ("base", float(spec["base_slippage_bps_per_side"])),
            ("stress", float(spec["stress_slippage_bps_per_side"])),
        ):
            entry_pos = int(daily.index.searchsorted(pd.Timestamp(event["signal_date"]), side="right"))
            if entry_pos >= len(daily):
                continue
            entry_fill = float(daily["open"].iloc[entry_pos]) * (1.0 + bps / 10_000.0)
            for name in candidates:
                stop = _stop_for_candidate(name, levels.get(name), entry_fill)
                if stop is None:
                    continue
                for horizon, bars in spec["horizons"].items():
                    outcome = _simulate_one(
                        daily,
                        event["signal_date"],
                        float(stop),
                        int(bars),
                        bps,
                        float(spec["min_risk_pct"]),
                        float(spec["max_risk_pct"]),
                    )
                    if outcome is None:
                        continue
                    outcome = _position_size(outcome, event, spec.get("position_sizing"))
                    paths_evaluated += 1
                    for block in ("full", pair["block"]):
                        stats[execution][name][block][horizon].add(outcome)
                    if execution == "base":
                        best_for_event[horizon] = max(best_for_event.get(horizon, -math.inf), float(outcome["r"]))
        for horizon, value in best_for_event.items():
            oracle[horizon].append(value)
        if index % 250 == 0:
            print(f"events {index}/{len(pairs)}; loaded {len(cache)} ticker paths")
    conn.close()
    summarized: dict[str, Any] = {
        execution: {
            name: {
                block: {horizon: acc.summary() for horizon, acc in horizons.items()}
                for block, horizons in blocks.items()
            }
            for name, blocks in by_name.items()
        }
        for execution, by_name in stats.items()
    }
    rankings = _rankings(
        summarized["base"], "baseline_bundle_1pct", float(spec["min_baseline_path_coverage"])
    )
    selection_objective = str(spec.get("example_selection_objective", "balanced_r"))
    selected = rankings["coverage_constrained"][selection_objective]["candidate"]
    traces: list[dict[str, Any]] = []
    for pair in pairs:
        event = pair["event"]
        daily = cache.get(event["ticker"])
        if daily is None:
            continue
        levels, _ = _level_candidates(daily, event["signal_date"], event, spec)
        entry_pos = int(daily.index.searchsorted(pd.Timestamp(event["signal_date"]), side="right"))
        if not levels or entry_pos >= len(daily):
            continue
        entry_fill = float(daily["open"].iloc[entry_pos]) * (
            1.0 + float(spec["base_slippage_bps_per_side"]) / 10_000.0
        )
        stop = _stop_for_candidate(selected, levels.get(selected), entry_fill)
        if stop is None:
            continue
        outcome = _simulate_one(
            daily,
            event["signal_date"],
            float(stop),
            int(spec["horizons"]["6m"]),
            float(spec["base_slippage_bps_per_side"]),
            float(spec["min_risk_pct"]),
            float(spec["max_risk_pct"]),
        )
        if outcome is not None:
            outcome = _position_size(outcome, event, spec.get("position_sizing"))
            traces.append(_trace_row(pair, outcome, selected))
    top_examples: list[dict[str, Any]] = []
    seen_tickers: set[str] = set()
    for trace in sorted(traces, key=lambda row: row["r"], reverse=True):
        if trace["ticker"] in seen_tickers:
            continue
        enriched = dict(trace)
        enriched["chart_points"] = _chart_points(cache[trace["ticker"]], trace)
        top_examples.append(enriched)
        seen_tickers.add(trace["ticker"])
        if len(top_examples) == 8:
            break
    worst_examples = sorted(traces, key=lambda row: row["r"])[:8]
    report = _round_tree(
        {
            "experiment": spec,
            "method": {
                "status": "exploratory_full_sample_oracle",
                "selection_sample": "all 2016-2025 frozen events",
                "entry": "next-session open",
                "stops": "static rule; daily OHLC gap/intraday execution; no clamp",
                "production_change": "none",
            },
            "input": {
                "input_path": str(input_path),
                "verified_sha256": digest,
                "database": str(db_path),
                "pair_records": len(pairs),
                "candidate_rules": len(candidates),
                "tickers_loaded": len(cache),
                "missing_daily": missing_daily,
                "missing_signal": missing_signal,
                "paths_evaluated": paths_evaluated,
            },
            "metrics": summarized,
            "rankings": rankings,
            "selection_objective": selection_objective,
            "selected_example_rule": selected,
            "top_examples": top_examples,
            "worst_examples": worst_examples,
            "common_features": _common_feature_comparison(traces),
            "clairvoyant_per_event_ceiling": {
                horizon: {
                    "n": len(values),
                    "mean_best_r": float(np.mean(values)) if values else None,
                    "median_best_r": float(np.median(values)) if values else None,
                }
                for horizon, values in oracle.items()
            },
            "data_quality": {
                "unique_pair_ids": len(set(pair_ids)),
                "input_hash_verified": True,
                "source_store_limitation": source.get("data_quality", {}).get(
                    "security_master_limitation"
                ),
                "path_missingness_is_reported_not_imputed": True,
            },
        }
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path = args.out.with_suffix(".json"), args.out.with_suffix(".md")
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(_markdown(report), encoding="utf-8")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
