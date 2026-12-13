"""Compute a cross-asset Returns Leaderboard from proxy ETF/FX/crypto prices.

Used by the "Macro" tab and the weekly/monthly Telegram snapshot. Best-effort:
proxies that fail to fetch or lack enough history are silently skipped.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from stock_scout.data.macro_universe import MACRO_ASSETS, MacroAsset

# Lookback windows (label -> calendar-day offset). YTD handled specially.
_WINDOW_DAYS: dict[str, int] = {
    "1W": 7,
    "1M": 30,
    "3M": 91,
    "1Y": 365,
}
WINDOW_ORDER: list[str] = ["1W", "1M", "3M", "YTD", "1Y"]


def _close_on_or_before(frame: pd.DataFrame, target: date) -> float | None:
    """Last available close at or before `target` (None if none / NaN)."""
    if frame is None or frame.empty or "close" not in frame.columns:
        return None
    ts = pd.Timestamp(target)
    sub = frame.loc[frame.index <= ts]
    if sub.empty:
        return None
    val = sub["close"].iloc[-1]
    if pd.isna(val):
        return None
    return float(val)


def _close_at_or_after(frame: pd.DataFrame, target: date) -> float | None:
    """First available close at or after `target` (None if none / NaN)."""
    if frame is None or frame.empty or "close" not in frame.columns:
        return None
    ts = pd.Timestamp(target)
    sub = frame.loc[frame.index >= ts]
    if sub.empty:
        return None
    val = sub["close"].iloc[0]
    if pd.isna(val):
        return None
    return float(val)


def _window_start(window: str, as_of: date) -> date:
    if window == "YTD":
        # Baseline = last trading close of the previous year.
        return date(as_of.year, 1, 1)
    days = _WINDOW_DAYS[window]
    return as_of - timedelta(days=days)


def _return_pct(
    frame: pd.DataFrame, window: str, as_of: date, invert: bool
) -> tuple[float, float] | None:
    """Return (return_pct, latest_price) for a window, or None if insufficient data."""
    end_close = _close_on_or_before(frame, as_of)
    if end_close is None or end_close == 0:
        return None

    if window == "YTD":
        # Use last close of previous year (on/before Dec 31 of prior year).
        start_close = _close_on_or_before(frame, date(as_of.year - 1, 12, 31))
    else:
        # First close on/after the lookback start gives a clean window edge.
        start_close = _close_at_or_after(frame, _window_start(window, as_of))

    if start_close is None or start_close == 0:
        return None

    pct = (end_close / start_close - 1.0) * 100.0
    if invert:
        pct = -pct
    return round(pct, 2), round(end_close, 4)


def compute_returns_leaderboard(provider: Any, as_of: date) -> dict:
    """Build the leaderboard dict for all windows.

    Returns:
        {
          "as_of": "2026-05-29",
          "windows": {
            "1M": [ {label, ticker, asset_class, return_pct, price}, ... ],
            ...
          }
        }
    Rows within each window are sorted by return_pct descending.
    """
    tickers = [a.ticker for a in MACRO_ASSETS]
    # ~400 calendar days is enough for the 1Y window plus weekend/holiday slack.
    start = as_of - timedelta(days=400)
    try:
        bulk = provider.get_bulk_daily_ohlcv(tickers, start, as_of)
    except Exception:
        bulk = {}

    by_ticker: dict[str, MacroAsset] = {a.ticker: a for a in MACRO_ASSETS}
    windows: dict[str, list[dict]] = {w: [] for w in WINDOW_ORDER}

    for ticker, asset in by_ticker.items():
        frame = bulk.get(ticker)
        if frame is None:
            frame = bulk.get(ticker.upper())
        if frame is None or getattr(frame, "empty", True):
            continue
        for window in WINDOW_ORDER:
            res = _return_pct(frame, window, as_of, asset.invert)
            if res is None:
                continue
            pct, price = res
            windows[window].append(
                {
                    "label": asset.label,
                    "ticker": asset.ticker,
                    "asset_class": asset.asset_class,
                    "return_pct": pct,
                    "price": price,
                }
            )

    for window in windows:
        windows[window].sort(key=lambda r: r["return_pct"], reverse=True)

    return {"as_of": as_of.isoformat(), "windows": windows}
