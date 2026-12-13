"""Optional private FMP reference data, isolated from scoring and public exports.

The Basic subscription is an individual-use subscription. This module never
adds FMP values to a public report. Its private import file can be opened by the
owner in their own browser. The credential is sent in a request header and is
never persisted; only explicitly selected response fields enter the cache.
"""
from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Callable

SCHEMA = "stockscout-fmp-private/v1"
STATUS_SCHEMA = "stockscout-fmp-status/v1"
CACHE_SCHEMA = "stockscout-fmp-cache/v1"
_BASE = "https://financialmodelingprep.com/stable/"
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,19}$")
_MAX_RESPONSE_BYTES = 512 * 1024
_DAILY_BYTES = 10 * 1024 * 1024
_ROLLING_BYTES = 200 * 1024 * 1024
_MAX_CALLS = 100  # Leaves headroom within the Basic account's 250 calls/day.
SOURCES = {
    "provider": "Financial Modeling Prep",
    "profile": "https://site.financialmodelingprep.com/developer/docs/stable/profile-symbol",
    "income": "https://site.financialmodelingprep.com/developer/docs/stable/income-statement",
    "pricing": "https://site.financialmodelingprep.com/pricing-plans",
    "terms": "https://site.financialmodelingprep.com/terms-of-service",
}


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def _iso_date(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _number(value, *, nonnegative: bool = False) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) and (not nonnegative or result >= 0) else None


def _text(value, length: int = 160) -> str | None:
    return value.strip()[:length] if isinstance(value, str) and value.strip() else None


def _stamp(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)
    except ValueError:
        return None


def normalise_profile(payload: list, ticker: str, session: date) -> dict | None:
    """Current company reference, without pretending it was an EOD observation."""
    raw = next((row for row in payload if isinstance(row, dict) and row.get("symbol") == ticker), None)
    if raw is None:
        return None
    ipo = _iso_date(raw.get("ipoDate"))
    return {
        "ticker": ticker, "name": _text(raw.get("companyName")),
        "sector": _text(raw.get("sector")), "industry": _text(raw.get("industry")),
        "country": _text(raw.get("country"), 40), "currency": _text(raw.get("currency"), 12),
        "exchange": _text(raw.get("exchange")) or _text(raw.get("exchangeShortName")),
        "marketCap": _number(raw.get("marketCap"), nonnegative=True),
        "ipoDate": ipo if ipo and date.fromisoformat(ipo) <= session else None,
        "ipoDateReason": "future_date" if ipo and date.fromisoformat(ipo) > session else "missing" if not ipo else None,
        "isADR": raw.get("isAdr") if isinstance(raw.get("isAdr"), bool) else None,
        "isETF": raw.get("isEtf") if isinstance(raw.get("isEtf"), bool) else None,
        "isFund": raw.get("isFund") if isinstance(raw.get("isFund"), bool) else None,
        "sourceAsOf": None, "dateQuality": "current_reference",
    }


def normalise_income(payload: list, ticker: str, session: date) -> list[dict]:
    """Retain dated annual statements. Filing dates guard against future knowledge.

    A fiscal period end alone does not prove when figures became public. Rows
    without a filing/acceptance date are explicitly marked unknown and excluded
    from a historical as-of claim. Revenue/EPS growth is not inferred from gaps.
    """
    rows = []
    for raw in payload:
        if not isinstance(raw, dict) or raw.get("symbol") != ticker or raw.get("period") not in ("FY", "annual"):
            continue
        period_end = _iso_date(raw.get("date"))
        filing = _iso_date(raw.get("filingDate")) or _iso_date(raw.get("fillingDate"))
        accepted = _iso_date(raw.get("acceptedDate"))
        public_date = max(filter(None, (filing, accepted)), default=None)
        if not period_end or date.fromisoformat(period_end) > session or (public_date and date.fromisoformat(public_date) > session):
            continue
        rows.append({
            "ticker": ticker, "periodEnd": period_end, "period": "FY",
            "fiscalYear": _text(str(raw.get("fiscalYear") or raw.get("calendarYear") or ""), 4),
            "filingDate": filing, "acceptedDate": accepted, "publicDate": public_date,
            "dateQuality": "filed" if public_date else "unknown_publication_date",
            "currency": _text(raw.get("reportedCurrency"), 12),
            "revenue": _number(raw.get("revenue"), nonnegative=True),
            "netIncome": _number(raw.get("netIncome")),
            "epsDiluted": _number(raw.get("epsDiluted") if "epsDiluted" in raw else raw.get("epsdiluted")),
            "grossProfit": _number(raw.get("grossProfit")),
            "operatingIncome": _number(raw.get("operatingIncome")),
        })
    # Deduplicate period/currency without manufacturing restatement precedence.
    ordered = sorted(rows, key=lambda row: (row["periodEnd"], row["publicDate"] or ""), reverse=True)
    unique = {}
    for row in ordered:
        unique.setdefault((row["periodEnd"], row["currency"]), row)
    return list(unique.values())[:5]


class FmpFailure(Exception):
    """Only safe machine-readable status reaches reports or logs."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def request_fmp(endpoint: str, params: dict, api_key: str) -> tuple[list, int]:
    if endpoint not in ("profile", "income-statement", "cash-flow-statement", "balance-sheet-statement", "ratios-ttm"):
        raise FmpFailure("endpoint_not_allowed")
    url = _BASE + endpoint + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"apikey": api_key, "User-Agent": "StockScout-Desktop-Mobile-Lab/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        code = {401: "authentication_failed", 402: "plan_unavailable", 403: "plan_unavailable", 429: "rate_limited"}.get(error.code, "provider_error")
        raise FmpFailure(code) from None
    except (TimeoutError, urllib.error.URLError, OSError):
        raise FmpFailure("network_error") from None
    if len(body) > _MAX_RESPONSE_BYTES:
        raise FmpFailure("response_too_large")
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError):
        raise FmpFailure("invalid_response") from None
    if isinstance(payload, dict):
        # Error bodies sometimes use HTTP 200. Inspect privately, never persist them.
        message = " ".join(str(value).lower() for value in payload.values())
        code = "plan_unavailable" if any(word in message for word in ("premium", "subscription", "not available under", "restricted")) else "rate_limited" if "limit" in message else "authentication_failed" if "apikey" in message or "api key" in message else "invalid_response"
        raise FmpFailure(code)
    if not isinstance(payload, list):
        raise FmpFailure("invalid_response")
    return payload, len(body)


def _cache(path: Path) -> dict:
    if not path.exists():
        return {"schemaVersion": CACHE_SCHEMA, "usage": [], "rows": {}, "progress": 0}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("schemaVersion") != CACHE_SCHEMA or not isinstance(value.get("rows"), dict) or not isinstance(value.get("usage"), list):
            raise ValueError("invalid")
        return value
    except (ValueError, OSError, AttributeError):
        # A broken ledger must not silently reset the daily quota.
        raise FmpFailure("cache_unreadable") from None


def _safe_tickers(tickers: list[str]) -> list[str]:
    return list(dict.fromkeys(value for raw in tickers if isinstance(raw, str) and _SYMBOL.fullmatch(value := raw.strip().upper())))


def _dataset_fresh(dataset: dict, now: datetime, ttl: int) -> bool:
    stamp = _stamp(dataset.get("fetchedAt"))
    # Temporary outages may be retried the next day; absence and plan restrictions
    # need a longer cooldown so an unsupported universe cannot consume the budget.
    if dataset.get("status") not in ("ready", "no_data", "plan_unavailable"):
        ttl = 1
    return bool(stamp and 0 <= (now - stamp).total_seconds() < ttl * 86400)


def private_import(cache: dict, tickers: list[str], session: date, now: datetime) -> dict:
    """Explicit private export; never consumed by the public snapshot exporter."""
    rows = []
    for ticker in _safe_tickers(tickers):
        entry = cache.get("rows", {}).get(ticker, {})
        datasets = {}
        for key, ttl in (("profile", 7), ("income", 14)):
            item = entry.get(key)
            if not isinstance(item, dict):
                datasets[key] = {"status": "missing", "fetchedAt": None, "value": None}
                continue
            datasets[key] = {"status": item.get("status", "missing") if _dataset_fresh(item, now, ttl) else "stale",
                             "fetchedAt": item.get("fetchedAt"), "value": item.get("value")}
        rows.append({"ticker": ticker, **datasets})
    return {"schemaVersion": SCHEMA, "sessionDate": session.isoformat(), "generatedAt": now.isoformat(),
            "publicationPolicy": "private_browser_only", "sources": SOURCES, "rows": rows}


def enrich_mobile_fmp(cache_path: Path, tickers: list[str], session: date, *, api_key: str = "",
                      refresh: bool = False, daily_calls: int = 100, include_income: bool = True,
                      now: datetime | None = None, transport: Callable = request_fmp,
                      sleep: Callable = time.sleep) -> tuple[dict, dict]:
    """Return safe status + private import. Resume without changing scanner state.

    Calls and maximum response bandwidth are reserved atomically before each
    attempt, including failed calls. No automatic retries or paid endpoints.
    Repeated 403s stop that dataset after three symbols instead of burning the
    account allowance. HTTP 401/429/network failure stop the run immediately.
    """
    now = (now or datetime.now(UTC)).astimezone(UTC)
    names = _safe_tickers(tickers)
    try:
        cache = _cache(cache_path)
    except FmpFailure as error:
        return {"schemaVersion": STATUS_SCHEMA, "sessionDate": session.isoformat(), "status": error.code,
                "publicationPolicy": "private_browser_only", "sources": SOURCES, "requestsThisRun": 0}, private_import({}, names, session, now)
    cutoff = (now.date() - timedelta(days=29)).isoformat()
    cache["usage"] = [entry for entry in cache["usage"] if isinstance(entry, dict) and cutoff <= str(entry.get("date", "")) <= now.date().isoformat()]
    today = next((entry for entry in cache["usage"] if entry.get("date") == now.date().isoformat()), None)
    if today is None:
        today = {"date": now.date().isoformat(), "calls": 0, "bytes": 0}
        cache["usage"].append(today)
    limit = min(_MAX_CALLS, max(0, daily_calls))
    attempts = 0
    stop = "cached" if not refresh else "missing_api_key" if not api_key else "complete"
    endpoints = (("profile", "profile", 7), ("income", "income-statement", 14)) if include_income else (("profile", "profile", 7),)
    denied: Counter = Counter()
    cursor = max(0, int(cache.get("progress", 0))) % len(names) if names else 0
    ordered = names[cursor:] + names[:cursor]
    blocked_today = cache.get("blockedDate") == now.date().isoformat()
    if blocked_today and refresh:
        stop = cache.get("blockedReason", "provider_error")
    if refresh and api_key and not blocked_today:
        for ticker in ordered:
            entry = cache["rows"].setdefault(ticker, {})
            for key, endpoint, ttl in endpoints:
                existing = entry.get(key, {})
                if _dataset_fresh(existing, now, ttl) or denied[key] >= 3:
                    continue
                rolling = sum(int(row.get("bytes", 0)) for row in cache["usage"])
                if int(today.get("calls", 0)) >= limit or today.get("bytes", 0) + _MAX_RESPONSE_BYTES > _DAILY_BYTES or rolling + _MAX_RESPONSE_BYTES > _ROLLING_BYTES:
                    stop = "local_budget_exhausted"
                    break
                today["calls"] = int(today.get("calls", 0)) + 1
                today["bytes"] = int(today.get("bytes", 0)) + _MAX_RESPONSE_BYTES
                cache["progress"] = names.index(ticker)
                write_json(cache_path, cache)
                attempts += 1
                params = {"symbol": ticker} if key == "profile" else {"symbol": ticker, "period": "annual", "limit": 5}
                try:
                    payload, received = transport(endpoint, params, api_key)
                    if not isinstance(payload, list) or not isinstance(received, int) or not 0 <= received <= _MAX_RESPONSE_BYTES:
                        raise FmpFailure("invalid_response")
                    value = normalise_profile(payload, ticker, session) if key == "profile" else normalise_income(payload, ticker, session)
                    entry[key] = {"status": "ready" if value else "no_data", "fetchedAt": now.isoformat(), "value": value or None}
                    today["bytes"] -= _MAX_RESPONSE_BYTES - received
                    denied[key] = 0
                except FmpFailure as error:
                    entry[key] = {"status": error.code, "fetchedAt": now.isoformat(), "value": existing.get("value")}
                    if error.code == "plan_unavailable":
                        denied[key] += 1
                    else:
                        stop = error.code
                        cache["blockedDate"] = now.date().isoformat()
                        cache["blockedReason"] = error.code
                except Exception:
                    # Neither injected transport exceptions nor provider details leak.
                    stop = "provider_error"
                    cache["blockedDate"] = now.date().isoformat()
                    cache["blockedReason"] = stop
                    entry[key] = {"status": stop, "fetchedAt": now.isoformat(), "value": existing.get("value")}
                write_json(cache_path, cache)
                if stop != "complete":
                    break
                sleep(1.0)
            if stop != "complete":
                break
            cache["progress"] = (names.index(ticker) + 1) % len(names)
        write_json(cache_path, cache)
    imported = private_import(cache, names, session, now)
    coverage = {key: dict(Counter(row[key]["status"] for row in imported["rows"])) for key, _, _ in endpoints}
    status = {"schemaVersion": STATUS_SCHEMA, "sessionDate": session.isoformat(), "checkedAt": now.isoformat(),
              "status": stop, "publicationPolicy": "private_browser_only", "sources": SOURCES,
              "requested": len(names), "coverage": coverage, "requestsThisRun": attempts,
              "usage": {"date": today["date"], "calls": today["calls"], "localDailyLimit": limit,
                        "bytes30d": sum(int(row.get("bytes", 0)) for row in cache["usage"])},
              "note": "FMP values remain in the private cache/import file; public snapshots receive status only."}
    return status, imported
