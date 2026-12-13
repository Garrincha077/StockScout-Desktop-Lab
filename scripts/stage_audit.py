"""Read-only Weinstein stage audit on cached weekly data.

Examples:
  python scripts/stage_audit.py --tickers AAPL,MSFT,NVDA,NOK,CVNA
  python scripts/stage_audit.py --tickers NOK,CVNA,AEVA --dates 2024-12-27,2025-03-21,latest
  python scripts/stage_audit.py --ticker-file config/liquid_backtest_tickers.txt --sample 50 --seed 7
  python scripts/stage_audit.py --tickers CVNA --dates 2024-01-05 --expect CVNA:2024-01-05:2
  python scripts/stage_audit.py --all-cached --sample 500 --cadence monthly --start 2021-01-01 --end 2025-12-31
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.pipeline.stage_classifier import classify_stage


DEFAULT_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "TSLA", "NOK", "CVNA", "BABA", "FSLY", "ASAN", "KC"]
SKIP_TICKERS = {"SPY", "QQQ", "DIA", "IWM", "VIX", "^VIX", "^GSPC", "HYG"}


def _load_frame(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_parquet(path)
    except Exception:  # noqa: BLE001
        return None
    if df.empty or "date" not in df.columns:
        return None
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"])
    out = out.set_index("date").sort_index()
    return out[~out.index.duplicated(keep="last")]


def _parse_csv_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip().upper() for item in value.replace(",", "\n").splitlines() if item.strip()]


def _read_ticker_file(path: str | None) -> list[str]:
    if not path:
        return []
    text = Path(path).read_text(encoding="utf-8")
    tickers: list[str] = []
    for raw in text.replace(",", "\n").splitlines():
        item = raw.split("#", 1)[0].strip().upper()
        if item:
            tickers.append(item)
    return tickers


def _target_date(index: pd.DatetimeIndex, value: str) -> pd.Timestamp | None:
    if value.lower() == "latest":
        return index[-1] if len(index) else None
    target = pd.Timestamp(value)
    pos = index.get_indexer([target], method="ffill")[0]
    if pos < 0:
        return None
    return pd.Timestamp(index[pos])


def _period_dates(
    index: pd.DatetimeIndex,
    cadence: str,
    start: str | None,
    end: str | None,
    max_forward_weeks: int,
    max_dates: int,
) -> list[str]:
    idx = index
    if start:
        idx = idx[idx >= pd.Timestamp(start)]
    if end:
        idx = idx[idx <= pd.Timestamp(end)]
    if max_forward_weeks > 0 and len(index) > max_forward_weeks:
        latest_with_forward = index[-(max_forward_weeks + 1)]
        idx = idx[idx <= latest_with_forward]
    if len(idx) == 0:
        return []
    if cadence == "weekly":
        dates = pd.DatetimeIndex(idx)
    else:
        rule = "M" if cadence == "monthly" else "Q"
        s = pd.Series(idx, index=idx)
        dates = pd.DatetimeIndex(s.groupby(s.dt.to_period(rule)).max().values)
    out = [str(pd.Timestamp(d).date()) for d in dates]
    if max_dates > 0:
        out = out[-max_dates:]
    return out


def _forward_return(weekly: pd.DataFrame, date: pd.Timestamp, weeks: int) -> float | None:
    if weeks <= 0 or "close" not in weekly.columns:
        return None
    idx = weekly.index
    pos = idx.get_indexer([date], method="ffill")[0]
    if pos < 0 or pos + weeks >= len(idx):
        return None
    entry = float(weekly["close"].iloc[pos])
    exit_ = float(weekly["close"].iloc[pos + weeks])
    if entry <= 0 or pd.isna(entry) or pd.isna(exit_):
        return None
    return exit_ / entry - 1.0


def _agg(values: list[float]) -> dict[str, float | int]:
    """Aggregate values that are already expressed in percentage points."""
    vals = [float(v) for v in values if v is not None and pd.notna(v)]
    if not vals:
        return {"n": 0}
    return {
        "n": len(vals),
        "mean_pct": round(statistics.mean(vals), 2),
        "median_pct": round(statistics.median(vals), 2),
        "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1),
    }


def _stage_summary(rows: list[dict[str, Any]], forward_weeks: list[int]) -> dict[str, Any]:
    ok_rows = [r for r in rows if r.get("status") == "ok" and r.get("stage") is not None]
    out: dict[str, Any] = {
        "rows": len(rows),
        "classified_rows": len(ok_rows),
        "stage_counts": {},
        "by_date_stage_counts": {},
        "by_stage": {},
        "by_substage": {},
        "by_stage_range_state": {},
        "by_stage_trade_bias": {},
        "by_stage_quality_bucket": {},
        "by_touch_bucket": {},
        "by_breakout_volume_bucket": {},
        "by_breakdown_volume_bucket": {},
        "short_by_substage": {},
        "short_by_trade_bias": {},
        "sanity": {},
    }
    stage_counts: dict[str, int] = {}
    date_counts: dict[str, dict[str, int]] = {}
    for row in ok_rows:
        stage = str(row.get("stage"))
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
        date = str(row.get("date"))
        date_counts.setdefault(date, {})
        date_counts[date][stage] = date_counts[date].get(stage, 0) + 1
    out["stage_counts"] = dict(sorted(stage_counts.items()))
    out["by_date_stage_counts"] = {d: dict(sorted(c.items())) for d, c in sorted(date_counts.items())}

    def _quality_bucket(row: dict[str, Any]) -> str:
        score = row.get("stage_quality_score")
        if score is None:
            return "unknown"
        score = float(score)
        if score >= 80:
            return "80_plus"
        if score >= 65:
            return "65_79"
        if score >= 50:
            return "50_64"
        return "under_50"

    def _touch_bucket(row: dict[str, Any]) -> str:
        touches = int(row.get("support_touches") or 0) + int(row.get("resistance_touches") or 0)
        if touches >= 8:
            return "8_plus"
        if touches >= 5:
            return "5_7"
        if touches >= 3:
            return "3_4"
        return "under_3"

    def _volume_bucket(value: Any) -> str:
        if value is None:
            return "none"
        value = float(value)
        if value >= 2.0:
            return "2x_plus"
        if value >= 1.5:
            return "1.5_2x"
        if value >= 1.0:
            return "1_1.5x"
        return "under_1x"

    def block_for(key_name: str, *, rows_filter=None, short: bool = False) -> dict[str, Any]:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for row in ok_rows:
            if rows_filter is not None and not rows_filter(row):
                continue
            key = row.get(key_name)
            if key is None or key == "":
                continue
            buckets.setdefault(str(key), []).append(row)
        block: dict[str, Any] = {}
        for key, bucket_rows in sorted(buckets.items()):
            stats: dict[str, Any] = {"n_rows": len(bucket_rows)}
            for weeks in forward_weeks:
                prefix = "short_" if short else "fwd_"
                ex_key = f"short_ex_inv_spy_{weeks}w" if short else f"ex_spy_{weeks}w"
                returns = [r[f"{prefix}{weeks}w"] for r in bucket_rows if r.get(f"{prefix}{weeks}w") is not None]
                excess = [r[ex_key] for r in bucket_rows if r.get(ex_key) is not None]
                stats[f"{weeks}w"] = {
                    **_agg(returns),
                    ("excess_vs_inverse_spy" if short else "excess_vs_spy"): _agg(excess),
                }
            block[key] = stats
        return block

    for row in ok_rows:
        row["stage_quality_bucket"] = _quality_bucket(row)
        row["touch_bucket"] = _touch_bucket(row)
        row["breakout_volume_bucket"] = _volume_bucket(row.get("breakout_volume_ratio"))
        row["breakdown_volume_bucket"] = _volume_bucket(row.get("breakdown_volume_ratio"))

    out["by_stage"] = block_for("stage")
    out["by_substage"] = block_for("substage")
    out["by_stage_range_state"] = block_for("stage_range_state")
    out["by_stage_trade_bias"] = block_for("stage_trade_bias")
    out["by_stage_quality_bucket"] = block_for("stage_quality_bucket")
    out["by_touch_bucket"] = block_for("touch_bucket")
    out["by_breakout_volume_bucket"] = block_for("breakout_volume_bucket")
    out["by_breakdown_volume_bucket"] = block_for("breakdown_volume_bucket")
    out["short_by_substage"] = block_for("substage", rows_filter=lambda r: r.get("stage_trade_bias") == "short", short=True)
    out["short_by_trade_bias"] = block_for("stage_trade_bias", rows_filter=lambda r: r.get("stage_trade_bias") == "short", short=True)
    out["sanity"] = {
        "stage2_inside_range": sum(1 for r in ok_rows if r.get("stage") == 2 and r.get("stage_range_state") == "inside_range"),
        "stage4_inside_range": sum(1 for r in ok_rows if r.get("stage") == 4 and r.get("stage_range_state") == "inside_range"),
        "stage2_with_falling_ma": sum(1 for r in ok_rows if r.get("stage") == 2 and r.get("ma_direction") == "falling"),
        "stage4_with_rising_ma": sum(1 for r in ok_rows if r.get("stage") == 4 and r.get("ma_direction") == "rising"),
        "stage1_near_range_high": sum(1 for r in ok_rows if r.get("stage") == 1 and (r.get("range_position") or r.get("range_pos") or 0) >= 0.8),
        "stage3_near_range_low": sum(1 for r in ok_rows if r.get("stage") == 3 and (r.get("range_position") or r.get("range_pos") or 1) <= 0.2),
        "stage2_without_positive_mansfield": sum(1 for r in ok_rows if r.get("stage") == 2 and (r.get("mansfield_rs") is not None and r.get("mansfield_rs") < 0)),
        "stage4_with_positive_mansfield": sum(1 for r in ok_rows if r.get("stage") == 4 and (r.get("mansfield_rs") is not None and r.get("mansfield_rs") > 0)),
    }
    return out


def _write_summary_markdown(path: Path, summary: dict[str, Any], forward_weeks: list[int]) -> None:
    lines: list[str] = []
    lines.append("# Stage Audit Summary")
    lines.append("")
    lines.append(f"- Rows: {summary.get('rows')}")
    lines.append(f"- Classified rows: {summary.get('classified_rows')}")
    lines.append(f"- Stage counts: `{summary.get('stage_counts')}`")
    lines.append(f"- Sanity: `{summary.get('sanity')}`")
    lines.append("")
    lines.append("## By Stage")
    lines.append("| Stage | Rows | " + " | ".join(f"{w}w mean/med/win/exSPY" for w in forward_weeks) + " |")
    lines.append("| --- | --- | " + " | ".join("---" for _ in forward_weeks) + " |")
    for stage, block in (summary.get("by_stage") or {}).items():
        cells = []
        for weeks in forward_weeks:
            stat = block.get(f"{weeks}w", {}) or {}
            ex = stat.get("excess_vs_spy", {}) or {}
            cells.append(f"{stat.get('mean_pct')} / {stat.get('median_pct')} / {stat.get('win_rate_pct')} / {ex.get('mean_pct')}")
        lines.append(f"| {stage} | {block.get('n_rows')} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## By Substage")
    lines.append("| Substage | Rows | " + " | ".join(f"{w}w mean/med/win/exSPY" for w in forward_weeks) + " |")
    lines.append("| --- | --- | " + " | ".join("---" for _ in forward_weeks) + " |")
    for substage, block in (summary.get("by_substage") or {}).items():
        cells = []
        for weeks in forward_weeks:
            stat = block.get(f"{weeks}w", {}) or {}
            ex = stat.get("excess_vs_spy", {}) or {}
            cells.append(f"{stat.get('mean_pct')} / {stat.get('median_pct')} / {stat.get('win_rate_pct')} / {ex.get('mean_pct')}")
        lines.append(f"| {substage} | {block.get('n_rows')} | " + " | ".join(cells) + " |")

    def add_block(title: str, key: str, *, short: bool = False) -> None:
        block_obj = summary.get(key) or {}
        if not block_obj:
            return
        lines.append("")
        lines.append(f"## {title}")
        label = "short mean/med/win/exInvSPY" if short else "mean/med/win/exSPY"
        lines.append("| Bucket | Rows | " + " | ".join(f"{w}w {label}" for w in forward_weeks) + " |")
        lines.append("| --- | --- | " + " | ".join("---" for _ in forward_weeks) + " |")
        for bucket, block in block_obj.items():
            cells = []
            for weeks in forward_weeks:
                stat = block.get(f"{weeks}w", {}) or {}
                ex = stat.get("excess_vs_inverse_spy" if short else "excess_vs_spy", {}) or {}
                cells.append(f"{stat.get('mean_pct')} / {stat.get('median_pct')} / {stat.get('win_rate_pct')} / {ex.get('mean_pct')}")
            lines.append(f"| {bucket} | {block.get('n_rows')} | " + " | ".join(cells) + " |")

    add_block("By Range State", "by_stage_range_state")
    add_block("By Trade Bias", "by_stage_trade_bias")
    add_block("By Stage Quality", "by_stage_quality_bucket")
    add_block("By Touch Count", "by_touch_bucket")
    add_block("By Breakout Volume", "by_breakout_volume_bucket")
    add_block("By Breakdown Volume", "by_breakdown_volume_bucket")
    add_block("Short Metrics By Substage", "short_by_substage", short=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _parse_expectations(values: list[str]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for raw in values:
        parts = raw.split(":")
        if len(parts) != 3:
            raise ValueError(f"Bad --expect value {raw!r}; use TICKER:YYYY-MM-DD:STAGE")
        ticker, date_s, stage_s = parts
        out[(ticker.upper(), str(pd.Timestamp(date_s).date()))] = int(stage_s)
    return out


def _row(
    ticker: str,
    date: pd.Timestamp,
    weekly: pd.DataFrame,
    spy_weekly: pd.DataFrame | None,
    cfg: Any,
) -> dict[str, Any]:
    sliced = weekly.loc[:date]
    bench = spy_weekly.loc[:date] if spy_weekly is not None else None
    result = classify_stage(
        sliced["close"],
        sliced["volume"] if "volume" in sliced.columns else None,
        bench["close"] if bench is not None and "close" in bench.columns else None,
        cfg,
    )
    if not result:
        return {"ticker": ticker, "date": str(date.date()), "status": "insufficient_history"}
    return {
        "ticker": ticker,
        "date": str(date.date()),
        "status": "ok",
        "stage": result.get("stage"),
        "substage": result.get("substage"),
        "transition": result.get("transition"),
        "price": result.get("price"),
        "sma_30w": result.get("sma_30w"),
        "ext_pct": result.get("ext_pct"),
        "ma_direction": result.get("ma_direction"),
        "slope_pct": result.get("slope_pct"),
        "range_pos": result.get("range_pos"),
        "range_52w_pos": result.get("range_52w_pos"),
        "range_104w_pos": result.get("range_104w_pos"),
        "range_156w_pos": result.get("range_156w_pos"),
        "mansfield_rs": result.get("mansfield_rs"),
        "mansfield_rising": result.get("mansfield_rising"),
        "weeks_since_breakout": result.get("weeks_since_breakout"),
        "volume_ratio": result.get("volume_ratio"),
        "volume_confirms": result.get("volume_confirms"),
        "broke_resistance": result.get("broke_resistance"),
        "confidence": result.get("confidence"),
        "stage_quality_score": result.get("stage_quality_score"),
        "stage_trade_bias": result.get("stage_trade_bias"),
        "stage_range_state": result.get("stage_range_state"),
        "support_zone_low": result.get("support_zone_low"),
        "support_zone_high": result.get("support_zone_high"),
        "resistance_zone_low": result.get("resistance_zone_low"),
        "resistance_zone_high": result.get("resistance_zone_high"),
        "support_touches": result.get("support_touches"),
        "resistance_touches": result.get("resistance_touches"),
        "range_age_weeks": result.get("range_age_weeks"),
        "range_depth_pct": result.get("range_depth_pct"),
        "range_position": result.get("range_position"),
        "ma_whipsaw_count": result.get("ma_whipsaw_count"),
        "stage_origin": result.get("stage_origin"),
        "stage_context_years": result.get("stage_context_years"),
        "breakout_volume_ratio": result.get("breakout_volume_ratio"),
        "breakdown_volume_ratio": result.get("breakdown_volume_ratio"),
        "short_quality_score": result.get("short_quality_score"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Weinstein stage classification from cached weekly data.")
    parser.add_argument("--provider", default="yfinance")
    parser.add_argument("--tickers", default="", help="Comma/newline separated tickers. Defaults to known examples.")
    parser.add_argument("--ticker-file", default=None, help="Optional ticker file.")
    parser.add_argument("--all-cached", action="store_true", help="Use all cached weekly tickers, minus broad benchmark proxies.")
    parser.add_argument("--dates", default="latest", help="Comma-separated dates or latest.")
    parser.add_argument("--cadence", choices=["manual", "weekly", "monthly", "quarterly"], default="manual", help="Generate point-in-time dates instead of --dates.")
    parser.add_argument("--start", default=None, help="Start date for generated cadence dates.")
    parser.add_argument("--end", default=None, help="End date for generated cadence dates.")
    parser.add_argument("--max-dates", type=int, default=0, help="Keep only the most recent N generated dates.")
    parser.add_argument("--forward-weeks", default="4,13,26", help="Comma-separated forward weekly horizons for calibration summary.")
    parser.add_argument("--sample", type=int, default=0, help="Deterministic sample size after ticker selection.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--expect", action="append", default=[], help="Assertion TICKER:YYYY-MM-DD:STAGE.")
    parser.add_argument("--out", default=None, help="Optional JSON output path. CSV is written beside it.")
    args = parser.parse_args()

    settings = load_config()
    weekly_dir = settings.project_root / settings.cache.base_dir / args.provider / "weekly"
    spy_weekly = _load_frame(weekly_dir / "SPY.parquet")
    if spy_weekly is None:
        print(f"!! missing benchmark weekly cache: {weekly_dir / 'SPY.parquet'}")
        return 1

    if args.all_cached:
        tickers = sorted(p.stem.upper() for p in weekly_dir.glob("*.parquet") if p.stem.upper() not in SKIP_TICKERS)
    else:
        tickers = _parse_csv_list(args.tickers) or _read_ticker_file(args.ticker_file) or DEFAULT_TICKERS
    tickers = sorted(set(tickers))
    if args.sample and args.sample < len(tickers):
        rng = random.Random(args.seed)
        tickers = sorted(rng.sample(tickers, args.sample))

    forward_weeks = [int(x.strip()) for x in args.forward_weeks.replace(",", "\n").splitlines() if x.strip()]
    max_forward_weeks = max(forward_weeks, default=0)
    if args.cadence != "manual" or args.start or args.end:
        dates = _period_dates(spy_weekly.index, args.cadence if args.cadence != "manual" else "monthly", args.start, args.end, max_forward_weeks, args.max_dates)
    else:
        dates = [d.strip() for d in args.dates.replace(",", "\n").splitlines() if d.strip()]
    expectations = _parse_expectations(args.expect)
    rows: list[dict[str, Any]] = []
    failures: list[str] = []

    for ticker in tickers:
        weekly = _load_frame(weekly_dir / f"{ticker}.parquet")
        if weekly is None:
            rows.append({"ticker": ticker, "date": "", "status": "missing_weekly_cache"})
            continue
        for date_s in dates:
            date = _target_date(weekly.index, date_s)
            if date is None:
                rows.append({"ticker": ticker, "date": date_s, "status": "date_before_history"})
                continue
            row = _row(ticker, date, weekly, spy_weekly, settings.stage_analysis)
            if row.get("status") == "ok":
                spy_date = _target_date(spy_weekly.index, str(date.date()))
                for weeks in forward_weeks:
                    fwd = _forward_return(weekly, date, weeks)
                    spy_fwd = _forward_return(spy_weekly, spy_date or date, weeks)
                    row[f"fwd_{weeks}w"] = round(fwd * 100.0, 2) if fwd is not None else None
                    row[f"spy_fwd_{weeks}w"] = round(spy_fwd * 100.0, 2) if spy_fwd is not None else None
                    row[f"ex_spy_{weeks}w"] = round((fwd - spy_fwd) * 100.0, 2) if fwd is not None and spy_fwd is not None else None
                    row[f"short_{weeks}w"] = round(-fwd * 100.0, 2) if fwd is not None else None
                    row[f"inverse_spy_{weeks}w"] = round(-spy_fwd * 100.0, 2) if spy_fwd is not None else None
                    row[f"short_ex_inv_spy_{weeks}w"] = round((spy_fwd - fwd) * 100.0, 2) if fwd is not None and spy_fwd is not None else None
            expected = expectations.get((ticker, row["date"]))
            if expected is not None:
                row["expected_stage"] = expected
                row["expectation_ok"] = row.get("stage") == expected
                if not row["expectation_ok"]:
                    failures.append(f"{ticker} {row['date']} expected Stage {expected}, got {row.get('stage')}")
            rows.append(row)

    columns = [
        "ticker", "date", "status", "stage", "substage", "transition", "price", "sma_30w",
        "ext_pct", "ma_direction", "slope_pct", "range_pos", "range_52w_pos",
        "range_104w_pos", "range_156w_pos", "stage_range_state", "stage_trade_bias",
        "stage_quality_score", "stage_origin", "range_age_weeks", "range_depth_pct",
        "range_position", "support_touches", "resistance_touches", "support_zone_low",
        "support_zone_high", "resistance_zone_low", "resistance_zone_high",
        "ma_whipsaw_count", "mansfield_rs",
        "mansfield_rising", "weeks_since_breakout", "volume_ratio", "volume_confirms",
        "breakout_volume_ratio", "breakdown_volume_ratio", "short_quality_score",
        "broke_resistance", "confidence", "expected_stage", "expectation_ok",
    ]
    for weeks in forward_weeks:
        columns.extend([
            f"fwd_{weeks}w", f"spy_fwd_{weeks}w", f"ex_spy_{weeks}w",
            f"short_{weeks}w", f"inverse_spy_{weeks}w", f"short_ex_inv_spy_{weeks}w",
        ])
    print("ticker date       st substage                bias    range          qlt  shrt ma       ext%  rs     note")
    print("------ ---------- -- ----------------------- ------- -------------- ---- ---- -------- ----- ------ ----")
    for row in rows:
        if row.get("status") != "ok":
            print(f"{row.get('ticker',''):6s} {row.get('date',''):10s} -- {row.get('status')}")
            continue
        note = ""
        if "expectation_ok" in row:
            note = "OK" if row["expectation_ok"] else "FAIL"
        print(
            f"{row['ticker']:6s} {row['date']:10s} {row['stage']!s:2s} "
            f"{str(row.get('substage') or '')[:23]:23s} {str(row.get('stage_trade_bias') or '')[:7]:7s} "
            f"{str(row.get('stage_range_state') or '')[:14]:14s} {row.get('stage_quality_score')!s:4s} "
            f"{row.get('short_quality_score')!s:4s} {str(row.get('ma_direction') or ''):8s} "
            f"{row.get('ext_pct')!s:5s} {row.get('mansfield_rs')!s:6s} {note}"
        )

    if args.out:
        out = Path(args.out)
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = settings.project_root / "reports" / "calibration" / f"stage_audit_{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    csv_path = out.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nWrote {out}")
    print(f"Wrote {csv_path}")

    summary = _stage_summary(rows, forward_weeks)
    summary_path = out.with_name(f"{out.stem}_summary.json")
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    summary_md_path = out.with_name(f"{out.stem}_summary.md")
    _write_summary_markdown(summary_md_path, summary, forward_weeks)
    print(f"Wrote {summary_path}")
    print(f"Wrote {summary_md_path}")

    if failures:
        print("\nExpectation failures:")
        for failure in failures:
            print(f"- {failure}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
