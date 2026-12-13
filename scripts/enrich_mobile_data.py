"""Optional metadata enrichment for the isolated lab after its stock scan closes.

ETF prices are refreshed independently, and classified against their own RS
population. Metadata freshness is measured from source timestamps, never file
copy times. This script neither ranks stocks nor runs notifications.
"""
from __future__ import annotations

import argparse
import json
import math
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.data.etf_classify import classify_etf_name
from stock_scout.data.factory import build_provider
from stock_scout.data.market_store import MarketDataStore, market_store_path
from stock_scout.pipeline.etf_cohort import compute_etf_cohort
from stock_scout.pipeline.market_stress import _error_code, _read_response
from stock_scout.utils.dates import history_start

_TREASURY_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
_TREASURY_SOURCE = "https://home.treasury.gov/treasury-daily-interest-rate-xml-feed"
_CURVE_TENORS = (
    ("1M", "BC_1MONTH"), ("2M", "BC_2MONTH"), ("3M", "BC_3MONTH"), ("6M", "BC_6MONTH"),
    ("1Y", "BC_1YEAR"), ("2Y", "BC_2YEAR"), ("3Y", "BC_3YEAR"), ("5Y", "BC_5YEAR"),
    ("7Y", "BC_7YEAR"), ("10Y", "BC_10YEAR"), ("20Y", "BC_20YEAR"), ("30Y", "BC_30YEAR"),
)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def _timestamp(raw) -> datetime | None:
    try:
        stamp = pd.Timestamp(raw)
        if pd.isna(stamp):
            return None
        return stamp.to_pydatetime().replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.to_pydatetime().astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def metadata_quality(project_root: Path, session: date, *, now: datetime | None = None) -> dict:
    """Describe source-backed cache age per ticker, without any API requests."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    sources: dict = {}
    per_ticker: dict = defaultdict(dict)
    configs = (
        ("earnings", "earnings_cache.parquet", "fetched_at", 24),
        ("fundamentals", "fundamentals_cache.parquet", "fetched_at", 24),
        ("sectors", "sector_cache.parquet", "evaluated_at", 24 * 14),
    )
    for name, filename, timestamp_column, ttl_hours in configs:
        path = project_root / "data" / filename
        rows = []
        read_error = None
        if path.exists():
            try:
                rows = pd.read_parquet(path).to_dict("records")
            except Exception:
                read_error = "cache_unreadable"
        counts: Counter = Counter()
        observations = []
        for row in rows:
            ticker = str(row.get("ticker") or "").strip().upper()
            if not ticker:
                continue
            observed = _timestamp(row.get(timestamp_column))
            age_hours = (now - observed).total_seconds() / 3600 if observed else None
            status = "unknown_date" if observed is None else "unknown_date" if age_hours < 0 else "stale" if age_hours > ttl_hours else "fresh"
            item = {"status": status, "observed_at": observed.isoformat() if observed else None,
                    "age_days": round(age_hours / 24, 2) if age_hours is not None and age_hours >= 0 else None}
            if observed is not None:
                observations.append(observed.isoformat())
            if name == "earnings":
                event = _timestamp(row.get("earnings_date"))
                item["event_date"] = event.date().isoformat() if event else None
                if event is None:
                    item["status"] = "unavailable"
                elif event.date() < session:
                    item["status"] = "expired_event"
            elif name == "sectors":
                sector = row.get("sector")
                if sector is None or pd.isna(sector) or not str(sector).strip():
                    item["status"] = "unavailable"
            else:
                values = [row.get(key) for key in ("float_shares", "short_pct_float", "insider_buying")]
                if all(value is None or pd.isna(value) for value in values):
                    item["status"] = "unavailable"
            counts[item["status"]] += 1
            per_ticker[ticker][name] = item
        sources[name] = {
            "status": "missing" if not path.exists() else "error" if read_error else "fresh" if counts and counts.get("fresh", 0) == sum(counts.values()) else "partial" if counts.get("fresh") else "stale" if counts.get("stale") or counts.get("expired_event") else "unavailable",
            "rows": sum(counts.values()), "status_counts": dict(counts),
            "oldest_observed_at": min(observations) if observations else None,
            "newest_observed_at": max(observations) if observations else None,
            "ttl_hours": ttl_hours, "error_code": read_error,
        }
    return {"schema_version": "stockscout-mobile-quality/v1", "session_date": session.isoformat(),
            "checked_at": now.isoformat(), "sources": sources, "per_ticker": dict(per_ticker)}


def _parse_treasury_xml(body: str, session: date) -> list[dict]:
    """Read official published tenors; missing values stay missing."""
    root = ET.fromstring(body)
    records = []
    for properties in root.findall(".//{*}properties"):
        row = {element.tag.rsplit("}", 1)[-1]: element.text for element in properties}
        try:
            observed = date.fromisoformat(str(row.get("NEW_DATE", ""))[:10])
        except ValueError:
            continue
        if observed > session:
            continue
        yields = {}
        for tenor, column in _CURVE_TENORS:
            try:
                value = float(row.get(column))
            except (ValueError, TypeError):
                continue
            if math.isfinite(value):
                yields[tenor] = value
        if yields:
            records.append({"date": observed.isoformat(), "yields": yields})
    return records


def _fetch_treasury_year(year: int, session: date) -> tuple[list[dict], str | None]:
    url = f"{_TREASURY_URL}?data=daily_treasury_yield_curve&field_tdr_date_value={year}"
    error_code = None
    for attempt in range(2):
        try:
            rows = _parse_treasury_xml(_read_response(url, 10.0), session)
            return rows, None if rows else "no_observations"
        except Exception as error:
            error_code = _error_code(error)
            if attempt == 0:
                time.sleep(0.5)
    return [], error_code


def refresh_yield_curve(project_root: Path, session: date, *, fetch: bool = True, years: int = 5) -> dict:
    """Public US Treasury par yields with five years of exact-date 2s10s.

    Persist historical years once; daily jobs request only the current year.
    Source observations are never extrapolated across tenors or dates.
    """
    cache_path = project_root / "data" / "cache" / "macro" / "treasury_yields.json"
    records = {}
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("schema_version") == "stockscout-treasury-cache/v1":
                for row in cached.get("records", []):
                    observed = date.fromisoformat(row["date"])
                    yields = {key: float(value) for key, value in row.get("yields", {}).items()
                              if key in dict(_CURVE_TENORS) and math.isfinite(float(value))}
                    if observed <= session and yields:
                        records[row["date"]] = {"date": row["date"], "yields": yields}
        except Exception:
            records = {}
    errors = {}
    fetched_years = []
    if fetch:
        existing_years = {date.fromisoformat(key).year for key in records}
        wanted_years = [year for year in range(session.year - max(0, min(years, 10)), session.year + 1)
                        if year not in existing_years or year == session.year]
        # Independent annual XML requests, bounded to two sockets.
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda year: _fetch_treasury_year(year, session), wanted_years))
        for year, (rows, error_code) in zip(wanted_years, results, strict=True):
            if error_code:
                errors[str(year)] = error_code
            if rows:
                fetched_years.append(year)
                for row in rows:
                    records[row["date"]] = row
        if fetched_years:
            _write_json(cache_path, {"schema_version": "stockscout-treasury-cache/v1",
                                    "source": "US Treasury", "records": [records[key] for key in sorted(records)]})
    ordered = [records[key] for key in sorted(records)]
    latest = ordered[-1] if ordered else None
    curve = []
    spread = []
    if latest:
        curve = [{"tenor": tenor, "symbol": f"UST:{tenor}", "yield_pct": latest["yields"][tenor], "as_of": latest["date"]}
                 for tenor, _ in _CURVE_TENORS if tenor in latest["yields"]]
        spread = [{"time": row["date"], "value": round(row["yields"]["10Y"] - row["yields"]["2Y"], 4)}
                  for row in ordered if "2Y" in row["yields"] and "10Y" in row["yields"]][-1260:]
    age_days = (session - date.fromisoformat(latest["date"])).days if latest else None
    status = "unavailable" if latest is None else "stale" if age_days > 7 else "partial" if len(curve) < len(_CURVE_TENORS) else "fresh"
    payload = {"curve": curve, "spread_2s10s": spread, "inverted": spread[-1]["value"] < 0 if spread else None,
               "as_of": latest["date"] if latest else None, "observed_at": latest["date"] if latest else None,
               "target_session": session.isoformat(), "status": status, "age_days": age_days,
               "source": "US Treasury", "source_url": _TREASURY_SOURCE, "unit": "percent",
               "spread_unit": "percentage_points", "tenor_count": len(curve), "total_tenors": len(_CURVE_TENORS),
               "cache_used": bool(records and not fetched_years), "fetch_errors": errors,
               "history_count": len(spread)}
    _write_json(project_root / "data" / "yield_curve.json", payload)
    return payload


def refresh_etfs(
    settings, session: date, *, refresh: bool = True, time_budget_seconds: float = 1200,
    batch_size: int = 50, limit: int = 0, batch_interval_seconds: float = 10,
    empty_cooldown_seconds: float = 60,
) -> dict:
    """Reuse seeded ETF history and refresh only missing daily deltas.

    Pace bulk requests and allow a cooldown after an empty provider response.
    Stop after three empty bulk batches or the time budget. A partial ETF
    refresh stays explicitly partial and never changes the stock release gate.
    """
    artifact_path = settings.project_root / "data" / "etf_stages.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8")) if artifact_path.exists() else {}
    rows = artifact.get("rows") or []
    # Only known, named ordinary funds belong in this cohort.
    registry = [row for row in rows if row.get("ticker") and classify_etf_name(row.get("name")) == "plain"
                and row.get("etf_kind", "plain") == "plain"]
    if not registry:
        return {"status": "unavailable", "reason": "no_etf_registry", "target_session": session.isoformat(), "count": 0}
    wanted = sorted({str(row["ticker"]).strip().upper() for row in registry})
    if limit > 0:
        wanted = wanted[:limit]
    started = time.monotonic()
    state = {"attempted": 0, "updated": 0, "failed": 0, "skipped_current": 0,
             "deferred": 0, "stop_reason": None, "duration_seconds": 0, "cooldowns": 0}
    store = MarketDataStore.from_settings(settings)
    try:
        # The bootstrap contains prices but no original DB registry. Add only
        # ETF records; preserve the independent stock universe and RS ranking.
        store.upsert_security_registry([
            {"ticker": row["ticker"], "name": row.get("name"), "etf": True,
             "is_common_stock": False, "include_in_scan": False,
             "exclude_reason": "etf_separate_cohort", "raw_source": "mobile_etf_bootstrap"}
            for row in registry
        ])
        store.write_etf_kinds({"ticker": row["ticker"], "kind": "plain"} for row in registry)
        latest = store.latest_bar_dates(wanted)
        pending: list[tuple[str, date]] = []
        for ticker in wanted:
            observed = latest.get(ticker)
            if observed is not None and observed >= session:
                state["skipped_current"] += 1
                continue
            start = max(history_start(5, session), observed - timedelta(days=5)) if observed else history_start(5, session)
            pending.append((ticker, start))
        # Fill each bulk request across source dates. Grouping exact dates
        # created tiny batches of delisted funds, whose failures could stop
        # the whole refresh before any active fund was requested.
        pending.sort(key=lambda item: (-item[1].toordinal(), item[0]))
        if refresh and pending:
            provider = build_provider("yfinance", settings)
            empty_batches = 0
            total = len(pending)
            next_fetch = time.monotonic()
            for offset in range(0, total, max(1, batch_size)):
                pause = max(0, next_fetch - time.monotonic())
                if pause:
                    remaining = time_budget_seconds - (time.monotonic() - started)
                    if time_budget_seconds > 0 and pause >= remaining:
                        state.update(stop_reason="time_budget_exhausted", deferred=total - state["attempted"])
                        break
                    time.sleep(pause)
                if time_budget_seconds > 0 and time.monotonic() - started >= time_budget_seconds:
                    state.update(stop_reason="time_budget_exhausted", deferred=total - state["attempted"])
                    break
                entries = pending[offset:offset + max(1, batch_size)]
                batch = [ticker for ticker, _ in entries]
                start = min(start for _, start in entries)
                state["attempted"] += len(batch)
                fetched_at = time.monotonic()
                try:
                    frames = provider.get_bulk_daily_ohlcv(batch, start, session, adjusted=False)
                except Exception:
                    frames = {}
                updated = 0
                for ticker in batch:
                    frame = frames.get(ticker)
                    if frame is None or frame.empty:
                        state["failed"] += 1
                        continue
                    # Providers occasionally return extra rows: enforce
                    # the completed session before any store writes.
                    frame = frame.loc[pd.to_datetime(frame.index).date <= session]
                    if frame.empty:
                        state["failed"] += 1
                        continue
                    store.upsert_ohlcv(ticker, frame, "yfinance", adjusted=False)
                    state["updated"] += 1
                    updated += 1
                empty_batches = empty_batches + 1 if updated == 0 else 0
                print(json.dumps({"event": "mobile_etf_batch", **state}), flush=True)
                if empty_batches >= 3:
                    state.update(stop_reason="empty_provider_batches", deferred=total - state["attempted"])
                    break
                next_fetch = fetched_at + max(0, batch_interval_seconds)
                if not updated and offset + max(1, batch_size) < total:
                    state["cooldowns"] += 1
                    next_fetch = max(next_fetch, time.monotonic() + max(0, empty_cooldown_seconds))
        elif not refresh:
            state.update(stop_reason="network_disabled", deferred=len(pending))
    finally:
        store.close()
    # Stage and RS formulas are unchanged, and remain ETF-only.
    cohort = compute_etf_cohort(settings, as_of=session, limit=limit)
    payload = cohort.to_dict()
    state["duration_seconds"] = round(time.monotonic() - started, 2)
    payload["refresh"] = state
    if limit:
        payload.update(data_status="verification", limited_verification=True)
    # A limited smoke check must never shrink tomorrow's full ETF registry.
    _write_json(artifact_path.with_name("etf_stages.verification.json") if limit else artifact_path, payload)
    return {key: value for key, value in payload.items() if key != "rows"}


def enrich_mobile_data(settings, session: date, report_dir: Path, *, refresh: bool = True,
                       etf_time_budget: float = 1200, etf_limit: int = 0) -> dict:
    quality = metadata_quality(settings.project_root, session)
    try:
        curve = refresh_yield_curve(settings.project_root, session, fetch=refresh)
        quality["sources"]["yield_curve"] = {key: value for key, value in curve.items()
                                             if key not in {"curve", "spread_2s10s", "inverted"}}
    except Exception as error:
        quality["sources"]["yield_curve"] = {"status": "error", "error_code": type(error).__name__,
                                                "target_session": session.isoformat()}
    try:
        quality["sources"]["etfs"] = refresh_etfs(settings, session, refresh=refresh,
                                                  time_budget_seconds=etf_time_budget, limit=etf_limit)
    except Exception as error:
        quality["sources"]["etfs"] = {"status": "error", "error_code": type(error).__name__,
                                          "target_session": session.isoformat()}
    _write_json(report_dir / "mobile_data_quality.json", quality)
    return quality


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--refresh-etfs", action="store_true")
    parser.add_argument("--etf-time-budget", type=float, default=1200)
    parser.add_argument("--etf-limit", type=int, default=0)
    args = parser.parse_args()
    settings = load_config(args.config)
    root = settings.project_root.resolve()
    marker = root / "AGENTS.md"
    if not marker.exists() or "StockScout Desktop Mobile Lab" not in marker.read_text(encoding="utf-8"):
        raise ValueError("requires_isolated_mobile_lab")
    if not market_store_path(settings).resolve().is_relative_to(root / "data"):
        raise ValueError("market_store_outside_isolated_data")
    report_dir = args.report_dir.resolve()
    if not report_dir.is_relative_to(root / settings.reports.output_dir):
        raise ValueError("report_outside_isolated_reports")
    quality = enrich_mobile_data(settings, args.session, report_dir, refresh=args.refresh_etfs,
                                 etf_time_budget=args.etf_time_budget, etf_limit=max(0, args.etf_limit))
    print(json.dumps({"session": quality["session_date"], "sources": quality["sources"]}), flush=True)


if __name__ == "__main__":
    main()
