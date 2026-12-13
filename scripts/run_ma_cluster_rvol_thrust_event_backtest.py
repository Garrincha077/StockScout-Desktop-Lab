"""Event-day MA-cluster/RVOL retrospective with executable next-open outcomes.

This is a research harness.  It reads only an isolated DuckDB copy, never
notifies, never changes reports/, ranking, setup configuration, or trade stops.
The exact hypothesis and decision rules live in the required pre-registration.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import random
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.data.corporate_actions import detect_m_and_a_from_price
from stock_scout.data.market_store import market_store_path
from stock_scout.indicators.moving_averages import ema, sma
from stock_scout.setups.crash_base_stage1 import CrashBaseStage1Detector
from stock_scout.setups.long_base_launch import LongBaseLaunchDetector

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError):
        pass


DAILY_MAS = ("ema10", "ema20", "sma50", "sma150", "sma200")
WEEKLY_MAS = ("ema10", "ema20", "sma30", "sma40", "sma50")
TIERS = (
    (1, 6.0, 2.0, 4, 0.65),
    (2, 8.0, 1.5, 3, 0.55),
    (3, 10.0, 1.25, 3, 0.50),
)
ISSUER_ALIASES = {
    "GOOG": "ALPHABET",
    "GOOGL": "ALPHABET",
    "FOX": "FOX",
    "FOXA": "FOX",
    "NWS": "NEWS_CORP",
    "NWSA": "NEWS_CORP",
}
SKIP_TICKERS = {"SPY", "QQQ", "DIA", "IWM", "VIX", "^VIX", "^GSPC", "HYG"}
MAX_CONTROL_CANDIDATES = 40

_CONN: Any = None
_SPY_CLOSE: pd.Series | None = None
_SETTINGS: Any = None
_START: pd.Timestamp | None = None
_END: pd.Timestamp | None = None
_TARGET_DATES: tuple[pd.Timestamp, ...] = ()


def _issuer(ticker: str) -> str:
    return ISSUER_ALIASES.get(ticker.upper(), ticker.upper())


def _read_ticker_file(path: Path) -> set[str]:
    if not path.exists():
        raise FileNotFoundError(path)
    return {
        part.strip().upper()
        for line in path.read_text(encoding="utf-8").splitlines()
        for part in line.split(",")
        if part.strip() and not part.lstrip().startswith("#")
    }


def _load_spec(path: Path) -> dict[str, Any]:
    spec = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "experiment_id", "preregistration", "start", "train_end", "oos_start", "end",
        "pilot_ticker_file", "pilot_sample_size", "pilot_sample_seed",
        "issuer_cooldown_sessions", "horizons",
        "base_slippage_bps_per_side", "stress_slippage_bps_per_side",
        "min_risk_pct", "max_risk_pct", "trade_ready_max_risk_pct",
        "rs_match_tolerance", "bootstrap_reps", "bootstrap_seed", "acceptance",
    }
    if not isinstance(spec, dict) or set(spec) != required:
        raise ValueError("invalid event-study specification")
    prereg = Path(str(spec["preregistration"]))
    if not prereg.is_file():
        raise ValueError("pre-registration must exist before execution")
    if date.fromisoformat(spec["train_end"]) >= date.fromisoformat(spec["oos_start"]):
        raise ValueError("train_end must precede oos_start")
    if set(spec["horizons"]) != {"3m", "6m"}:
        raise ValueError("event study requires frozen 3m and 6m horizons")
    return spec


def _init_worker(
    db_path: str,
    spy_dates: list[str],
    spy_closes: list[float],
    config_path: str,
    start: str,
    end: str,
    target_dates: list[str] | None = None,
) -> None:
    global _CONN, _SPY_CLOSE, _SETTINGS, _START, _END, _TARGET_DATES
    _CONN = duckdb.connect(db_path, read_only=True)
    _SPY_CLOSE = pd.Series(
        spy_closes,
        index=pd.DatetimeIndex(pd.to_datetime(spy_dates)),
        dtype=float,
    ).sort_index()
    _SETTINGS = load_config(config_path)
    _START, _END = pd.Timestamp(start), pd.Timestamp(end)
    _TARGET_DATES = tuple(pd.Timestamp(value) for value in (target_dates or []))


def _load_daily(ticker: str) -> pd.DataFrame | None:
    if _CONN is None:
        raise RuntimeError("worker is not initialized")
    frame = _CONN.execute(
        """
        SELECT date, open, high, low, close, volume
        FROM ohlcv_daily
        WHERE ticker = ? AND date BETWEEN ? AND ?
        ORDER BY date
        """,
        # Signals stop at _END, but outcomes need another 126 trading sessions.
        [ticker, (_START - pd.Timedelta(days=2200)).date(), (_END + pd.Timedelta(days=220)).date()],
    ).fetchdf()
    if frame.empty:
        return None
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.set_index("date").sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    required = ["open", "high", "low", "close", "volume"]
    frame = frame.dropna(subset=required)
    return frame if len(frame) >= 253 else None


def _ma_frame(close: pd.Series, timeframe: str) -> tuple[pd.DataFrame, tuple[str, ...]]:
    if timeframe == "daily":
        return (
            pd.DataFrame(
                {
                    "ema10": ema(close, 10),
                    "ema20": ema(close, 20),
                    "sma50": sma(close, 50),
                    "sma150": sma(close, 150),
                    "sma200": sma(close, 200),
                },
                index=close.index,
            ),
            DAILY_MAS,
        )
    return (
        pd.DataFrame(
            {
                "ema10": ema(close, 10),
                "ema20": ema(close, 20),
                "sma30": sma(close, 30),
                "sma40": sma(close, 40),
                "sma50": sma(close, 50),
            },
            index=close.index,
        ),
        WEEKLY_MAS,
    )


def _daily_features(daily: pd.DataFrame) -> pd.DataFrame:
    close = daily["close"].astype(float)
    volume = daily["volume"].astype(float)
    ma, _ = _ma_frame(close, "daily")
    prior_avg_volume = volume.shift(1).rolling(50, min_periods=50).mean()
    prior_adv = (close * volume).shift(1).rolling(50, min_periods=50).mean()
    high_52w = daily["high"].astype(float).rolling(252, min_periods=252).max()
    spy = _SPY_CLOSE.reindex(close.index, method="ffill") if _SPY_CLOSE is not None else None
    stock_ret_6m = close / close.shift(126) - 1.0
    spy_ret_6m = spy / spy.shift(126) - 1.0 if spy is not None else pd.Series(index=close.index, dtype=float)
    rs_6m = (stock_ret_6m - spy_ret_6m) * 100.0
    eligible = (
        (pd.Series(range(1, len(daily) + 1), index=daily.index) >= 252)
        & (close >= 5.0)
        & (prior_avg_volume >= 300_000.0)
        & (prior_adv >= 5_000_000.0)
        & (close >= ma["sma50"])
        & (close >= ma["sma150"])
        & (close >= ma["sma200"])
        & (close >= high_52w * 0.70)
        & (rs_6m >= 0.0)
    )
    return pd.DataFrame(
        {
            "price": close,
            "avg_volume_50_prior": prior_avg_volume,
            "avg_dollar_volume_50_prior": prior_adv,
            "rs_6m": rs_6m,
            "eligible": eligible.fillna(False),
        },
        index=daily.index,
    )


def _weekly_frame(daily: pd.DataFrame) -> pd.DataFrame:
    work = daily.copy()
    work["actual_date"] = work.index
    weekly = work.resample("W-FRI").agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "actual_date": "max",
        }
    )
    return weekly.dropna(subset=["open", "high", "low", "close", "volume", "actual_date"])


def _thrust_rows(frame: pd.DataFrame, timeframe: str) -> list[dict[str, Any]]:
    """Vectorized frozen signal using the pre-thrust bundle."""
    if frame is None or frame.empty:
        return []
    close = frame["close"].astype(float)
    volume = frame["volume"].astype(float)
    ma, columns = _ma_frame(close, timeframe)
    prior_ma = ma.shift(1)
    prior_values = prior_ma[list(columns)]
    prior_top = prior_values.max(axis=1)
    prior_bottom = prior_values.min(axis=1)
    prior_mid = prior_values.mean(axis=1)
    width = (prior_top - prior_bottom) / prior_mid * 100.0
    prior_close = close.shift(1)
    crossed = sum(
        ((prior_close <= prior_ma[column]) & (close > prior_ma[column] * 1.0025)).astype(int)
        for column in columns
    )
    rvol_window = 20 if timeframe == "daily" else 10
    min_periods = 10
    avg_volume = volume.shift(1).rolling(rvol_window, min_periods=min_periods).mean()
    rvol = volume / avg_volume.mask(avg_volume <= 0)
    candle_span = frame["high"].astype(float) - frame["low"].astype(float)
    candle_span = candle_span.where(candle_span > 0)
    close_location = ((close - frame["low"].astype(float)) / candle_span).fillna(0.5).clip(0.0, 1.0)
    extension = (close - prior_top) / prior_top * 100.0
    above = close > prior_top * 1.0025
    available = prior_values.notna().all(axis=1) & rvol.notna()

    tiers = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    for tier, max_width, min_rvol, min_crossed, min_clv in TIERS:
        matches = (
            tiers.isna()
            & available
            & (width <= max_width)
            & (rvol >= min_rvol)
            & (crossed >= min_crossed)
            & (close_location >= min_clv)
            & above
            & (extension <= 7.0)
        )
        tiers.loc[matches] = tier

    out: list[dict[str, Any]] = []
    for idx in tiers.index[tiers.notna()]:
        actual = pd.Timestamp(frame.at[idx, "actual_date"]) if "actual_date" in frame else pd.Timestamp(idx)
        out.append(
            {
                "signal_date": actual.date().isoformat(),
                "timeframe": timeframe,
                "tier": int(tiers.at[idx]),
                "ma_width_pct": round(float(width.at[idx]), 4),
                "relative_volume": round(float(rvol.at[idx]), 4),
                "mas_crossed": int(crossed.at[idx]),
                "close_location": round(float(close_location.at[idx]), 4),
                "extension_pct": round(float(extension.at[idx]), 4),
                "bundle_top": round(float(prior_top.at[idx]), 6),
                "bundle_bottom": round(float(prior_bottom.at[idx]), 6),
                "research_stop": round(float(prior_bottom.at[idx]) * 0.99, 6),
                "signal_close": round(float(close.at[idx]), 6),
            }
        )
    return out


def _overhead_context(weekly_close: pd.Series, as_of: pd.Timestamp) -> dict[str, Any]:
    hist = weekly_close.loc[:as_of].dropna().iloc[-260:]
    if len(hist) < 12:
        return {"overhead_pct": None, "overhead_mass_pct": None, "clear_supply": None}
    price = float(hist.iloc[-1])
    values = hist.to_numpy()
    swing_highs: list[float] = []
    for pos in range(3, len(values) - 3):
        window = values[pos - 3 : pos + 4]
        if values[pos] == window.max() and values[pos] > price:
            swing_highs.append(float(values[pos]))
    nearest = min(swing_highs) if swing_highs else None
    overhead_pct = (nearest / price - 1.0) * 100.0 if nearest is not None and price > 0 else None
    mass = 100.0 * float((values > price).sum()) / len(values)
    clear = (overhead_pct is None or overhead_pct >= 20.0) and mass <= 10.0
    return {
        "overhead_pct": round(overhead_pct, 4) if overhead_pct is not None else None,
        "overhead_mass_pct": round(mass, 4),
        "clear_supply": bool(clear),
    }


def _event_context(ticker: str, daily: pd.DataFrame, event: dict[str, Any]) -> dict[str, Any]:
    as_of = pd.Timestamp(event["signal_date"])
    d_slice = daily.loc[:as_of]
    weekly = _weekly_frame(d_slice).drop(columns=["actual_date"])
    long_result = LongBaseLaunchDetector(_SETTINGS.setups.long_base_launch).detect(
        d_slice, weekly, {"ticker": ticker}
    )
    crash_result = CrashBaseStage1Detector(_SETTINGS.setups.crash_base_stage1).detect(
        d_slice, weekly, {"ticker": ticker}
    )
    long_raw = dict(long_result.raw_features or {})
    crash_raw = dict(crash_result.raw_features or {})
    weekly_len = int(long_raw.get("weekly_base_length_bars") or 0)
    monthly_len = int(long_raw.get("monthly_base_length_bars") or 0)
    drawdown = crash_raw.get("drawdown_5y_pct")
    base_age = crash_raw.get("base_age_weeks")
    overhead = _overhead_context(weekly["close"], as_of)
    m_and_a = detect_m_and_a_from_price(d_slice, ticker=ticker)
    return {
        "long_base": weekly_len >= 20 or monthly_len >= 12,
        "weekly_base_length_bars": weekly_len or None,
        "monthly_base_length_bars": monthly_len or None,
        "crash_base": bool(
            drawdown is not None and base_age is not None
            and float(drawdown) >= 60.0 and int(base_age) >= 52
        ),
        "drawdown_5y_pct": float(drawdown) if drawdown is not None else None,
        "base_age_weeks": int(base_age) if base_age is not None else None,
        "m_and_a_confidence": str(m_and_a.confidence),
        **overhead,
    }


def _next_open(daily: pd.DataFrame, as_of: str) -> tuple[pd.Timestamp, float] | None:
    pos = daily.index.searchsorted(pd.Timestamp(as_of), side="right")
    if pos >= len(daily):
        return None
    value = float(daily["open"].iloc[pos])
    if not math.isfinite(value) or value <= 0:
        return None
    return pd.Timestamp(daily.index[pos]), value


def _scan_ticker(ticker: str) -> dict[str, Any]:
    daily = _load_daily(ticker)
    if daily is None:
        return {"ticker": ticker, "events": [], "reason": "insufficient_history"}
    features = _daily_features(daily)
    weekly = _weekly_frame(daily)
    rows = _thrust_rows(daily, "daily") + _thrust_rows(weekly, "weekly")
    events: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    for row in sorted(rows, key=lambda item: (item["signal_date"], item["tier"], item["timeframe"] != "daily")):
        as_of = pd.Timestamp(row["signal_date"])
        if as_of < _START or as_of > _END or as_of not in features.index:
            continue
        if not bool(features.at[as_of, "eligible"]):
            continue
        # One ticker/date before cross-share-class issuer dedupe in the parent.
        if row["signal_date"] in seen_dates:
            continue
        next_bar = _next_open(daily, row["signal_date"])
        if next_bar is None:
            continue
        entry_date, entry_open = next_bar
        stop = float(row["research_stop"])
        if stop <= 0 or entry_open <= stop:
            continue
        risk_pct = (entry_open - stop) / entry_open * 100.0
        context = _event_context(ticker, daily, row)
        if context["m_and_a_confidence"] == "high":
            continue
        seen_dates.add(row["signal_date"])
        events.append(
            {
                **row,
                **context,
                "ticker": ticker,
                "issuer": _issuer(ticker),
                "entry_date": entry_date.date().isoformat(),
                "entry_open": round(entry_open, 6),
                "risk_pct": round(risk_pct, 6),
                "trade_ready_risk": risk_pct <= 10.0,
                "rs_6m": round(float(features.at[as_of, "rs_6m"]), 6),
                "avg_dollar_volume_50_prior": round(
                    float(features.at[as_of, "avg_dollar_volume_50_prior"]), 2
                ),
                "price": round(float(features.at[as_of, "price"]), 6),
            }
        )
    return {"ticker": ticker, "events": events, "reason": None}


def _all_signal_dates(daily: pd.DataFrame) -> set[str]:
    weekly = _weekly_frame(daily)
    return {
        row["signal_date"]
        for row in (_thrust_rows(daily, "daily") + _thrust_rows(weekly, "weekly"))
    }


def _control_snapshots(ticker: str) -> list[dict[str, Any]]:
    daily = _load_daily(ticker)
    if daily is None or not _TARGET_DATES:
        return []
    features = _daily_features(daily)
    signal_dates = _all_signal_dates(daily)
    out: list[dict[str, Any]] = []
    for as_of in _TARGET_DATES:
        key = as_of.date().isoformat()
        if key in signal_dates or as_of not in features.index:
            continue
        row = features.loc[as_of]
        if not bool(row["eligible"]):
            continue
        next_bar = _next_open(daily, key)
        if next_bar is None:
            continue
        entry_date, entry_open = next_bar
        out.append(
            {
                "ticker": ticker,
                "issuer": _issuer(ticker),
                "signal_date": key,
                "entry_date": entry_date.date().isoformat(),
                "entry_open": round(entry_open, 6),
                "rs_6m": round(float(row["rs_6m"]), 6),
                "avg_dollar_volume_50_prior": round(float(row["avg_dollar_volume_50_prior"]), 2),
                "price": round(float(row["price"]), 6),
            }
        )
    return out


def _dedupe_and_cooldown(
    events: list[dict[str, Any]],
    spy_index: pd.DatetimeIndex,
    cooldown_sessions: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        grouped[(event["issuer"], event["signal_date"])].append(event)
    deduped = [
        min(rows, key=lambda row: (row["tier"], row["timeframe"] != "daily", row["ticker"]))
        for rows in grouped.values()
    ]
    by_issuer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in deduped:
        by_issuer[event["issuer"]].append(event)
    kept: list[dict[str, Any]] = []
    suppressed = 0
    for _issuer_name, rows in by_issuer.items():
        last_pos: int | None = None
        for row in sorted(rows, key=lambda item: (item["signal_date"], item["tier"])):
            pos = int(spy_index.searchsorted(pd.Timestamp(row["signal_date"]), side="left"))
            if last_pos is not None and pos - last_pos < cooldown_sessions:
                suppressed += 1
                continue
            kept.append(row)
            last_pos = pos
    return sorted(kept, key=lambda row: (row["signal_date"], row["issuer"])), {
        "issuer_date_duplicates_removed": len(events) - len(deduped),
        "cooldown_events_suppressed": suppressed,
    }


def _split(event: Mapping[str, Any], spec: Mapping[str, Any]) -> str | None:
    current = date.fromisoformat(str(event["signal_date"]))
    if current >= date.fromisoformat(spec["oos_start"]):
        return "oos"
    if current <= date.fromisoformat(spec["train_end"]):
        return "is"
    return None


def _match_controls(
    events: list[dict[str, Any]],
    tickers: list[str],
    db_path: str,
    spy: pd.Series,
    config_path: str,
    spec: Mapping[str, Any],
    workers: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        by_date[event["signal_date"]].append(event)
    event_by_id: dict[str, dict[str, Any]] = {}
    heaps: dict[str, list[tuple[float, str, dict[str, Any]]]] = {}
    for serial, event in enumerate(events):
        event_id = f"{event['ticker']}|{event['signal_date']}|{event['timeframe']}|{serial}"
        event["event_id"] = event_id
        event_by_id[event_id] = event
        heaps[event_id] = []

    target_dates = sorted(by_date)
    initargs = (
        db_path,
        [value.date().isoformat() for value in spy.index],
        [float(value) for value in spy.values],
        config_path,
        spec["start"],
        spec["end"],
        target_dates,
    )
    scanned = 0
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=initargs) as pool:
        for snapshots in pool.map(_control_snapshots, tickers, chunksize=4):
            scanned += 1
            for candidate in snapshots:
                for event in by_date[candidate["signal_date"]]:
                    if candidate["issuer"] == event["issuer"]:
                        continue
                    rs_delta = abs(float(candidate["rs_6m"]) - float(event["rs_6m"]))
                    if rs_delta > float(spec["rs_match_tolerance"]):
                        continue
                    adv_delta = abs(
                        math.log(float(candidate["avg_dollar_volume_50_prior"]))
                        - math.log(float(event["avg_dollar_volume_50_prior"]))
                    )
                    price_delta = abs(math.log(float(candidate["price"])) - math.log(float(event["price"])))
                    distance = rs_delta + 0.35 * adv_delta + 0.15 * price_delta
                    heap = heaps[event["event_id"]]
                    item = (-distance, candidate["ticker"], {**candidate, "match_distance": distance})
                    if len(heap) < MAX_CONTROL_CANDIDATES:
                        heapq.heappush(heap, item)
                    elif distance < -heap[0][0]:
                        heapq.heapreplace(heap, item)
            if scanned % 500 == 0:
                print(f"   controls: {scanned}/{len(tickers)} tickers")

    pairs: list[dict[str, Any]] = []
    used: set[tuple[str, str]] = set()
    for event in sorted(events, key=lambda row: (row["signal_date"], row["tier"], row["ticker"])):
        candidates = sorted(
            (item[2] for item in heaps[event["event_id"]]),
            key=lambda row: (row["match_distance"], row["ticker"]),
        )
        control = next(
            (
                row for row in candidates
                if (row["ticker"], row["signal_date"]) not in used
            ),
            None,
        )
        if control is None:
            continue
        used.add((control["ticker"], control["signal_date"]))
        pairs.append(
            {
                "pair_id": f"pair:{len(pairs) + 1}",
                "block": event["block"],
                "event": event,
                "control": control,
            }
        )
    return pairs, {
        "events_requiring_control": len(events),
        "matched_pairs": len(pairs),
        "match_coverage": len(pairs) / len(events) if events else 0.0,
    }


def _simulate(
    daily: pd.DataFrame,
    signal_date: str,
    stop: float,
    horizons: Mapping[str, int],
    slippage_bps: float,
) -> dict[str, Any] | None:
    next_bar = _next_open(daily, signal_date)
    if next_bar is None:
        return None
    entry_date, raw_entry = next_bar
    entry_pos = int(daily.index.get_loc(entry_date))
    entry = raw_entry * (1.0 + slippage_bps / 10_000.0)
    if stop <= 0 or stop >= entry:
        return None
    risk_dollars = entry - stop
    risk_pct = risk_dollars / entry
    outcomes: dict[str, Any] = {}
    for label, bars in horizons.items():
        end_pos = entry_pos + int(bars) - 1
        if end_pos >= len(daily):
            outcomes[label] = None
            continue
        window = daily.iloc[entry_pos : end_pos + 1]
        exit_price: float | None = None
        exit_date: pd.Timestamp | None = None
        exit_reason = "horizon"
        for idx, row in window.iterrows():
            day_open, day_low = float(row["open"]), float(row["low"])
            if day_open <= stop:
                exit_price = day_open * (1.0 - slippage_bps / 10_000.0)
                exit_date = pd.Timestamp(idx)
                exit_reason = "gap_stop"
                break
            if day_low <= stop:
                exit_price = stop * (1.0 - slippage_bps / 10_000.0)
                exit_date = pd.Timestamp(idx)
                exit_reason = "intraday_stop"
                break
        if exit_price is None:
            exit_price = float(window["close"].iloc[-1]) * (1.0 - slippage_bps / 10_000.0)
            exit_date = pd.Timestamp(window.index[-1])
        active = daily.loc[entry_date:exit_date]
        pnl = exit_price - entry
        outcomes[label] = {
            "r": pnl / risk_dollars,
            "net_return": exit_price / entry - 1.0,
            "stopped": exit_reason != "horizon",
            "exit_reason": exit_reason,
            "exit_date": exit_date.date().isoformat(),
            "mae_r": (float(active["low"].min()) - entry) / risk_dollars,
            "mfe_r": (float(active["high"].max()) - entry) / risk_dollars,
        }
    return {
        "entry_date": entry_date.date().isoformat(),
        "raw_entry": raw_entry,
        "entry_fill": entry,
        "stop": stop,
        "risk_pct": risk_pct * 100.0,
        "horizons": outcomes,
    }


def _attach_outcomes(
    pairs: list[dict[str, Any]],
    db_path: str,
    spec: Mapping[str, Any],
) -> dict[str, int]:
    global _CONN, _START, _END
    _CONN = duckdb.connect(db_path, read_only=True)
    _START, _END = pd.Timestamp(spec["start"]), pd.Timestamp(spec["end"])
    cache: dict[str, pd.DataFrame | None] = {}

    def daily(ticker: str) -> pd.DataFrame | None:
        if ticker not in cache:
            cache[ticker] = _load_daily(ticker)
        return cache[ticker]

    for pair in pairs:
        event, control = pair["event"], pair["control"]
        pick_daily = daily(event["ticker"])
        control_daily = daily(control["ticker"])
        if pick_daily is None or control_daily is None:
            continue
        for name, bps in (
            ("base", float(spec["base_slippage_bps_per_side"])),
            ("stress", float(spec["stress_slippage_bps_per_side"])),
        ):
            pick = _simulate(
                pick_daily,
                event["signal_date"],
                float(event["research_stop"]),
                spec["horizons"],
                bps,
            )
            if pick is None:
                continue
            # Pair R on the pick's execution-specific denominator. Entry
            # slippage makes this slightly wider than raw next-open risk.
            risk_fraction = float(pick["risk_pct"]) / 100.0
            control_entry_fill = float(control["entry_open"]) * (1.0 + bps / 10_000.0)
            control_stop = control_entry_fill * (1.0 - risk_fraction)
            ctrl = _simulate(
                control_daily,
                control["signal_date"],
                control_stop,
                spec["horizons"],
                bps,
            )
            pair[name] = {"pick": pick, "control": ctrl}
    _CONN.close()
    _CONN = None
    return {"pairs": len(pairs), "tickers_loaded": len(cache)}


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return statistics.fmean(values) if values else None


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo)


def _cluster_ci(
    rows: list[dict[str, Any]],
    cluster_key: str,
    reps: int,
    seed: int,
) -> dict[str, float | None]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        grouped[str(row[cluster_key])].append(float(row["paired_excess_r"]))
    keys = sorted(grouped)
    if len(keys) < 2:
        return {"low": None, "high": None}
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(reps):
        sampled = [rng.choice(keys) for _ in keys]
        values = [value for key in sampled for value in grouped[key]]
        draws.append(statistics.fmean(values))
    return {"low": _quantile(draws, 0.025), "high": _quantile(draws, 0.975)}


def _moving_month_block_ci(
    rows: list[dict[str, Any]],
    reps: int,
    seed: int,
    block_months: int = 6,
) -> dict[str, float | None]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        grouped[str(row["month"])].append(float(row["paired_excess_r"]))
    if not grouped:
        return {"low": None, "high": None}
    months = pd.period_range(min(grouped), max(grouped), freq="M")
    if len(months) < block_months:
        return {"low": None, "high": None}
    blocks = [
        [
            value
            for month in months[start : start + block_months]
            for value in grouped.get(str(month), [])
        ]
        for start in range(len(months) - block_months + 1)
    ]
    blocks = [block for block in blocks if block]
    if len(blocks) < 2:
        return {"low": None, "high": None}
    rng = random.Random(seed)
    blocks_per_draw = math.ceil(len(months) / block_months)
    draws: list[float] = []
    for _ in range(reps):
        values = [
            value
            for _sample in range(blocks_per_draw)
            for value in rng.choice(blocks)
        ]
        if values:
            draws.append(statistics.fmean(values))
    return {"low": _quantile(draws, 0.025), "high": _quantile(draws, 0.975)}


def _metric_block(
    pairs: list[dict[str, Any]],
    horizon: str,
    execution: str,
    spec: Mapping[str, Any],
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for pair in pairs:
        execution_row = pair.get(execution)
        if not isinstance(execution_row, Mapping) or execution_row.get("control") is None:
            continue
        pick_h = execution_row["pick"]["horizons"].get(horizon)
        control_h = execution_row["control"]["horizons"].get(horizon)
        if pick_h is None or control_h is None:
            continue
        event = pair["event"]
        rows.append(
            {
                "pair_id": pair["pair_id"],
                "date": event["signal_date"],
                "month": event["signal_date"][:7],
                "issuer": event["issuer"],
                "ticker": event["ticker"],
                "control_ticker": pair["control"]["ticker"],
                "tier": event["tier"],
                "timeframe": event["timeframe"],
                "long_base": event["long_base"],
                "crash_base": event["crash_base"],
                "clear_supply": event["clear_supply"],
                "trade_ready_risk": event["trade_ready_risk"],
                "pick_r": float(pick_h["r"]),
                "control_r": float(control_h["r"]),
                "paired_excess_r": float(pick_h["r"] - control_h["r"]),
                "pick_net_return": float(pick_h["net_return"]),
                "control_net_return": float(control_h["net_return"]),
                "stopped": bool(pick_h["stopped"]),
                "mae_r": float(pick_h["mae_r"]),
                "mfe_r": float(pick_h["mfe_r"]),
            }
        )
    issuer_ci = _cluster_ci(rows, "issuer", int(spec["bootstrap_reps"]), int(spec["bootstrap_seed"]))
    month_ci = _moving_month_block_ci(
        rows,
        int(spec["bootstrap_reps"]),
        int(spec["bootstrap_seed"]) + 1,
    )
    lower_candidates = [
        value for value in (issuer_ci["low"], month_ci["low"])
        if value is not None
    ]
    return {
        "n": len(rows),
        "mean_pick_r": _mean(row["pick_r"] for row in rows),
        "median_pick_r": statistics.median(row["pick_r"] for row in rows) if rows else None,
        "mean_control_r": _mean(row["control_r"] for row in rows),
        "mean_paired_excess_r": _mean(row["paired_excess_r"] for row in rows),
        "mean_paired_excess_return": _mean(
            row["pick_net_return"] - row["control_net_return"] for row in rows
        ),
        "stopout_rate": _mean(float(row["stopped"]) for row in rows),
        "win_rate": _mean(float(row["pick_r"] > 0) for row in rows),
        "mean_mae_r": _mean(row["mae_r"] for row in rows),
        "mean_mfe_r": _mean(row["mfe_r"] for row in rows),
        "issuer_cluster_ci95": issuer_ci,
        "moving_6m_month_block_ci95": month_ci,
        "conservative_ci_low": min(lower_candidates) if lower_candidates else None,
        "rows": rows,
    }


def _descriptive_cells(
    pairs: list[dict[str, Any]],
    horizon: str,
    spec: Mapping[str, Any],
) -> dict[str, Any]:
    cells: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pair in pairs:
        event = pair["event"]
        cells[f"tier_{event['tier']}"] .append(pair)
        cells[f"timeframe_{event['timeframe']}"] .append(pair)
        for key in ("long_base", "crash_base", "clear_supply", "trade_ready_risk"):
            if event.get(key) is True:
                cells[key].append(pair)
        cells[f"year_{event['signal_date'][:4]}"] .append(pair)
    out: dict[str, Any] = {}
    for name, subset in sorted(cells.items()):
        block = _metric_block(subset, horizon, "base", {**spec, "bootstrap_reps": min(500, int(spec["bootstrap_reps"]))})
        block.pop("rows", None)
        out[name] = block
    return out


def _decision(
    oos_pairs: list[dict[str, Any]],
    metrics: Mapping[str, Any],
    match_coverage: float,
    oos_events: int,
    spec: Mapping[str, Any],
) -> dict[str, Any]:
    acceptance = spec["acceptance"]
    complete_rows = [metrics[h]["rows"] for h in spec["horizons"]]
    distinct_dates = min(
        (len({row["date"] for row in rows}) for rows in complete_rows),
        default=0,
    )
    distinct_issuers = min(
        (len({row["issuer"] for row in rows}) for rows in complete_rows),
        default=0,
    )

    def max_share(rows: list[dict[str, Any]], key: str) -> float:
        counts: dict[str, int] = defaultdict(int)
        for row in rows:
            counts[str(row[key])] += 1
        return max(counts.values(), default=0) / len(rows) if rows else 0.0

    max_date_share = max((max_share(rows, "date") for rows in complete_rows), default=0.0)
    max_issuer_share = max((max_share(rows, "issuer") for rows in complete_rows), default=0.0)
    min_pairs = min((metrics[h]["n"] for h in spec["horizons"]), default=0)
    paired_path_coverage = min_pairs / len(oos_pairs) if oos_pairs else 0.0
    checks = {
        "sample": min_pairs >= int(acceptance["min_complete_pairs_each_horizon"]),
        "dates": distinct_dates >= int(acceptance["min_distinct_dates"]),
        "issuers": distinct_issuers >= int(acceptance["min_distinct_issuers"]),
        "control_match_coverage": match_coverage >= float(acceptance["min_control_match_coverage"]),
        "paired_path_coverage": paired_path_coverage >= float(acceptance["min_paired_path_coverage"]),
        "date_concentration": max_date_share <= float(acceptance["max_single_date_share"]),
        "issuer_concentration": max_issuer_share <= float(acceptance["max_single_issuer_share"]),
        "positive_pick_ev": all(
            metrics[h]["mean_pick_r"] is not None and metrics[h]["mean_pick_r"] > 0
            for h in spec["horizons"]
        ),
        "positive_paired_excess": all(
            metrics[h]["mean_paired_excess_r"] is not None
            and metrics[h]["mean_paired_excess_r"] > 0
            for h in spec["horizons"]
        ),
        "positive_clustered_lower_bounds": all(
            metrics[h]["conservative_ci_low"] is not None
            and metrics[h]["conservative_ci_low"] > 0
            for h in spec["horizons"]
        ),
    }
    data_sufficient = all(
        checks[key]
        for key in (
            "sample", "dates", "issuers", "control_match_coverage",
            "paired_path_coverage", "date_concentration", "issuer_concentration",
        )
    )
    passed = data_sufficient and all(checks.values())
    return {
        "status": "pass" if passed else ("fail" if data_sufficient else "insufficient_evidence"),
        "checks": checks,
        "oos_events_before_matching": oos_events,
        "matched_oos_pairs": len(oos_pairs),
        "complete_pairs_each_horizon_min": min_pairs,
        "distinct_dates": distinct_dates,
        "distinct_issuers": distinct_issuers,
        "max_single_date_share": max_date_share,
        "max_single_issuer_share": max_issuer_share,
        "control_match_coverage": match_coverage,
        "paired_path_coverage": paired_path_coverage,
    }


def _round_tree(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _round_tree(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round_tree(item) for item in value]
    return value


def _markdown(report: Mapping[str, Any]) -> str:
    decision = report["decision"]
    lines = [
        f"# {report['experiment']['experiment_id']}",
        "",
        f"**Decision: `{decision['status']}`.** This is an expanded historical-universe retrospective, not an unconditional edge claim.",
        "",
        f"- Pre-registration: `{report['experiment']['preregistration']}`",
        f"- Universe: {report['input']['tickers_scanned']} tickers; {report['input']['pilot_tickers_excluded']} pilot tickers excluded.",
        f"- Events after issuer dedupe/cooldown/risk gate: {report['input']['events_eligible']}",
        f"- Matched pairs: {report['matching']['matched_pairs']} ({report['matching']['match_coverage']:.1%}).",
        "- Entry is next-session open; stop is the unchanged pre-thrust bundle stop; daily OHLC handles intraday and gap stops.",
        "",
        "## Primary results",
        "",
        "| block | horizon | pairs | mean pick R | paired excess R | conservative CI low | stopout |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for block in ("is", "oos"):
        for horizon in report["experiment"]["horizons"]:
            row = report["metrics"][block][horizon]
            lines.append(
                f"| {block.upper()} | {horizon} | {row['n']} | {row['mean_pick_r']} | "
                f"{row['mean_paired_excess_r']} | {row['conservative_ci_low']} | {row['stopout_rate']} |"
            )
    lines.extend(("", "## Acceptance checks", ""))
    for name, passed in decision["checks"].items():
        lines.append(f"- {'PASS' if passed else 'FAIL'} — {name}")
    lines.extend((
        "",
        "## Required caveat",
        "",
        "The copied store has no complete point-in-time security master or verified delisting returns. "
        "The run includes historical symbols missing from today's master and reports incomplete paths, "
        "but residual survivorship/attrition bias remains.",
        "",
        "## Named OOS traces",
        "",
    ))
    for row in report.get("oos_examples", []):
        lines.append(
            f"- {row['ticker']} vs {row['control_ticker']} on {row['date']}: "
            f"paired 3m excess {row['paired_excess_r']:.3f}R"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-tickers", type=int, default=0, help="smoke-test limit; 0 means full universe")
    parser.add_argument("--no-notify", action="store_true", required=True)
    args = parser.parse_args()
    if os.environ.get("STOCK_SCOUT_NO_NOTIFY") != "1":
        raise SystemExit("STOCK_SCOUT_NO_NOTIFY=1 is required")

    spec = _load_spec(args.spec)
    settings = load_config(str(args.config))
    db_path = market_store_path(settings)
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    pilot_file_tickers = _read_ticker_file(Path(spec["pilot_ticker_file"]))
    conn = duckdb.connect(str(db_path), read_only=True)
    quality_row = conn.execute(
        """
        SELECT count(*) AS rows,
               count(DISTINCT (ticker, date)) AS distinct_keys,
               min(date) AS min_date,
               max(date) AS max_date,
               count(DISTINCT ticker) AS tickers,
               count(*) FILTER (
                   WHERE open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL
                      OR open <= 0 OR high <= 0 OR low <= 0 OR close <= 0 OR volume < 0
                      OR high < greatest(open, close, low) OR low > least(open, close, high)
               ) AS invalid_core_rows
        FROM ohlcv_daily
        """
    ).fetchone()
    data_quality = {
        "ohlcv_rows": int(quality_row[0]),
        "distinct_ticker_date_keys": int(quality_row[1]),
        "duplicate_ticker_date_rows": int(quality_row[0] - quality_row[1]),
        "min_date": quality_row[2].isoformat(),
        "max_date": quality_row[3].isoformat(),
        "distinct_tickers": int(quality_row[4]),
        "invalid_or_null_core_rows": int(quality_row[5]),
        "security_master_limitation": "no complete point-in-time listing or delisting-return table",
    }
    spy_frame = conn.execute(
        "SELECT date, close FROM ohlcv_daily WHERE ticker='SPY' ORDER BY date"
    ).fetchdf()
    spy_frame["date"] = pd.to_datetime(spy_frame["date"])
    spy = spy_frame.set_index("date")["close"].astype(float).sort_index()
    outcome_tail_sessions = int((spy.index > pd.Timestamp(spec["end"])).sum())
    required_tail_sessions = max(int(value) for value in spec["horizons"].values())
    if outcome_tail_sessions < required_tail_sessions:
        raise ValueError(
            f"insufficient outcome tail: {outcome_tail_sessions} SPY sessions after "
            f"{spec['end']}, need {required_tail_sessions}"
        )
    data_quality["outcome_tail_sessions_after_signal_end"] = outcome_tail_sessions
    expanded_tickers = [
        str(row[0]).upper()
        for row in conn.execute(
            """
            SELECT DISTINCT o.ticker
            FROM ohlcv_daily o
            LEFT JOIN securities s USING (ticker)
            WHERE o.date BETWEEN ? AND ?
              AND (
                s.include_in_scan = TRUE
                OR s.ticker IS NULL
                OR (s.exclude_reason = 'exchange' AND COALESCE(s.etf, FALSE) = FALSE)
              )
            ORDER BY o.ticker
            """,
            [spec["start"], spec["end"]],
        ).fetchall()
        if str(row[0]).upper() not in SKIP_TICKERS
    ]
    current_scan_tickers = {
        str(row[0]).upper()
        for row in conn.execute(
            "SELECT ticker FROM securities WHERE include_in_scan = TRUE ORDER BY ticker"
        ).fetchall()
    }
    conn.close()
    pilot_pool = sorted(current_scan_tickers & pilot_file_tickers)
    sample_size = int(spec["pilot_sample_size"])
    if sample_size > len(pilot_pool):
        raise ValueError("pilot sample size exceeds its eligible ticker pool")
    pilot_tickers = set(
        random.Random(int(spec["pilot_sample_seed"])).sample(pilot_pool, sample_size)
    )
    tickers = [ticker for ticker in expanded_tickers if ticker not in pilot_tickers]
    if args.max_tickers:
        tickers = tickers[: args.max_tickers]
    print(f"== event-day universe: {len(tickers)} tickers; pilot exclusions={len(pilot_tickers)}")

    initargs = (
        str(db_path),
        [value.date().isoformat() for value in spy.index],
        [float(value) for value in spy.values],
        str(args.config),
        spec["start"],
        spec["end"],
        None,
    )
    events: list[dict[str, Any]] = []
    reasons: dict[str, int] = defaultdict(int)
    with ProcessPoolExecutor(max_workers=max(1, args.workers), initializer=_init_worker, initargs=initargs) as pool:
        for n, result in enumerate(pool.map(_scan_ticker, tickers, chunksize=2), start=1):
            events.extend(result["events"])
            if result["reason"]:
                reasons[result["reason"]] += 1
            if n % 250 == 0:
                print(f"   signals: {n}/{len(tickers)} tickers, {len(events)} raw events")

    events, dedupe = _dedupe_and_cooldown(
        events,
        spy.index,
        int(spec["issuer_cooldown_sessions"]),
    )
    eligible_events: list[dict[str, Any]] = []
    risk_rejected = 0
    purged = 0
    for event in events:
        block = _split(event, spec)
        if block is None:
            purged += 1
            continue
        if not (float(spec["min_risk_pct"]) <= float(event["risk_pct"]) <= float(spec["max_risk_pct"])):
            risk_rejected += 1
            continue
        event["block"] = block
        eligible_events.append(event)
    print(f"== retained: {len(eligible_events)} events; risk rejected={risk_rejected}; purged={purged}")

    pairs, matching = _match_controls(
        eligible_events,
        tickers,
        str(db_path),
        spy,
        str(args.config),
        spec,
        max(1, args.workers),
    )
    outcome_input = _attach_outcomes(pairs, str(db_path), spec)

    metrics: dict[str, Any] = {"is": {}, "oos": {}}
    stress: dict[str, Any] = {"is": {}, "oos": {}}
    descriptive: dict[str, Any] = {"is": {}, "oos": {}}
    for block in ("is", "oos"):
        subset = [pair for pair in pairs if pair["block"] == block]
        for horizon in spec["horizons"]:
            metrics[block][horizon] = _metric_block(subset, horizon, "base", spec)
            stress[block][horizon] = _metric_block(subset, horizon, "stress", spec)
            descriptive[block][horizon] = _descriptive_cells(subset, horizon, spec)

    oos_events = [event for event in eligible_events if event["block"] == "oos"]
    oos_pairs = [pair for pair in pairs if pair["block"] == "oos"]
    oos_match_coverage = len(oos_pairs) / len(oos_events) if oos_events else 0.0
    decision = _decision(oos_pairs, metrics["oos"], oos_match_coverage, len(oos_events), spec)
    example_rows = sorted(
        metrics["oos"]["3m"]["rows"],
        key=lambda row: abs(row["paired_excess_r"]),
        reverse=True,
    )[:10]
    for block in metrics.values():
        for row in block.values():
            row.pop("rows", None)
    for block in stress.values():
        for row in block.values():
            row.pop("rows", None)

    report = _round_tree(
        {
            "experiment": spec,
            "method": {
                "signal": "event-day, pre-thrust bundle",
                "entry": "next session open",
                "stop": "unchanged 1% below pre-thrust bundle bottom",
                "control": "paired same-date RS/ADV/price match; selected risk fraction",
                "universe": "expanded historical proxy; residual survivorship caveat",
                "join_key": "(ticker, signal_date)",
                "ranking_change": "none",
            },
            "input": {
                "database": str(db_path),
                "tickers_scanned": len(tickers),
                "pilot_tickers_excluded": len(pilot_tickers),
                "raw_events": len(events) + dedupe["issuer_date_duplicates_removed"] + dedupe["cooldown_events_suppressed"],
                "events_eligible": len(eligible_events),
                "risk_rejected": risk_rejected,
                "purged_events": purged,
                "ticker_failures": dict(reasons),
                **dedupe,
                **outcome_input,
            },
            "data_quality": data_quality,
            "matching": matching,
            "metrics": metrics,
            "stress_metrics": stress,
            "descriptive_cells": descriptive,
            "decision": decision,
            "oos_examples": example_rows,
            "pair_records": pairs,
        }
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path = args.out.with_suffix(".json"), args.out.with_suffix(".md")
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(_markdown(report), encoding="utf-8")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    print(f"decision={decision['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
