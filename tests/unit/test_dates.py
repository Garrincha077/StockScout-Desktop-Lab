from __future__ import annotations

from datetime import date, datetime, timezone

from stock_scout.utils.dates import _completed_reference_date, last_trading_day


def test_completed_reference_date_uses_previous_day_before_market_close():
    now_utc = datetime(2026, 6, 1, 14, 0, tzinfo=timezone.utc)

    assert _completed_reference_date(now_utc) == date(2026, 5, 31)
    assert last_trading_day(_completed_reference_date(now_utc)) == date(2026, 5, 29)


def test_completed_reference_date_uses_today_after_market_close():
    now_utc = datetime(2026, 6, 1, 21, 0, tzinfo=timezone.utc)

    assert _completed_reference_date(now_utc) == date(2026, 6, 1)
