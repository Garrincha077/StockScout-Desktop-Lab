"""Independent end-of-day Swing research, without stock scoring or notifications.

The scanner's universe is captured before its negative cache. Extra refreshes
write only to the Swing store; the normal market store is a read-only source.
All numeric rules have exact NYSE-session windows and missing values stay null.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import multiprocessing
import os
import pickle
import re
import tempfile
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd
import pandas_market_calendars as mcal

from stock_scout.data.factory import build_provider
from stock_scout.data.market_store import MarketDataStore, market_store_path
from stock_scout.data.universe import NASDAQ_LISTED_URL, OTHER_LISTED_URL, _fetch_text

SCHEMA = "stockscout-swing/v1"
UNIVERSE_SCHEMA = "stockscout-swing-universe/v1"
FIELDS = ("close", "return1dPct", "gapPct", "rvol20", "avgVolume20",
          "avgDollarVolume20", "ytdReturnPct", "new52WeekHigh", "beta252SPY")
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,19}$")
_ADR = re.compile(r"\bADR\b|\bADS\b|AMERICAN DEPOSIT(?:A|O)RY", re.IGNORECASE)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def _bulk_worker(settings, names: list[str], beginning: date, session: date, output: str) -> None:
    """Network-only worker: never opens either price store or writes reports."""
    try:
        frames = build_provider("yfinance", settings).get_bulk_daily_ohlcv(names, beginning, session, adjusted=False)
        result = {"frames": frames, "error": None}
    except Exception as error:
        result = {"frames": {}, "error": type(error).__name__}
    with open(output, "wb") as handle:
        pickle.dump(result, handle, protocol=pickle.HIGHEST_PROTOCOL)


def _bounded_bulk_fetch(settings, names: list[str], beginning: date, session: date,
                        seconds: float, temporary_root: Path, *, worker=_bulk_worker) -> tuple[dict, str | None, bool]:
    """Bound all provider work, including its internal retries and pool pauses.

    A spawned network worker returns only frames through a private temporary
    file. Terminating it cannot leave a thread writing to DuckDB after timeout;
    the parent alone validates and persists bars and refresh progress.
    """
    if seconds <= 0:
        return {}, "TimeoutError", True
    descriptor, filename = tempfile.mkstemp(prefix=".swing-refresh-", suffix=".pickle", dir=temporary_root)
    os.close(descriptor)
    process = multiprocessing.get_context("spawn").Process(
        target=worker, args=(settings, names, beginning, session, filename), daemon=True)
    started = time.monotonic()
    try:
        process.start()
        process.join(max(0.0, seconds - (time.monotonic() - started)))
        if process.is_alive():
            process.terminate()
            process.join(2)
            if process.is_alive():
                process.kill()
                process.join(2)
            return {}, "TimeoutError", True
        if process.exitcode != 0:
            return {}, "ProviderWorkerError", False
        with open(filename, "rb") as handle:
            result = pickle.load(handle)
        return result["frames"], result["error"], False
    except Exception as error:
        return {}, type(error).__name__, False
    finally:
        if process.pid is not None and process.is_alive():
            process.kill()
            process.join(2)
        Path(filename).unlink(missing_ok=True)


def _metadata_text(value, *, preserve_symbol: bool = False) -> str | None:
    """DuckDB/pandas missing metadata must not become a name or invalid JSON."""
    if value is None or not isinstance(value, (str, int, float)):
        return None
    if not isinstance(value, str) and not math.isfinite(float(value)):
        return None
    text = str(value).strip()
    if not preserve_symbol and text.casefold() in {"nan", "<na>", "nat"}:
        return None
    return text or None


def _official_symbol_identities() -> tuple[list[dict], list[dict]]:
    """Read the original symbol tokens without pandas' default NA conversion.

    This is a Swing-only identity check. It cannot expand or change the ordered
    universe passed to the stock scanner. Names and exchanges are matched exactly
    before recovering a malformed token; uppercasing NAN would identify a
    different, real NYSE security.
    """
    identities, failures = [], []
    exchanges = {"A": "AMEX", "N": "NYSE", "P": "NYSEARCA", "Z": "BATS"}
    for source, symbol_column, nasdaq in (
        (NASDAQ_LISTED_URL, "Symbol", True), (OTHER_LISTED_URL, "ACT Symbol", False),
    ):
        try:
            text = _fetch_text(source)
            frame = pd.read_csv(io.StringIO(text), sep="|", dtype=str, keep_default_na=False)
            required = {symbol_column, "Security Name"} | (set() if nasdaq else {"Exchange"})
            if not required.issubset(frame.columns):
                raise ValueError("invalid_official_symbol_columns")
            source_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            verified_at = datetime.now(UTC).isoformat()
            for raw in frame.to_dict("records"):
                ticker = raw[symbol_column].strip()
                if not _TICKER.fullmatch(ticker):
                    continue  # Includes the provider's File Creation Time footer.
                code = raw.get("Exchange", "").strip()
                exchange = "NASDAQ" if nasdaq else exchanges.get(code, code or "OTHER")
                identities.append({"ticker": ticker, "name": _metadata_text(raw["Security Name"]),
                                   "exchange": exchange, "source": source,
                                   "sourceSha256": source_hash, "verifiedAt": verified_at})
        except Exception as error:
            failures.append({"source": source, "error": type(error).__name__})
    return identities, failures


def _verified_identity(original: dict, identities: list[dict]) -> dict | None:
    if _metadata_text(original.get("raw_source")) != "nasdaq_trader":
        return None
    name, exchange = _metadata_text(original.get("name")), _metadata_text(original.get("exchange"))
    if not name or not exchange:
        return None
    matches = [row for row in identities if row["name"] == name and row["exchange"] == exchange]
    return matches[0] if len(matches) == 1 else None


def capture_swing_universe(report_dir: Path, registry, session: date, *, prior_store: Path | None = None) -> dict:
    """Preserve scanner scope and independently verify malformed Swing identities."""
    scanner_tickers = list(registry.tickers)
    records: dict[str, list[dict]] = {}
    for original in registry.records:
        ticker = _metadata_text(original.get("ticker"), preserve_symbol=True)
        if ticker:
            records.setdefault(ticker, []).append(original)
    anomalous = any(not isinstance(ticker, str) or not _TICKER.fullmatch(ticker)
                    or len(records.get(ticker, [])) > 1 for ticker in scanner_tickers)
    identities, verification_failures = _official_symbol_identities() if anomalous else ([], [])
    valid_scanner_symbols = {ticker for ticker in scanner_tickers
                             if isinstance(ticker, str) and _TICKER.fullmatch(ticker)}
    symbol_corrections, invalid_symbols, tickers = [], [], []
    previous = {}
    if prior_store is not None and prior_store.is_file():
        cached_store = None
        try:
            cached_store = MarketDataStore(prior_store, read_only=True, lock_timeout_seconds=2)
            previous = {row["ticker"]: row for row in cached_store._conn.execute(
                "SELECT ticker,name,exchange FROM securities WHERE include_in_scan=true AND etf=false"
            ).fetchdf().to_dict("records")}
        except Exception:
            # Source outages can reduce identity coverage; never fabricate ADR labels.
            previous = {}
        finally:
            if cached_store is not None:
                cached_store.close()
    rows = []
    for scanner_index, scanner_ticker in enumerate(scanner_tickers):
        ticker = scanner_ticker
        candidates = records.get(ticker, []) if isinstance(ticker, str) else []
        identity_status = "source"
        if not isinstance(ticker, str) or not _TICKER.fullmatch(ticker):
            candidates = records.get(ticker.upper(), []) if isinstance(ticker, str) else []
            recovered = []
            for candidate in candidates:
                verified = _verified_identity(candidate, identities)
                if verified is not None and verified["ticker"] not in valid_scanner_symbols:
                    recovered.append((candidate, verified))
            if len(recovered) != 1 or recovered[0][1]["ticker"] in tickers:
                invalid_symbols.append({"scannerIndex": scanner_index, "scannerTicker": scanner_ticker,
                                        "reason": "official_identity_unavailable" if not identities else "official_identity_ambiguous"})
                continue
            original, verified = recovered[0]
            ticker = verified["ticker"]
            identity_status = "verified_symbol_correction"
            symbol_corrections.append({"scannerIndex": scanner_index, "scannerTicker": scanner_ticker,
                                       "ticker": ticker, "reason": "source_symbol_token_corrupted",
                                       **{key: verified[key] for key in ("name", "exchange", "source", "sourceSha256", "verifiedAt")},
                                       "verification": "unique_name_exchange_match"})
        elif len(candidates) > 1:
            matches = [(original, verified) for original in candidates
                       if (verified := _verified_identity(original, identities)) is not None and verified["ticker"] == ticker]
            if len(matches) == 1:
                original = matches[0][0]
                identity_status = "verified_source_identity"
            else:
                # Keep the valid symbol, but never attach a colliding company's identity.
                original = {}
                identity_status = "ambiguous_source_identity"
        else:
            original = candidates[0] if candidates else {}
        if ticker in tickers:
            invalid_symbols.append({"scannerIndex": scanner_index, "scannerTicker": scanner_ticker,
                                    "reason": "duplicate_swing_symbol"})
            continue
        tickers.append(ticker)
        name = _metadata_text(original.get("name"))
        older = previous.get(ticker, {}) if not name else {}
        # Cached metadata cannot disambiguate a source identity collision.
        if identity_status == "ambiguous_source_identity":
            older = {}
        name = name or _metadata_text(older.get("name"))
        exchange = _metadata_text(original.get("exchange"))
        if exchange in (None, "cached"):
            exchange = _metadata_text(older.get("exchange")) or exchange
        adr = bool(_ADR.search(str(name or "")))
        common = original.get("is_common_stock") is True
        rows.append({"ticker": ticker, "name": name, "exchange": exchange or None,
                     "securityType": "adr" if adr else "common" if common and name else "unknown",
                     "isCommonStock": common, "isADR": adr,
                     "rawSource": _metadata_text(original.get("raw_source")) or "unknown",
                     "metadataSource": "prior_swing_registry" if _metadata_text(older.get("name")) else _metadata_text(original.get("raw_source")) or "unknown",
                     "identityStatus": identity_status})
    sources = sorted({row["rawSource"] for row in rows})
    payload = {"schemaVersion": UNIVERSE_SCHEMA, "sessionDate": session.isoformat(),
               "generatedAt": datetime.now(UTC).isoformat(), "source": sources[0] if len(sources) == 1 else "mixed",
               "status": "cached" if "cached_latest" in sources else "fresh",
               "count": len(tickers), "tickers": tickers, "rows": rows,
               "scannerTickers": scanner_tickers, "sourceCount": len(scanner_tickers),
               "correctionCount": len(symbol_corrections), "invalidCount": len(invalid_symbols),
               "symbolCorrections": symbol_corrections, "invalidSymbols": invalid_symbols,
               "identityVerificationFailures": verification_failures}
    _write_json(report_dir / "swing-universe.json", payload)
    return payload


def nyse_sessions(session: date) -> pd.DatetimeIndex:
    schedule = mcal.get_calendar("NYSE").schedule(start_date=session - timedelta(days=450), end_date=session)
    index = pd.DatetimeIndex(schedule.index).tz_localize(None).normalize()
    if index.empty or index[-1].date() != session:
        raise ValueError("swing_session_must_be_nyse_session")
    return index


def clean_bars(frame: pd.DataFrame | None, sessions: pd.DatetimeIndex) -> pd.DataFrame:
    """Reject unusable price rows; preserve missing volume rather than invent it."""
    columns = ["open", "high", "low", "close", "volume"]
    if frame is None or frame.empty or not set(columns).issubset(frame.columns):
        return pd.DataFrame(columns=columns, index=pd.DatetimeIndex([]))
    work = frame[columns].copy()
    index = pd.to_datetime(work.index, errors="coerce")
    if index.tz is not None:
        index = index.tz_localize(None)
    work.index = index.normalize()
    work = work.loc[work.index.isin(sessions)].sort_index()
    work = work.loc[~work.index.duplicated(keep="last")]
    for column in columns:
        work[column] = pd.to_numeric(work[column], errors="coerce")
    prices = work[["open", "high", "low", "close"]]
    valid = prices.apply(lambda values: values.map(lambda value: pd.notna(value) and math.isfinite(float(value)) and value > 0)).all(axis=1)
    valid &= (work["high"] >= work[["open", "close"]].max(axis=1)) & (work["low"] <= work[["open", "close"]].min(axis=1))
    work = work.loc[valid]
    work["volume"] = work["volume"].where(work["volume"].map(lambda value: pd.notna(value) and math.isfinite(float(value)) and value >= 0))
    return work


def _number(value) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def swing_metrics(metadata: dict, frame: pd.DataFrame | None, benchmark: pd.DataFrame | None,
                  sessions: pd.DatetimeIndex) -> dict:
    frame = clean_bars(frame, sessions)
    benchmark = clean_bars(benchmark, sessions)
    session = sessions[-1]
    observed = frame.index[-1] if len(frame) else None
    status = "missing" if observed is None else "fresh" if observed == session else "stale"
    unavailable: dict[str, str] = {}
    row = {key: metadata.get(key) for key in ("ticker", "name", "exchange", "securityType")}
    row.update({key: None for key in FIELDS})
    row.update(asOf=observed.date().isoformat() if observed is not None else None,
               close=_number(frame["close"].iloc[-1]) if len(frame) else None)
    row["quality"] = {"status": status, "historyBars": len(frame), "priceBasis": "split_only",
                      "issues": [], "unavailableMetrics": unavailable}
    if status != "fresh":
        unavailable.update({key: "missing_session_bar" for key in FIELDS if key != "close"})
        return row

    prior = sessions[:-1]
    previous = prior[-1]
    if previous in frame.index:
        previous_close = float(frame.loc[previous, "close"])
        row["return1dPct"] = _number((float(frame.loc[session, "close"]) / previous_close - 1) * 100)
        row["gapPct"] = _number((float(frame.loc[session, "open"]) / previous_close - 1) * 100)
    else:
        unavailable.update(return1dPct="missing_previous_session", gapPct="missing_previous_session")

    previous20 = prior[-20:]
    volumes = frame.reindex(previous20)["volume"]
    if len(previous20) == 20 and volumes.notna().all():
        row["avgVolume20"] = _number(volumes.mean())
        row["avgDollarVolume20"] = _number((volumes * frame.reindex(previous20)["close"]).mean())
        current_volume = _number(frame.loc[session, "volume"])
        if row["avgVolume20"] is not None and row["avgVolume20"] > 0 and current_volume is not None:
            row["rvol20"] = _number(current_volume / row["avgVolume20"])
        else:
            unavailable["rvol20"] = "invalid_volume" if current_volume is None else "zero_average_volume"
    else:
        reason = "invalid_volume" if previous20.isin(frame.index).all() else "insufficient_20_session_history"
        unavailable.update({key: reason for key in ("avgVolume20", "avgDollarVolume20", "rvol20")})

    previous_year = prior[prior.year < session.year]
    year_close = previous_year[-1] if len(previous_year) else None
    if year_close is not None and year_close in frame.index:
        row["ytdReturnPct"] = _number((float(frame.loc[session, "close"]) / float(frame.loc[year_close, "close"]) - 1) * 100)
    else:
        unavailable["ytdReturnPct"] = "missing_previous_year_close"

    previous252 = prior[-252:]
    highs = frame.reindex(previous252)["high"]
    if len(previous252) == 252 and highs.notna().all():
        row["new52WeekHigh"] = bool(float(frame.loc[session, "high"]) > float(highs.max()))
    else:
        unavailable["new52WeekHigh"] = "insufficient_253_session_history"

    beta_dates = sessions[-253:]
    stock = frame.reindex(beta_dates)["close"]
    spy = benchmark.reindex(beta_dates)["close"]
    if len(beta_dates) == 253 and stock.notna().all() and spy.notna().all():
        stock_returns = stock.pct_change(fill_method=None).iloc[1:]
        spy_returns = spy.pct_change(fill_method=None).iloc[1:]
        variance = float(spy_returns.var(ddof=1))
        beta = float(stock_returns.cov(spy_returns)) / variance if variance > 0 else None
        row["beta252SPY"] = _number(beta)
        if row["beta252SPY"] is None:
            unavailable["beta252SPY"] = "zero_benchmark_variance"
    else:
        unavailable["beta252SPY"] = "insufficient_253_session_history" if stock.isna().any() else "benchmark_history_unavailable"
    row["quality"]["issues"] = sorted(set(unavailable.values()))
    return row


def _load_frames(store: MarketDataStore, tickers: list[str], session: date) -> tuple[dict[str, pd.DataFrame], set[str]]:
    """One bounded SELECT instead of a universe-sized series of full DB scans."""
    data = store._conn.execute(
        "SELECT ticker,date,open,high,low,close,volume,basis FROM ohlcv_daily "
        "WHERE ticker = ANY(?) AND date BETWEEN ? AND ? ORDER BY ticker,date",
        [tickers, session - timedelta(days=420), session],
    ).fetchdf()
    frames, conflicts = {}, set()
    for ticker, group in data.groupby("ticker", sort=False):
        if not group["basis"].eq("split_only").all():
            conflicts.add(str(ticker))
            continue
        frames[str(ticker)] = group.drop(columns=["ticker", "basis"]).set_index("date")
    return frames, conflicts


def _load_universe(report_dir: Path, session: date) -> dict:
    payload = json.loads((report_dir / "swing-universe.json").read_text(encoding="utf-8"))
    if payload.get("schemaVersion") != UNIVERSE_SCHEMA or payload.get("sessionDate") != session.isoformat():
        raise ValueError("invalid_swing_universe_contract")
    tickers, rows = payload.get("tickers"), payload.get("rows")
    if not isinstance(tickers, list) or not isinstance(rows, list) or len(tickers) != len(set(tickers)):
        raise ValueError("invalid_swing_universe_symbols")
    if any(not isinstance(ticker, str) or not _TICKER.fullmatch(ticker) for ticker in tickers):
        raise ValueError("invalid_swing_universe_symbols")
    if [row.get("ticker") for row in rows] != tickers or payload.get("count") != len(tickers):
        raise ValueError("invalid_swing_universe_rows")
    if "scannerTickers" in payload:
        original = payload["scannerTickers"]
        corrections, invalid = payload.get("symbolCorrections"), payload.get("invalidSymbols")
        if (not isinstance(original, list) or not original or not all(isinstance(ticker, str) for ticker in original)
                or payload.get("sourceCount") != len(original) or not isinstance(corrections, list)
                or not isinstance(invalid, list) or payload.get("correctionCount") != len(corrections)
                or payload.get("invalidCount") != len(invalid) or len(tickers) != len(original) - len(invalid)):
            raise ValueError("invalid_swing_universe_source_scope")
        transformations = {}
        for item in corrections + invalid:
            index = item.get("scannerIndex")
            if (not isinstance(index, int) or isinstance(index, bool) or index < 0 or index >= len(original)
                    or index in transformations or item.get("scannerTicker") != original[index]):
                raise ValueError("invalid_swing_universe_symbol_provenance")
            transformations[index] = item.get("ticker")
        restored = [transformations.get(index, ticker) for index, ticker in enumerate(original)
                    if index not in transformations or transformations[index] is not None]
        if restored != tickers:
            raise ValueError("invalid_swing_universe_source_order")
    elif not tickers:
        raise ValueError("invalid_swing_universe_symbols")
    return payload


def unavailable_swing(session: date, reason: str) -> dict:
    return {"schemaVersion": SCHEMA, "sessionDate": session.isoformat(), "generatedAt": datetime.now(UTC).isoformat(),
            "universe": {"source": "unavailable", "count": 0, "status": "unavailable", "reason": reason},
            "coverage": {"requested": 0, "fresh": 0, "stale": 0, "missing": 0,
                         "insufficientHistory": 0, "status": "unavailable"},
            "benchmarks": {ticker: {"asOf": None, "return1dPct": None} for ticker in ("SPY", "QQQ")}, "rows": []}


def _artifact(universe: dict, frames: dict[str, pd.DataFrame], sessions: pd.DatetimeIndex, refresh: dict,
              conflicts: set[str], cached_rows: dict[str, dict] | None = None) -> dict:
    spy = frames.get("SPY")
    cache = cached_rows if cached_rows is not None else {}
    rows = []
    for metadata in universe["rows"]:
        ticker = metadata["ticker"]
        if ticker not in cache:
            cache[ticker] = swing_metrics(metadata, frames.get(ticker), spy, sessions)
        rows.append(cache[ticker])
    for row in rows:
        if row["ticker"] in conflicts and "source_price_basis_conflict" not in row["quality"]["issues"]:
            row["quality"]["issues"].append("source_price_basis_conflict")
    counts = Counter(row["quality"]["status"] for row in rows)
    insufficient = sum(row["quality"]["status"] == "fresh" and any("history" in reason or reason == "missing_previous_year_close"
                       for reason in row["quality"]["unavailableMetrics"].values()) for row in rows)
    benchmarks = {}
    for ticker in ("SPY", "QQQ"):
        item = swing_metrics({"ticker": ticker}, frames.get(ticker), spy, sessions)
        benchmarks[ticker] = {"asOf": item["asOf"], "return1dPct": item["return1dPct"]}
    return {"schemaVersion": SCHEMA, "sessionDate": sessions[-1].date().isoformat(), "generatedAt": datetime.now(UTC).isoformat(),
            "universe": {key: universe.get(key) for key in ("source", "count", "status", "generatedAt", "sourceCount",
                                                           "correctionCount", "invalidCount", "symbolCorrections", "invalidSymbols",
                                                           "identityVerificationFailures")},
            "coverage": {"requested": len(rows), "fresh": counts["fresh"], "stale": counts["stale"], "missing": counts["missing"],
                         "insufficientHistory": insufficient, "status": "complete" if counts["fresh"] == len(rows) else "partial",
                         "metricCoverage": {key: sum(row[key] is not None for row in rows) for key in FIELDS}},
            "benchmarks": benchmarks, "rows": rows, "refresh": refresh,
            "defaultPersonalLiquidity": {"minPrice": 5, "minAvgDollarVolume20": 5_000_000},
            "ruleVersion": "stockscout-swing-rules/v1",
            "defaultPreset": "rvol2_up",
            "publishedKellLiquidity": {"priceGreaterThan": 20, "avgVolume20GreaterThan": 500_000},
            "presetDefinitions": [
                {"id": "bull_snorts", "name": "Bull Snorts — Strong Move", "source": "Deepvue", "securityScope": "common_adr",
                 "conditions": [{"field": "return1dPct", "op": ">", "value": 3}, {"field": "rvol20", "op": ">=", "value": 3}]},
                {"id": "rvol3_up", "name": "RVOL 3× — Up Day", "source": "Kell slides", "securityScope": "common_adr",
                 "conditions": [{"field": "return1dPct", "op": ">", "value": 0}, {"field": "rvol20", "op": ">=", "value": 3}]},
                {"id": "rvol2_up", "name": "RVOL 2× — Up Day", "source": "Kell slides", "securityScope": "common_adr",
                 "conditions": [{"field": "return1dPct", "op": ">", "value": 0}, {"field": "rvol20", "op": ">=", "value": 2}]},
                {"id": "doublers_ytd", "name": "Doublers — YTD", "source": "Kell slides", "securityScope": "common",
                 "conditions": [{"field": "ytdReturnPct", "op": ">", "value": 100}]},
                {"id": "highs52", "name": "52-week Highs", "source": "Kell slides", "securityScope": "common_adr",
                 "conditions": [{"field": "new52WeekHigh", "op": "=", "value": True}, {"field": "beta252SPY", "op": ">", "value": 1}]},
                {"id": "gappers", "name": "Gappers", "source": "Kell slides", "securityScope": "common_adr",
                 "conditions": [{"field": "gapPct", "op": ">", "value": 3}]},
                {"id": "strength_down", "name": "Strength on Down Day", "source": "Kell slides", "securityScope": "common_adr",
                 "conditions": [{"field": "return1dPct", "op": ">", "value": 0}, {"field": "beta252SPY", "op": ">", "value": 1},
                                {"field": "benchmarks.SPY.return1dPct", "op": "<=", "value": -1}]},
            ],
            "references": [
                {"name": "Oliver Kell: Stock Selection, April 2024", "url": "https://theswingreport.com/wp-content/uploads/2024/04/Stock-Selection-Webinar-April-2024.pdf"},
                {"name": "Deepvue: Oliver Kell Bull Snorts", "url": "https://deepvue.com/screener/stock-screener-by-trader/oliver-kell-bull-snorts-screener/"},
                {"name": "Schwab: Beta calculation", "url": "https://toslc.thinkorswim.com/center/reference/Tech-Indicators/studies-library/A-B/Beta"},
            ],
            "metricDefinitions": {"volumeWindow": "Previous 20 completed NYSE sessions, excludes current session",
                                  "return1dPct": "100 * (current close / immediate previous NYSE close - 1)",
                                  "gapPct": "100 * (current open / immediate previous NYSE close - 1)",
                                  "rvol20": "Current session volume / mean volume of previous 20 NYSE sessions",
                                  "avgVolume20": "Mean share volume of previous 20 NYSE sessions, excludes current session",
                                  "avgDollarVolume20": "Mean close * volume of previous 20 NYSE sessions, excludes current session",
                                  "priceBasis": "split_only", "ytdBaseline": "Last NYSE close of previous calendar year",
                                  "ytdReturnPct": "100 * (current close / last previous-calendar-year NYSE close - 1)",
                                  "new52WeekHigh": "Today's high strictly exceeds highs of previous 252 NYSE sessions",
                                  "beta252SPY": "252 aligned one-session simple returns versus SPY; 253 consecutive shared NYSE closes"}}


def enrich_mobile_swing(settings, session: date, report_dir: Path, *, refresh: bool = True,
                        time_budget_seconds: float = 1200, batch_size: int = 50,
                        batch_interval_seconds: float = 20, provider=None,
                        monotonic: Callable[[], float] = time.monotonic,
                        sleep: Callable[[float], None] = time.sleep) -> dict:
    if not math.isfinite(time_budget_seconds) or time_budget_seconds < 0:
        raise ValueError("invalid_swing_time_budget")
    output = report_dir / "swing.json"
    try:
        universe = _load_universe(report_dir, session)
    except (OSError, ValueError, TypeError, KeyError):
        payload = unavailable_swing(session, "run_universe_not_captured")
        _write_json(output, payload)
        return payload
    sessions = nyse_sessions(session)
    root = settings.project_root.resolve()
    main_path = market_store_path(settings).resolve()
    swing_path = root / "data" / "market" / "swing.duckdb"
    if not main_path.is_relative_to(root / "data") or main_path == swing_path.resolve():
        raise ValueError("swing_requires_separate_isolated_stores")
    wanted = list(dict.fromkeys([*universe["tickers"], "SPY", "QQQ"]))
    started = monotonic()
    state = {"enabled": refresh, "attempted": 0, "updated": 0, "failed": 0,
             "skippedCurrent": 0, "deferred": 0, "stopReason": None, "timeBudgetSeconds": time_budget_seconds,
             "durationSeconds": 0, "sourceError": None}
    conflicts: set[str] = set()
    store = MarketDataStore(swing_path)
    try:
        store.upsert_security_registry([{"ticker": row["ticker"], "name": row.get("name"),
            "exchange": row.get("exchange"), "etf": False, "is_common_stock": row.get("isCommonStock"),
            "include_in_scan": True, "raw_source": row.get("rawSource")} for row in universe["rows"]])
        store._conn.execute("CREATE TABLE IF NOT EXISTS mobile_swing_refresh (ticker TEXT PRIMARY KEY, attempted_at TEXT, history_probe DATE)")
        if main_path.exists():
            source = None
            try:
                source = MarketDataStore(main_path, read_only=True, lock_timeout_seconds=2)
                source_frames, conflicts = _load_frames(source, wanted, session)
                copied = []
                for ticker, frame in source_frames.items():
                    clean = clean_bars(frame, sessions)
                    if len(clean):
                        item = clean.reset_index().rename(columns={clean.index.name or "index": "date"})
                        item["ticker"] = ticker
                        copied.append(item)
                if copied:
                    store.upsert_ohlcv_many(pd.concat(copied, ignore_index=True), "scanner-read-only-copy", adjusted=False)
            except Exception as error:
                state["sourceError"] = type(error).__name__
            finally:
                if source is not None:
                    source.close()
        frames, own_conflicts = _load_frames(store, wanted, session)
        conflicts |= own_conflicts
        attempts = {row[0]: (row[1], row[2]) for row in store._conn.execute("SELECT ticker,attempted_at,history_probe FROM mobile_swing_refresh").fetchall()}
        ipo_dates = {}
        ipo_cache = root / "data" / "ipo_cache.parquet"
        if ipo_cache.exists():
            try:
                ipo_rows = pd.read_parquet(ipo_cache)
                if {"ticker", "ipo_date"}.issubset(ipo_rows.columns):
                    ipo_dates = {str(row["ticker"]).upper(): pd.Timestamp(row["ipo_date"]).date()
                                 for row in ipo_rows.to_dict("records") if pd.notna(row.get("ipo_date"))}
            except Exception:
                pass

        pending = []
        for ticker in wanted:
            frame = clean_bars(frames.get(ticker), sessions)
            frames[ticker] = frame
            observed = frame.index[-1].date() if len(frame) else None
            attempted_at, history_probe = attempts.get(ticker, ("", None))
            known_young = ipo_dates.get(ticker, date.min) > sessions[-253].date()
            history_window = sessions[sessions <= pd.Timestamp(observed)][-253:] if observed else sessions[:0]
            # A missing latest bar needs a small delta, not a full-year refetch.
            needs_history = not known_young and (len(history_window) < 253 or not history_window.isin(frame.index).all())
            probe_due = needs_history and (history_probe is None or (session - history_probe).days >= 30)
            if observed == session and not probe_due:
                state["skippedCurrent"] += 1
                continue
            cold = observed is None or probe_due
            beginning = session - timedelta(days=420) if cold else observed - timedelta(days=5)
            if ticker in ipo_dates:
                beginning = max(beginning, ipo_dates[ticker])
            pending.append((attempted_at or "", ticker, beginning, cold))
        pending.sort(key=lambda item: (item[0], item[1]))

        cached_rows: dict[str, dict] = {}

        def checkpoint() -> dict:
            state["durationSeconds"] = round(monotonic() - started, 2)
            payload = _artifact(universe, frames, sessions, state, conflicts, cached_rows)
            _write_json(output, payload)
            return payload

        state["deferred"] = len(pending)
        checkpoint()
        if not refresh:
            state["stopReason"] = "network_disabled"
        elif pending:
            if time_budget_seconds == 0:
                state["stopReason"] = "time_budget_exhausted"
                return checkpoint()
            empty_batches, next_fetch = 0, monotonic()
            batch_size = max(1, min(int(batch_size), 50))
            interval = max(20.0, float(batch_interval_seconds))
            for offset in range(0, len(pending), batch_size):
                delay = max(0.0, next_fetch - monotonic())
                if monotonic() - started + delay >= time_budget_seconds:
                    state["stopReason"] = "time_budget_exhausted"
                    break
                if delay:
                    sleep(delay)
                entries = pending[offset:offset + batch_size]
                names = [entry[1] for entry in entries]
                beginning = min(entry[2] for entry in entries)
                stamp = datetime.now(UTC).isoformat()
                state["attempted"] += len(names)
                state["deferred"] = len(pending) - state["attempted"]
                # Save attempted order before network access, including interrupted batches.
                for _, ticker, _, cold in entries:
                    old_probe = attempts.get(ticker, (None, None))[1]
                    store._conn.execute("INSERT OR REPLACE INTO mobile_swing_refresh VALUES (?,?,?)",
                                        [ticker, stamp, old_probe])
                checkpoint()
                timed_out = False
                try:
                    if provider is None:
                        fetched, fetch_error, timed_out = _bounded_bulk_fetch(
                            settings, names, beginning, session,
                            time_budget_seconds - (monotonic() - started), swing_path.parent)
                        if fetch_error:
                            state["sourceError"] = fetch_error
                    else:
                        # Explicit injected providers stay serial for deterministic
                        # tests; production always uses the bounded child above.
                        fetched = provider.get_bulk_daily_ohlcv(names, beginning, session, adjusted=False)
                except Exception as error:
                    fetched = {}
                    state["sourceError"] = type(error).__name__
                updated = 0
                for _, ticker, requested_start, cold in entries:
                    incoming = clean_bars(fetched.get(ticker), sessions)
                    incoming = incoming.loc[incoming.index.date >= requested_start]
                    if incoming.empty:
                        state["failed"] += 1
                        continue
                    store.upsert_ohlcv(ticker, incoming, "yfinance", adjusted=False)
                    if cold:
                        # An empty/failed probe must remain retryable. Only a
                        # usable response can establish the pre-IPO cooldown.
                        store._conn.execute("UPDATE mobile_swing_refresh SET history_probe=? WHERE ticker=?", [session, ticker])
                    combined = pd.concat([frames.get(ticker, incoming.iloc[:0]), incoming]).sort_index()
                    frames[ticker] = combined.loc[~combined.index.duplicated(keep="last")]
                    if ticker == "SPY":
                        cached_rows.clear()
                    else:
                        cached_rows.pop(ticker, None)
                    state["updated"] += 1
                    updated += 1
                empty_batches = empty_batches + 1 if updated == 0 else 0
                checkpoint()
                print(json.dumps({"event": "mobile_swing_batch", **state}), flush=True)
                if timed_out:
                    state["stopReason"] = "time_budget_exhausted"
                    break
                if empty_batches >= 3:
                    state["stopReason"] = "empty_provider_batches"
                    break
                next_fetch = monotonic() + interval
        return checkpoint()
    finally:
        store.close()
