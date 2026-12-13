"""Audit the preregistered scan-time Preferred MA v1 score on frozen pairs."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from stock_scout.research.ma_cluster_preferred import build_ma_cluster_research_profile


def _weekly(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.resample("W-FRI").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    ).dropna(subset=["close"])


def _bootstrap(values: pd.DataFrame, cluster: str, reps: int, seed: int) -> list[float | None]:
    if values.empty:
        return [None, None]
    groups = {key: part["paired_excess_r"].to_numpy(float) for key, part in values.groupby(cluster)}
    keys = list(groups)
    rng = np.random.default_rng(seed)
    estimates = []
    for _ in range(reps):
        sampled = rng.choice(keys, size=len(keys), replace=True)
        estimates.append(float(np.concatenate([groups[key] for key in sampled]).mean()))
    return [round(float(v), 6) for v in np.percentile(estimates, [2.5, 97.5])]


def _stats(rows: pd.DataFrame, horizon: str, mode: str, monster_cutoff: float) -> dict[str, Any]:
    records = []
    for row in rows.itertuples(index=False):
        execution = getattr(row, mode)
        pick = execution["pick"]["horizons"].get(horizon)
        control = execution["control"]["horizons"].get(horizon)
        if not pick or not control:
            continue
        records.append(
            {
                "issuer": row.issuer,
                "signal_date": row.signal_date,
                "half_year": f"{row.signal_date[:4]}-H{1 if int(row.signal_date[5:7]) <= 6 else 2}",
                "pick_r": float(pick["r"]),
                "paired_excess_r": float(pick["r"] - control["r"]),
                "stopped": bool(pick["stopped"]),
            }
        )
    frame = pd.DataFrame(records)
    if frame.empty:
        return {"n": 0}
    return {
        "n": len(frame),
        "mean_pick_r": round(float(frame["pick_r"].mean()), 6),
        "mean_paired_excess_r": round(float(frame["paired_excess_r"].mean()), 6),
        "monster_rate_pct": round(float((frame["pick_r"] >= monster_cutoff).mean() * 100.0), 3),
        "stopout_pct": round(float(frame["stopped"].mean() * 100.0), 3),
        "issuer_cluster_ci": _bootstrap(frame, "issuer", 500, 731),
        "half_year_block_ci": _bootstrap(frame, "half_year", 500, 977),
    }


def _spy_regimes(database: Path, dates: list[str]) -> dict[str, str]:
    con = duckdb.connect(str(database), read_only=True)
    try:
        spy = con.execute(
            "SELECT date, close FROM ohlcv_daily WHERE ticker='SPY' ORDER BY date"
        ).fetchdf()
    finally:
        con.close()
    if spy.empty:
        return {day: "unavailable" for day in dates}
    spy["date"] = pd.to_datetime(spy["date"])
    spy = spy.set_index("date")["close"].astype(float)
    sma200 = spy.rolling(200, min_periods=200).mean()
    out = {}
    for day in dates:
        eligible = spy.index[spy.index <= pd.Timestamp(day)]
        if not len(eligible):
            out[day] = "unavailable"
            continue
        idx = eligible[-1]
        pos = spy.index.get_loc(idx)
        if pos < 220 or pd.isna(sma200.iloc[pos]):
            out[day] = "unavailable"
        elif spy.iloc[pos] >= sma200.iloc[pos] and sma200.iloc[pos] > sma200.iloc[pos - 20]:
            out[day] = "supportive"
        elif spy.iloc[pos] < sma200.iloc[pos] and sma200.iloc[pos] < sma200.iloc[pos - 20]:
            out[day] = "hostile"
        else:
            out[day] = "neutral"
    return out


def run(result_path: Path, ohlcv_path: Path, database: Path) -> dict[str, Any]:
    source = json.loads(result_path.read_text(encoding="utf-8"))
    pairs = source["pair_records"]
    bars = pd.read_parquet(ohlcv_path)
    bars["ticker"] = bars["ticker"].astype(str).str.upper()
    bars["date"] = pd.to_datetime(bars["date"])
    histories = {
        ticker: part.sort_values("date").set_index("date")[["open", "high", "low", "close", "volume"]]
        for ticker, part in bars.groupby("ticker", sort=False)
    }
    regimes = _spy_regimes(database, sorted({pair["event"]["signal_date"] for pair in pairs}))
    enriched = []
    missing = []
    for pair in pairs:
        event = pair["event"]
        ticker = event["ticker"]
        history = histories.get(ticker)
        if history is None:
            missing.append(event["event_id"])
            continue
        frame = history.loc[: pd.Timestamp(event["signal_date"])]
        if event["timeframe"] == "weekly":
            frame = _weekly(frame)
        assessment = {
            "available": True,
            "ma_width_pct": event["ma_width_pct"],
            "bundle_top": event["bundle_top"],
            "research_stop_level": event["research_stop"],
            "relative_volume": event["relative_volume"],
            "extension_above_bundle_pct": event["extension_pct"],
            "above_bundle": True,
        }
        profile = build_ma_cluster_research_profile(
            frame,
            timeframe=event["timeframe"],
            assessment=assessment,
            context=event,
        )
        enriched.append(
            {
                "pair_id": pair["pair_id"],
                "block": pair["block"],
                "ticker": ticker,
                "issuer": event["issuer"],
                "signal_date": event["signal_date"],
                "year": event["signal_date"][:4],
                "timeframe": event["timeframe"],
                "regime": regimes[event["signal_date"]],
                "points": profile["points"],
                "score": profile["score"],
                "profile": profile,
                "base": pair["base"],
                "stress": pair["stress"],
            }
        )
    frame = pd.DataFrame(enriched)
    complete = frame[frame["points"].notna()].copy()
    cutoffs = {}
    for block in ("is", "oos"):
        values = [row["base"]["pick"]["horizons"]["6m"]["r"] for row in enriched if row["block"] == block]
        cutoffs[block] = float(np.percentile(values, 90))

    def summarize(subset: pd.DataFrame) -> dict[str, Any]:
        result = {}
        for mode in ("base", "stress"):
            result[mode] = {}
            for horizon in ("3m", "6m"):
                block = str(subset.iloc[0]["block"]) if len(subset) and subset["block"].nunique() == 1 else "oos"
                result[mode][horizon] = _stats(subset, horizon, mode, cutoffs.get(block, cutoffs["oos"]))
        return result

    buckets = {}
    for block in ("is", "oos"):
        part = complete[complete["block"] == block]
        buckets[block] = {
            str(points): summarize(part[part["points"] == points])
            for points in range(7)
            if not part[part["points"] == points].empty
        }
        buckets[block][">=4"] = summarize(part[part["points"] >= 4])
        buckets[block]["all"] = summarize(part)
    selected = complete[(complete["block"] == "oos") & (complete["points"] >= 4)]
    six_r = np.array([row["base"]["pick"]["horizons"]["6m"]["r"] for row in selected.to_dict("records")])
    positive = np.sort(six_r[six_r > 0])[::-1]
    top_n = max(1, int(np.ceil(len(six_r) * 0.01))) if len(six_r) else 0
    concentration = {
        "selected_oos_n": len(selected),
        "max_date_share_pct": round(max(Counter(selected["signal_date"]).values(), default=0) / max(1, len(selected)) * 100, 3),
        "max_issuer_share_pct": round(max(Counter(selected["issuer"]).values(), default=0) / max(1, len(selected)) * 100, 3),
        "top_1pct_positive_r_share_pct": round(float(positive[:top_n].sum() / positive.sum() * 100), 3) if len(positive) and positive.sum() else None,
    }
    cells = {}
    for block in ("is", "oos"):
        block_frame = complete[complete["block"] == block]
        cells[block] = {}
        for field in ("timeframe", "year", "regime"):
            cells[block][field] = {
                str(value): summarize(part)
                for value, part in block_frame.groupby(field, sort=True)
            }
    return {
        "experiment": "preferred_ma_breakouts_v1_scan_time_audit",
        "status": "retrospective_only_not_production_edge",
        "preregistration": "docs/prereg/2026-08-09-preferred-ma-breakouts-v1.md",
        "input_pairs": len(pairs),
        "complete_profiles": len(complete),
        "incomplete_profiles": len(frame) - len(complete),
        "missing_event_ids": missing,
        "monster_cutoff_6m_r": cutoffs,
        "score_buckets": buckets,
        "cells": cells,
        "concentration": concentration,
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Preferred MA Breakouts v1 - scan-time retrospective audit",
        "",
        f"**Status: `{report['status']}`.** 2023-2025 is not an untouched holdout.",
        "",
        f"- Frozen pairs: {report['input_pairs']}",
        f"- Complete six-component profiles: {report['complete_profiles']}",
        f"- Incomplete profiles excluded from score comparisons: {report['incomplete_profiles']}",
        "",
        "| Block | Cohort | n | mean 6m R | paired excess R | monster rate |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for block in ("is", "oos"):
        for cohort in ("all", ">=4"):
            metric = report["score_buckets"][block][cohort]["base"]["6m"]
            lines.append(
                f"| {block.upper()} | {cohort} | {metric.get('n', 0)} | {metric.get('mean_pick_r', 0):+.3f} | "
                f"{metric.get('mean_paired_excess_r', 0):+.3f} | {metric.get('monster_rate_pct', 0):.1f}% |"
            )
    c = report["concentration"]
    lines.extend(
        [
            "",
            "## OOS score ≥4 concentration",
            "",
            f"- n: {c['selected_oos_n']}",
            f"- maximum signal-date share: {c['max_date_share_pct']}%",
            f"- maximum issuer share: {c['max_issuer_share_pct']}%",
            f"- top 1% share of positive 6m R: {c['top_1pct_positive_r_share_pct']}%",
            "",
            "The score remains an experimental preference matcher and does not change production ranking or sizing.",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, default=Path("walkforward_export/result.json"))
    parser.add_argument("--ohlcv", type=Path, default=Path("walkforward_export/ohlcv.parquet"))
    parser.add_argument("--database", type=Path, default=Path("reports_benchmark/setup_lab_pilot/store/market.duckdb"))
    parser.add_argument("--out", type=Path, default=Path("reports_benchmark/preferred_ma_breakouts_v1/result"))
    args = parser.parse_args()
    report = run(args.result, args.ohlcv, args.database)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    args.out.with_suffix(".md").write_text(_markdown(report), encoding="utf-8")
    print(args.out.with_suffix(".md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
