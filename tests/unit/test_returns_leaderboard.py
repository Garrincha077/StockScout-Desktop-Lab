from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from stock_scout.reporting.returns_leaderboard import (
    WINDOW_ORDER,
    compute_returns_leaderboard,
)
from stock_scout.utils.dates import is_end_of_trading_month, is_end_of_trading_week


def _frame(prices: dict[date, float]) -> pd.DataFrame:
    idx = pd.DatetimeIndex(sorted(prices.keys()))
    closes = [prices[d.date()] for d in idx]
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1_000_000] * len(closes),
        },
        index=idx,
    )


class _FakeProvider:
    def __init__(self, frames: dict[str, pd.DataFrame]):
        self._frames = frames

    def get_bulk_daily_ohlcv(self, tickers, start, end):  # noqa: ANN001
        return {t: self._frames[t] for t in tickers if t in self._frames}


def _daily_series(as_of: date, days: int, start_price: float, end_price: float) -> dict[date, float]:
    """Linear ramp of `days` calendar days ending at `as_of`."""
    out: dict[date, float] = {}
    for i in range(days):
        d = as_of - timedelta(days=days - 1 - i)
        frac = i / (days - 1)
        out[d] = start_price + (end_price - start_price) * frac
    return out


def test_window_return_math_basic():
    as_of = date(2026, 5, 29)
    # 400-day ramp from 100 -> 200.
    series = _daily_series(as_of, 401, 100.0, 200.0)
    prov = _FakeProvider({"SPY": _frame(series)})
    # Patch MACRO_ASSETS to a single equity proxy for a deterministic check.
    from stock_scout.data import macro_universe as mu

    saved = mu.MACRO_ASSETS
    import stock_scout.reporting.returns_leaderboard as rl

    saved_rl = rl.MACRO_ASSETS
    try:
        only_spy = [mu.MacroAsset("US", "SPY", "Equities")]
        mu.MACRO_ASSETS = only_spy
        rl.MACRO_ASSETS = only_spy
        out = compute_returns_leaderboard(prov, as_of)
    finally:
        mu.MACRO_ASSETS = saved
        rl.MACRO_ASSETS = saved_rl

    assert out["as_of"] == "2026-05-29"
    assert set(out["windows"].keys()) == set(WINDOW_ORDER)
    spy_1y = out["windows"]["1Y"]
    assert len(spy_1y) == 1
    row = spy_1y[0]
    assert row["ticker"] == "SPY"
    assert row["asset_class"] == "Equities"
    # The 1Y-ago point sits ~36 days into the 401-day ramp (price ≈109), end
    # ≈200 → ~+84%. Just assert a strongly positive, sane window return.
    assert 70.0 < row["return_pct"] < 100.0
    assert row["price"] > 0


def test_invert_flips_sign():
    as_of = date(2026, 5, 29)
    series = _daily_series(as_of, 60, 100.0, 110.0)  # +10% over the period
    prov = _FakeProvider({"XXX": _frame(series)})
    from stock_scout.data import macro_universe as mu
    import stock_scout.reporting.returns_leaderboard as rl

    saved, saved_rl = mu.MACRO_ASSETS, rl.MACRO_ASSETS
    try:
        assets = [mu.MacroAsset("Inverted", "XXX", "FX", invert=True)]
        mu.MACRO_ASSETS = assets
        rl.MACRO_ASSETS = assets
        out = compute_returns_leaderboard(prov, as_of)
    finally:
        mu.MACRO_ASSETS, rl.MACRO_ASSETS = saved, saved_rl

    row = out["windows"]["1M"][0]
    assert row["return_pct"] < 0  # +10% inverted -> negative


def test_missing_data_is_skipped():
    as_of = date(2026, 5, 29)
    prov = _FakeProvider({})  # nothing returned
    from stock_scout.data import macro_universe as mu
    import stock_scout.reporting.returns_leaderboard as rl

    saved, saved_rl = mu.MACRO_ASSETS, rl.MACRO_ASSETS
    try:
        assets = [mu.MacroAsset("US", "SPY", "Equities")]
        mu.MACRO_ASSETS = assets
        rl.MACRO_ASSETS = assets
        out = compute_returns_leaderboard(prov, as_of)
    finally:
        mu.MACRO_ASSETS, rl.MACRO_ASSETS = saved, saved_rl

    for w in WINDOW_ORDER:
        assert out["windows"][w] == []


def test_rows_sorted_descending():
    as_of = date(2026, 5, 29)
    up = _daily_series(as_of, 60, 100.0, 120.0)    # +20%
    flat = _daily_series(as_of, 60, 100.0, 100.0)  # 0%
    down = _daily_series(as_of, 60, 100.0, 90.0)   # -10%
    prov = _FakeProvider({"UP": _frame(up), "FLAT": _frame(flat), "DOWN": _frame(down)})
    from stock_scout.data import macro_universe as mu
    import stock_scout.reporting.returns_leaderboard as rl

    saved, saved_rl = mu.MACRO_ASSETS, rl.MACRO_ASSETS
    try:
        assets = [
            mu.MacroAsset("Up", "UP", "Equities"),
            mu.MacroAsset("Flat", "FLAT", "Equities"),
            mu.MacroAsset("Down", "DOWN", "Equities"),
        ]
        mu.MACRO_ASSETS = assets
        rl.MACRO_ASSETS = assets
        out = compute_returns_leaderboard(prov, as_of)
    finally:
        mu.MACRO_ASSETS, rl.MACRO_ASSETS = saved, saved_rl

    rows = out["windows"]["1M"]
    pcts = [r["return_pct"] for r in rows]
    assert pcts == sorted(pcts, reverse=True)
    assert rows[0]["ticker"] == "UP"
    assert rows[-1]["ticker"] == "DOWN"


def test_is_end_of_trading_week():
    # 2026-05-29 is a Friday (NYSE trading day, last of its week).
    assert is_end_of_trading_week(date(2026, 5, 29)) is True
    # 2026-05-28 is a Thursday (not end of week).
    assert is_end_of_trading_week(date(2026, 5, 28)) is False
    # Saturday is not a trading day.
    assert is_end_of_trading_week(date(2026, 5, 30)) is False


def test_is_end_of_trading_month():
    # 2026-05-29 (Fri) is the last trading day of May 2026 (30/31 are weekend).
    assert is_end_of_trading_month(date(2026, 5, 29)) is True
    # 2026-05-28 is not month-end.
    assert is_end_of_trading_month(date(2026, 5, 28)) is False
