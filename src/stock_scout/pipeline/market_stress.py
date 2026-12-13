"""Weekly market-stress indicator (level 0-3).

Combines three weekly macro-fear gauges into a single hierarchical level:

  * RSI(14, weekly) of the market index — oversold confirmation
  * VIX — expected volatility / fear
  * High-Yield OAS spread — credit stress (risky corporate vs treasuries)

The level is the HIGHEST tier whose conditions are met (strict → mild):

  Level 3  Systemic panic     ALL of: RSI<=30, VIX>=40, HY>=8
  Level 2  Cyclical bear      >=2 of: RSI<=33, VIX>=30, HY>=6
  Level 1  Bull-market reset  >=2 of: RSI<=40, VIX>=25, HY>=4.5
  Level 0  Calm               none of the above

Missing inputs (VIX / HY unavailable) are treated as "condition not met" so the
gauge degrades gracefully to whatever data is present.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from stock_scout.indicators.momentum import rsi

LEVEL_LABELS = {
    0: "Calm",
    1: "Bull-market reset",
    2: "Cyclical bear",
    3: "Systemic panic",
}

# Per-level thresholds: (rsi_max, vix_min, hy_min, required_count).
# Level 3 requires ALL three (count == 3); 2 and 1 require any two.
_TIERS = [
    (3, 30.0, 40.0, 8.0, 3),
    (2, 33.0, 30.0, 6.0, 2),
    (1, 40.0, 25.0, 4.5, 2),
]


def weekly_rsi(weekly_close: pd.Series, window: int = 14) -> float | None:
    """Latest weekly RSI value, or None if insufficient history."""
    if weekly_close is None or len(weekly_close.dropna()) < window + 1:
        return None
    val = rsi(weekly_close.dropna(), window).iloc[-1]
    return None if pd.isna(val) else _finite(val)


def compute_market_stress(
    weekly_close: pd.Series | None,
    vix: float | None = None,
    hy_spread: float | None = None,
    rsi_window: int = 14,
) -> dict:
    """Return the market-stress snapshot dict.

    level ∈ {0,1,2,3}; label; the three component readings; and which
    conditions each tier counted as met.
    """
    rsi_val = weekly_rsi(weekly_close, rsi_window)
    # NaN/inf are missing observations, never a zero or a stress trigger.
    vix = _finite(vix)
    hy_spread = _finite(hy_spread)

    level = 0
    met_at_level: list[str] = []
    for lvl, rsi_max, vix_min, hy_min, required in _TIERS:
        conds = []
        if rsi_val is not None and rsi_val <= rsi_max:
            conds.append(f"rsi<={rsi_max:g}")
        if vix is not None and vix >= vix_min:
            conds.append(f"vix>={vix_min:g}")
        if hy_spread is not None and hy_spread >= hy_min:
            conds.append(f"hy>={hy_min:g}")
        if len(conds) >= required:
            level = lvl
            met_at_level = conds
            break  # tiers are ordered strictest-first → first match wins

    return {
        "level": level,
        "label": LEVEL_LABELS[level],
        "weekly_rsi": round(rsi_val, 1) if rsi_val is not None else None,
        "vix": round(vix, 1) if vix is not None else None,
        "hy_spread": round(hy_spread, 2) if hy_spread is not None else None,
        "conditions_met": met_at_level,
        "rule_tiers": [{"level": level, "rsi_max": rsi_max, "vix_min": vix_min,
                         "hy_min": hy_min, "required": required}
                        for level, rsi_max, vix_min, hy_min, required in _TIERS],
    }


# ---------------------------------------------------------------------------
# Best-effort external data fetchers (never fatal)
# ---------------------------------------------------------------------------


def realized_vol_proxy(settings, window: int = 21, *, as_of: date | None = None) -> float | None:
    """Annualized realized volatility of SPY, as a stand-in for the VIX.

    The Stooq archive carries no VIX series, and the leveraged VIX-futures ETFs
    that do exist are roll-decayed and not comparable to the 25/30/40 tiers
    above. Realized vol is a different quantity from implied vol — it typically
    runs below the VIX outside stress — but it moves with the same regime and
    keeps the stress read alive when the network call fails. Flagged in the
    output so it is never mistaken for the real thing.
    """
    try:
        from stock_scout.data.market_store import MarketDataStore

        store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
        try:
            df = store.read_ohlcv("SPY", end=as_of, limit=window + 5)
        finally:
            store.close()
        if df is None or len(df) < window + 1:
            return None
        returns = np.log(df["close"]).diff().dropna().tail(window)
        if len(returns) < window:
            return None
        return float(returns.std(ddof=1) * math.sqrt(252) * 100.0)
    except Exception:
        return None


def fetch_vix(settings, *, as_of: date | None = None) -> tuple[float | None, str]:
    """Latest VIX close via yfinance (^VIX), falling back to realized vol.

    Returns (value, source) where source is "vix", "realized_proxy", or "none".
    """
    reading = fetch_vix_observation(settings, as_of=as_of)
    return reading["value"], reading["source"]


def _finite(value) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (TypeError, ValueError):
        return None


def _error_code(error: Exception) -> str:
    """Never record request URLs: an API URL can contain a credential."""
    if isinstance(error, urllib.error.HTTPError):
        return f"http_{error.code}"
    if isinstance(error, (TimeoutError, ConnectionError)):
        return "timeout" if isinstance(error, TimeoutError) else "connection_error"
    if isinstance(error, urllib.error.URLError):
        return "timeout" if isinstance(error.reason, TimeoutError) else "network_error"
    return "invalid_response" if isinstance(error, (ValueError, KeyError, json.JSONDecodeError)) else "fetch_failed"


def observation(
    value: float | None, observed_at: str | None, source: str, as_of: date,
    *, cache_used: bool = False, error_code: str | None = None, max_age_days: int = 7,
) -> dict:
    value = _finite(value)
    try:
        observed = date.fromisoformat(observed_at) if observed_at else None
    except (TypeError, ValueError):
        observed = None
    # A value without provenance, or from a future session, cannot be trusted.
    if observed is None or observed > as_of:
        value, observed = None, None
    age = (as_of - observed).days if observed is not None else None
    status = "missing" if value is None else "stale" if age > max_age_days else "cached" if cache_used else "fresh"
    return {
        "value": value, "observed_at": observed.isoformat() if observed else None,
        "source": source, "status": status, "age_days": age,
        "cache_used": cache_used, "error_code": error_code,
    }


def fetch_vix_observation(settings, *, as_of: date | None = None) -> dict:
    """Capped VIX close, or a visibly distinct SPY realized-volatility proxy."""
    from stock_scout.utils.dates import history_start, last_trading_day

    end = as_of or last_trading_day()
    error_code = None
    try:
        from stock_scout.data.factory import build_provider

        prov = build_provider("yfinance", settings)
        start = history_start(1, end)
        # yfinance accepts the caret index symbol directly.
        df = prov.get_daily_ohlcv("^VIX", start, end)
        if df is not None and not df.empty:
            df = df.loc[pd.to_datetime(df.index).date <= end]
            valid = df["close"].apply(_finite).dropna()
            if not valid.empty:
                return observation(float(valid.iloc[-1]), pd.Timestamp(valid.index[-1]).date().isoformat(), "vix", end)
        error_code = "no_observation"
    except Exception as error:
        error_code = _error_code(error)
    proxy = realized_vol_proxy(settings, as_of=end)
    observed_at = None
    if proxy is not None:
        try:
            from stock_scout.data.market_store import MarketDataStore
            store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=10.0)
            try:
                bars = store.read_ohlcv("SPY", end=end, limit=1)
                observed_at = bars.index[-1].date().isoformat() if not bars.empty else None
            finally:
                store.close()
        except Exception:
            pass
    reading = observation(proxy, observed_at, "realized_proxy" if proxy is not None else "none", end, error_code=error_code)
    # Keep the legacy tuple wrapper useful for mocked/provider-free callers.
    if proxy is not None and observed_at is None:
        reading.update(value=proxy, status="unknown_date")
    return reading


_HY_SERIES = "BAMLH0A0HYM2"  # BofA US High Yield OAS (percent)


def fetch_hy_spread(api_key: str | None = None) -> float | None:
    """Latest BofA US High Yield OAS (FRED series BAMLH0A0HYM2), in percent.

    If `api_key` (FRED_API_KEY) is provided, uses the official FRED API JSON
    endpoint (most reliable). Otherwise falls back to FRED's public, keyless
    CSV endpoint. If `api_key` is None it is read from the environment
    (FRED_API_KEY). Returns None on any failure.
    """
    return fetch_hy_observation(api_key=api_key)["value"]


def _read_response(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "StockScout-Desktop-Lab/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read(5_000_001)
    if len(body) > 5_000_000:
        raise ValueError("response_too_large")
    return body.decode("utf-8-sig", errors="strict")


def _valid_observations(rows: list[dict], as_of: date) -> list[dict]:
    valid = []
    for row in rows:
        reading = observation(row.get("value"), row.get("date"), "fred", as_of)
        if reading["value"] is not None:
            valid.append({"date": reading["observed_at"], "value": reading["value"]})
    return sorted(valid, key=lambda item: item["date"])


def fetch_hy_observation(
    api_key: str | None = None, *, as_of: date | None = None,
    cache_path: Path | None = None, attempts: int = 2, timeout: float = 10.0,
) -> dict:
    """FRED OAS with bounded retries, observation dates and last valid cache.

    Cached numeric observations are internal-only. FRED's underlying ICE data
    requires separate permission for public redistribution; the caller must
    explicitly choose the export policy through public_market_stress().
    """
    from stock_scout.utils.dates import last_trading_day

    end = as_of or last_trading_day()
    api_key = (api_key if api_key is not None else os.environ.get("FRED_API_KEY", "")).strip()
    cached: list[dict] = []
    if cache_path is not None and cache_path.exists():
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            if payload.get("series") == _HY_SERIES:
                cached = _valid_observations(payload.get("observations", []), end)
        except Exception:
            pass
    start = end - timedelta(days=60)
    endpoints = []
    if api_key:
        params = {"series_id": _HY_SERIES, "api_key": api_key, "file_type": "json",
                  "sort_order": "desc", "limit": 60, "observation_start": start.isoformat(),
                  "observation_end": end.isoformat()}
        endpoints.append(("fred_api", "https://api.stlouisfed.org/fred/series/observations?" + urllib.parse.urlencode(params)))
    params = {"id": _HY_SERIES, "cosd": start.isoformat(), "coed": end.isoformat()}
    endpoints.append(("fred_csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?" + urllib.parse.urlencode(params)))
    failures: list[str] = []
    live: list[dict] = []
    source = "fred_cache"
    for endpoint, url in endpoints:
        for attempt in range(max(1, min(attempts, 3))):
            try:
                body = _read_response(url, timeout)
                if endpoint == "fred_api":
                    rows = json.loads(body).get("observations", [])
                else:
                    rows = [{"date": row.get("observation_date") or row.get("DATE"), "value": row.get(_HY_SERIES)}
                            for row in csv.DictReader(io.StringIO(body))]
                live = _valid_observations(rows, end)
                if not live:
                    raise ValueError("no_observation")
                source = endpoint
                break
            except Exception as error:
                failures.append(_error_code(error))
                if attempt + 1 < max(1, min(attempts, 3)):
                    time.sleep(min(2.0, 0.5 * (2 ** attempt)))
        if live:
            break
    merged = {row["date"]: row for row in [*cached, *live]}
    rows = sorted(merged.values(), key=lambda row: row["date"])[-120:]
    cache_write_error = None
    if live and cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            temp = cache_path.with_suffix(cache_path.suffix + ".tmp")
            temp.write_text(json.dumps({"series": _HY_SERIES, "fetched_at": datetime.now(UTC).isoformat(),
                                        "observations": rows}, allow_nan=False), encoding="utf-8")
            temp.replace(cache_path)
        except OSError:
            cache_write_error = "cache_write_failed"
    latest = rows[-1] if rows else {}
    used_cache = bool(latest and (not live or latest["date"] > live[-1]["date"]))
    reading = observation(latest.get("value"), latest.get("date"), "fred_cache" if used_cache else source,
                          end, cache_used=used_cache, error_code=failures[-1] if failures else None)
    reading.update(series=_HY_SERIES, unit="percent", redistribution="restricted", cache_error=cache_write_error)
    return reading


def add_stress_quality(stress: dict, *, as_of: date, rsi_date: str | None, vix: dict, hy: dict) -> dict:
    """Attach provenance without changing any tier threshold or ranking."""
    components = {
        "weekly_rsi": observation(stress.get("weekly_rsi"), rsi_date, "benchmark_weekly", as_of),
        "vix": vix,
        "hy_spread": hy,
    }
    available = sum(component.get("value") is not None for component in components.values())
    current = sum(component.get("status") in {"fresh", "cached"} for component in components.values())
    exact_vix = vix.get("source") == "vix"
    stress.update(as_of=as_of.isoformat(), vix_source=vix.get("source", "none"), components=components,
                  available_components=available, current_components=current, total_components=3,
                  data_status="complete" if current == 3 and exact_vix else "provisional" if available else "unavailable",
                  level_provisional=current != 3 or not exact_vix,
                  missing_components=[key for key, reading in components.items() if reading.get("value") is None],
                  stale_components=[key for key, reading in components.items() if reading.get("status") == "stale"])
    return stress


def public_market_stress(stress: dict, *, allow_hy_redistribution: bool = False) -> dict:
    """Default-deny raw restricted HY observations in a deployable snapshot."""
    result = json.loads(json.dumps(stress, allow_nan=False))
    # Legacy completed reports have scalar readings but no provenance objects.
    # Preserve the visible values with unknown dates, rather than inventing
    # freshness or calling a real stored observation missing.
    result.setdefault("components", {
        key: {"value": _finite(result.get(key)), "observed_at": None,
              "source": result.get("vix_source", "none") if key == "vix" else "benchmark_weekly" if key == "weekly_rsi" else "fred",
              "status": "unknown_date" if _finite(result.get(key)) is not None else "missing",
              "age_days": None, "cache_used": False, "error_code": None}
        for key in ("weekly_rsi", "vix", "hy_spread")
    })
    result.setdefault("total_components", 3)
    result.setdefault("rule_tiers", [{"level": level, "rsi_max": rsi_max, "vix_min": vix_min,
                                      "hy_min": hy_min, "required": required}
                                     for level, rsi_max, vix_min, hy_min, required in _TIERS])
    if not allow_hy_redistribution:
        result["hy_spread"] = None
        hy = result.get("components", {}).get("hy_spread")
        if isinstance(hy, dict):
            hy.update(value=None, source_status=hy.get("status"), status="restricted", display_status="source_link_only")
        result["hy_display_policy"] = "source_link_only"
        result["hy_source_url"] = "https://fred.stlouisfed.org/series/BAMLH0A0HYM2"
        result["display_available_components"] = sum(
            component.get("value") is not None for component in result.get("components", {}).values()
        )
        result["available_components"] = result["display_available_components"]
        result["current_components"] = sum(
            component.get("status") in {"fresh", "cached"} for component in result.get("components", {}).values()
        )
        result["data_status"] = "provisional" if result["available_components"] else "unavailable"
        result["level_provisional"] = True
        result["missing_components"] = [key for key, component in result.get("components", {}).items()
                                        if component.get("value") is None]
    else:
        result["hy_display_policy"] = "licensed_or_private"
    return result


stress_public_snapshot = public_market_stress
