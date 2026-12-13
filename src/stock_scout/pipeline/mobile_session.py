"""Bounded, resumable EOD preparation for the isolated mobile runner only."""
from __future__ import annotations

from datetime import date
import re
import time

from stock_scout.data.market_store import MarketDataStore
from stock_scout.data.marketdata import backfill_marketdata


def prepare_session_prices(settings, tickers: list[str], session: date, *, time_budget: float = 1200) -> dict:
    # Preserve the scanner list verbatim. The legacy invalid `nan` entry must
    # not be converted to the different, real security NAN during prefetch.
    valid = list(dict.fromkeys(t for t in [*tickers, "SPY", "QQQ"]
                               if re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", t)))
    started = time.monotonic()
    attempts = []
    remaining = valid
    for batch_size in (20, 10):
        budget = time_budget - (time.monotonic() - started)
        if budget <= 0:
            break
        result = backfill_marketdata(
            settings, years=settings.cache.daily_history_years, update_only=True,
            batch_size=batch_size, provider_names=["yfinance"], batch_delay_seconds=2,
            max_empty_batches=3, time_budget_seconds=budget, allow_partial=True,
            as_of=session, tickers_override=remaining,
        )
        attempts.append(result.to_dict())
        store = MarketDataStore.from_settings(settings, read_only=True)
        try:
            latest = store.latest_bar_dates(valid, as_of=session)
        finally:
            store.close()
        remaining = [t for t in valid if latest.get(t) != session]
        if not remaining or len(attempts) == 2:
            break
        # Yahoo can return an empty batch during throttling. Retry only the
        # missing tail, in smaller groups, without starting a new full scan.
        pause = min(20, max(0, time_budget - (time.monotonic() - started)))
        time.sleep(pause)
    return {"session": session.isoformat(), "universe": len(valid),
            "fresh": len(valid) - len(remaining), "remaining": len(remaining),
            "remainingSample": remaining[:20], "attempts": attempts,
            "durationSeconds": round(time.monotonic() - started, 2)}


def bound_cloud_fallbacks(runner) -> None:
    """Do not spend minutes repeating the same unreachable Stooq endpoint."""
    if runner.fallback is not None and runner.deep_history is not None:
        if runner.fallback.name == runner.deep_history.name:
            runner.deep_history = runner.fallback
    for provider in (runner.fallback, runner.deep_history, runner.tertiary):
        if provider is not None and provider.name == "stooq":
            provider.timeout_seconds = 8
            provider.retry_attempts = 1
            provider.retry_backoff_seconds = 0
