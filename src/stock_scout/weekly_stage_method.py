"""Four headline stages estimated from Deepvue's published weekly chart examples."""
from __future__ import annotations

from datetime import date
from math import fsum, isfinite


REPLICA_VERSION = 2


def classify_weekly_10_40(bars: list[dict], session: str) -> dict | None:
    """Use the last available close per ISO week, including the current EOD."""
    if not bars or bars[-1]["time"] != session:
        return None
    weeks = {}
    for bar in bars:
        day, price = bar["time"], bar["close"]
        if day > session or not isinstance(price, (int, float)) or not isfinite(price) or price <= 0:
            return None
        weeks[date.fromisoformat(day).isocalendar()[:2]] = price
    closes = list(weeks.values())
    if len(closes) < 41:
        return None

    # Search backwards for the most recent directional phase. The sign of an
    # N-week SMA's one-week change equals the sign of close[t] - close[t-N].
    last = len(closes) - 1
    for i in range(last, 39, -1):
        price = closes[i]
        fast = fsum(closes[i-9:i+1]) / 10
        middle = fsum(closes[i-29:i+1]) / 30
        slow = fsum(closes[i-39:i+1]) / 40
        if i == last:
            current_fast, current_middle, current_slow = fast, middle, slow
        # An early advance can reclaim the averages before the slow one turns.
        if price > max(fast, middle, slow) and price > min(closes[i-10], closes[i-40]):
            stage = 2 if i == last else 3
            reason = "advance" if i == last else "after_advance"
            break
        # A rally above the fast line can still be part of a longer decline.
        if price < min(middle, slow) and (price < fast or price < closes[i-40]):
            stage = 4 if i == last else 1
            reason = ("below_fast" if price < fast else "failed_rally") if i == last else "after_decline"
            break
    else:
        # Without a confirmed trend, use the current ordering to seed the range.
        stage = 3 if current_fast > current_slow else 1
        reason = "initial_range"
    return {"stage": stage, "reason": reason, "price": closes[-1], "sma10": round(current_fast, 4),
            "sma30": round(current_middle, 4), "sma40": round(current_slow, 4)}
