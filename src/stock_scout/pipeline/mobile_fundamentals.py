"""Private post-ranking financial reference. Never opens or writes the scanner store."""
from __future__ import annotations

import json
import multiprocessing as mp
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .mobile_fmp import (FmpFailure, _cache, _number, _iso_date, _stamp, _safe_tickers,
                         _MAX_RESPONSE_BYTES, _DAILY_BYTES, _ROLLING_BYTES, request_fmp, write_json)

SCHEMA = "stockscout-fundamentals/v2"
TTLS = {"profile": 7, "valuation": 7, "income": 14, "cashflow": 14, "inventory": 14}
GROWTH_FIELDS = ("revenueYoY", "epsYoY", "revenueQoQ", "operatingMargin", "netMargin")


def fresh(dataset: dict | None, now: datetime, days: int) -> bool:
    stamp = _stamp((dataset or {}).get("observedAt"))
    return bool(stamp and 0 <= (now - stamp).total_seconds() < days * 86400)


def consecutive(rows: list[dict], count: int) -> bool:
    if len(rows) < count or not rows[0].get("currency"):
        return False
    selected = rows[:count]
    if any(not _iso_date(r.get("periodEnd")) for r in selected):
        return False
    return len({r["periodEnd"] for r in selected}) == count and all(
        r.get("currency") == selected[0]["currency"] for r in selected) and all(
        60 <= (date.fromisoformat(a["periodEnd"]) - date.fromisoformat(b["periodEnd"])).days <= 120
        for a, b in zip(selected, selected[1:]))


def pct(a, b):
    a, b = _number(a), _number(b)
    return (a / b - 1) * 100 if a is not None and b is not None and b > 0 else None


def financial_metrics(income: dict, cashflow: dict, inventory: dict, valuation: dict, session: date,
                      now: datetime | None = None) -> tuple[dict, dict | None, list[str]]:
    """Sources stay whole per statement; fiscal gaps, currencies and denominators are explicit."""
    observed = income.get("observedAt")
    now = now or _stamp(observed) or datetime.combine(session, datetime.min.time(), UTC)
    rows = _statement_rows(income, session, now)
    g = dict.fromkeys(("revenueYoY", "epsYoY", "revenueQoQ", "operatingMargin", "netMargin", "periodEnd", "publicDate", "epsChange", "inventoryQoQ"))
    g.update(observedAt=observed, epsTurnaround=False, source=income.get("source"), dateQuality="current_reference",
             inventoryPeriodEnd=None, inventoryObservedAt=inventory.get("observedAt"))
    reasons = []
    if rows:
        g.update(periodEnd=rows[0]["periodEnd"], publicDate=rows[0].get("publicDate"))
        # An older quarter can have a later restatement than the latest-quarter filing.
        g["publicDate"] = max(r["publicDate"] for r in rows[:5]) if all(r.get("publicDate") for r in rows[:5]) else None
        if (session - date.fromisoformat(rows[0]["periodEnd"])).days > 200:
            rows = []
            reasons.append("Quarterly financial period is older than 200 days")
    if income and not fresh(income, now, 14):
        rows = []
        reasons.append("Quarterly financial observations are stale or future dated")
    if consecutive(rows, 5) and 330 <= (date.fromisoformat(rows[0]["periodEnd"]) - date.fromisoformat(rows[4]["periodEnd"])).days <= 400:
        g["revenueYoY"] = pct(rows[0].get("revenue"), rows[4].get("revenue"))
        eps, prior = rows[0].get("epsDiluted"), rows[4].get("epsDiluted")
        g["epsYoY"] = pct(eps, prior)
        if eps is not None and prior is not None:
            g["epsChange"] = eps - prior
            g["epsTurnaround"] = prior <= 0 < eps
    if consecutive(rows, 4):
        changes = [pct(a.get("revenue"), b.get("revenue")) for a, b in zip(rows[:3], rows[1:4])]
        if all(v is not None for v in changes):
            g["revenueQoQ"] = sum(changes) / 3
        revenue = [r.get("revenue") for r in rows[:4]]
        if all(v is not None for v in revenue) and sum(revenue) > 0:
            for target, field in (("operatingMargin", "operatingIncome"), ("netMargin", "netIncome")):
                values = [r.get(field) for r in rows[:4]]
                if all(v is not None for v in values):
                    g[target] = sum(values) / sum(revenue) * 100
    inv = _statement_rows(inventory, session, now) if fresh(inventory, now, 14) else []
    if consecutive(inv, 2):
        g["inventoryQoQ"] = pct(inv[0].get("inventory"), inv[1].get("inventory"))
        g["inventoryPeriodEnd"] = inv[0]["periodEnd"]
    if any(g[k] is None for k in ("revenueYoY", "epsYoY", "revenueQoQ", "operatingMargin", "netMargin")):
        reasons.append("Incomplete quarterly history or non-meaningful growth denominator")
    v = None
    if _iso_date(valuation.get("date")) and valuation["date"] <= session.isoformat() and fresh(valuation, now, 7):
        v = {k: valuation.get(k) for k in ("date", "source", "pe", "pb", "debtEquityPct", "observedAt")}
        v.update(dateQuality="current_reference", sourceDates=valuation.get("sourceDates", {}))
        v["fcfYieldPct"] = None
        flows = _statement_rows(cashflow, session, now) if fresh(cashflow, now, 14) else []
        cap = valuation.get("marketCap")
        if consecutive(flows, 4) and valuation.get("currency") == flows[0].get("currency") and cap and cap > 0:
            # A cash flow report older than two quarters cannot describe current TTM cash generation.
            age = (session - date.fromisoformat(flows[0]["periodEnd"])).days
            fcf = [r.get("freeCashFlow") for r in flows[:4]]
            if 0 <= age <= 200 and all(x is not None for x in fcf):
                v["fcfYieldPct"] = sum(fcf) / cap * 100
                v["source"] = f'{valuation.get("source")} · FCF {cashflow.get("source")}'
                v["sourceDates"] = {**v["sourceDates"], "cashflowPeriodEnd": flows[0]["periodEnd"], "cashflowObservedAt": cashflow.get("observedAt")}
        if not valuation.get("currency") or valuation.get("currency") != valuation.get("financialCurrency"):
            v.update(pe=None, pb=None, fcfYieldPct=None, debtEquityPct=None)
            reasons.append("Currency mismatch; no guessed FX conversion")
        if (session - date.fromisoformat(valuation["date"])).days > 7:
            v.update(pe=None, pb=None, fcfYieldPct=None, debtEquityPct=None)
            reasons.append("Valuation quote is older than seven days")
    elif valuation:
        reasons.append("Valuation observation is stale, future dated or lacks a valid quote date")
    return g, v, reasons


def _statement_rows(dataset: dict, session: date, now: datetime) -> list[dict]:
    unique = {}
    selected = [r for r in dataset.get("rows", []) if isinstance(r, dict) and _iso_date(r.get("periodEnd"))
                and r["periodEnd"] <= session.isoformat() and (not r.get("publicDate") or
                _iso_date(r["publicDate"]) and r["publicDate"] <= now.date().isoformat())]
    for row in sorted(selected, key=lambda r: (r["periodEnd"], r.get("publicDate") or ""), reverse=True):
        unique.setdefault(row["periodEnd"], row)
    return list(unique.values())


def fmp_rows(payload: list, ticker: str, kind: str, today: date) -> list[dict]:
    fields = {"income": {"revenue": "revenue", "epsDiluted": "epsDiluted", "operatingIncome": "operatingIncome", "netIncome": "netIncome"},
              "cashflow": {"freeCashFlow": "freeCashFlow"}, "inventory": {"inventory": "inventory"}}[kind]
    rows = {}
    for r in payload:
        if not isinstance(r, dict):
            continue
        end = _iso_date(r.get("date"))
        public = max(filter(None, (_iso_date(r.get("filingDate") or r.get("fillingDate")), _iso_date(r.get("acceptedDate")))), default=None)
        if r.get("symbol") != ticker or r.get("period") not in ("Q1", "Q2", "Q3", "Q4") or not end or end > today.isoformat() or public and public > today.isoformat():
            continue
        row = {"periodEnd": end, "publicDate": public, "currency": r.get("reportedCurrency"),
               "dateQuality": "filed" if public else "unknown_publication_date",
               **{key: _number(r.get(source) if source in r else r.get("epsdiluted") if key == "epsDiluted" else None) for key, source in fields.items()}}
        if not any(row[key] is not None for key in fields):
            continue
        previous = rows.get(end)
        if previous is None or (public or "") > (previous.get("publicDate") or ""):
            rows[end] = row
    return sorted(rows.values(), key=lambda r: r["periodEnd"], reverse=True)[:5]


class FmpBudget:
    """Single writer shares the existing persisted account ledger with the legacy importer."""
    def __init__(self, path: Path, key: str, now: datetime, transport=request_fmp):
        self.path, self.key, self.now, self.transport = path, key, now, transport
        self.cache = _cache(path)
        self.denied, self.attempts = {}, 0
        self.disabled = not key or self.cache.get("blockedDate") == now.date().isoformat()
        cutoff = (now.date() - timedelta(days=29)).isoformat()
        if any(not isinstance(u, dict) or not _iso_date(u.get("date")) or any(
                not isinstance(u.get(k), int) or isinstance(u[k], bool) or u[k] < 0 for k in ("calls", "bytes")) for u in self.cache["usage"]):
            raise FmpFailure("cache_unreadable")
        self.cache["usage"] = [u for u in self.cache["usage"] if cutoff <= u.get("date", "") <= now.date().isoformat()]
        self.today = next((u for u in self.cache["usage"] if u.get("date") == now.date().isoformat()), None)
        if self.today is None:
            self.today = {"date": now.date().isoformat(), "calls": 0, "bytes": 0}
            self.cache["usage"].append(self.today)

    def get(self, endpoint: str, params: dict) -> list:
        if self.disabled or self.denied.get(endpoint, 0) >= 3 or self.today["calls"] >= 100:
            return []
        if self.today["bytes"] + _MAX_RESPONSE_BYTES > _DAILY_BYTES or sum(u["bytes"] for u in self.cache["usage"]) + _MAX_RESPONSE_BYTES > _ROLLING_BYTES:
            return []
        self.today["calls"] += 1
        self.attempts += 1
        self.today["bytes"] += _MAX_RESPONSE_BYTES
        write_json(self.path, self.cache)
        try:
            value, used = self.transport(endpoint, params, self.key)
            if not isinstance(value, list) or not isinstance(used, int) or not 0 <= used <= _MAX_RESPONSE_BYTES:
                raise FmpFailure("invalid_response")
            self.today["bytes"] -= _MAX_RESPONSE_BYTES - used
            self.denied[endpoint] = 0
            return value
        except FmpFailure as error:
            if error.code == "plan_unavailable":
                self.denied[endpoint] = self.denied.get(endpoint, 0) + 1
            else:
                self.disabled = True
                self.cache.update(blockedDate=self.now.date().isoformat(), blockedReason=error.code)
            return []
        except Exception:
            self.disabled = True
            self.cache.update(blockedDate=self.now.date().isoformat(), blockedReason="provider_error")
            return []
        finally:
            write_json(self.path, self.cache)


def yahoo_fetch(ticker: str, needed: set[str], now: datetime) -> dict:
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError
    stock = yf.Ticker(ticker)
    result = {}
    try:
        info = stock.get_info()
    except YFRateLimitError:
        return {"error": "rate_limited"}
    except Exception:
        return {"error": "provider_unavailable"}
    currency = info.get("financialCurrency")
    observed = now.isoformat()
    if "valuation" in needed:
        stamp = _number(info.get("regularMarketTime"))
        quote_date = None
        try:
            quote_date = datetime.fromtimestamp(stamp, UTC).date().isoformat() if stamp else None
        except (ValueError, OverflowError, OSError):
            pass
        result["valuation"] = {"observedAt": observed, "source": "Yahoo", "date": quote_date,
                               "pe": _number(info.get("trailingPE")), "pb": _number(info.get("priceToBook")),
                               "debtEquityPct": _number(info.get("debtToEquity")), "marketCap": _number(info.get("marketCap")),
                               "currency": info.get("currency"), "financialCurrency": currency}
    if "profile" in needed:
        result["profile"] = {"observedAt": observed, "source": "Yahoo", "name": info.get("shortName"), "currency": info.get("currency"),
                             "ipoDate": None, "ipoDateReason": "unavailable_from_yahoo"}
    for kind, method, fields in (
            ("income", stock.get_income_stmt, {"revenue": "TotalRevenue", "epsDiluted": "DilutedEPS", "operatingIncome": "OperatingIncome", "netIncome": "NetIncome"}),
            ("cashflow", stock.get_cash_flow, {"freeCashFlow": "FreeCashFlow"}),
            ("inventory", stock.get_balance_sheet, {"inventory": "Inventory"}),
    ):
        if kind not in needed:
            continue
        try:
            frame = method(freq="quarterly")
            rows = []
            for column in frame.columns:
                end = column.date().isoformat()
                if end > now.date().isoformat():
                    continue
                values = {key: _number(frame.loc[field, column]) if field in frame.index else None for key, field in fields.items()}
                if not any(v is not None for v in values.values()):
                    continue
                rows.append({"periodEnd": end, "publicDate": None, "dateQuality": "unknown_publication_date", "currency": currency, **values})
            if rows:
                result[kind] = {"observedAt": observed, "source": "Yahoo", "rows": sorted(rows, key=lambda r: r["periodEnd"], reverse=True)[:5]}
        except YFRateLimitError:
            result["error"] = "rate_limited"
            break
        except Exception:
            result["error"] = "provider_unavailable"
    return result


def _provider_loop(connection, yahoo, transport):
    """A provider call cannot trap the parent past its deadline."""
    try:
        while True:
            task = connection.recv()
            if task is None:
                return
            kind, args = task
            try:
                connection.send((True, yahoo(*args) if kind == "yahoo" else transport(*args)))
            except FmpFailure as error:
                connection.send((False, error.code))
            except Exception:
                connection.send((False, "provider_unavailable"))
    except (EOFError, OSError):
        return
    finally:
        connection.close()


class ProviderWorkers:
    """Two reusable, cancellable processes; provider waiting obeys one absolute deadline."""
    def __init__(self, deadline, yahoo=yahoo_fetch, transport=request_fmp):
        self.deadline, self.yahoo, self.transport, self.workers = deadline, yahoo, transport, {}

    def _start(self, slot, kind, args):
        if slot not in self.workers:
            ctx = mp.get_context("spawn")
            parent, child = ctx.Pipe()
            process = ctx.Process(target=_provider_loop, args=(child, self.yahoo, self.transport), daemon=True)
            process.start()
            child.close()
            self.workers[slot] = (process, parent)
        self.workers[slot][1].send((kind, args))

    def _finish(self, slot, timeout):
        process, connection = self.workers[slot]
        remaining = min(timeout, max(0, self.deadline - time.monotonic()))
        if connection.poll(remaining):
            try:
                ok, value = connection.recv()
            except (EOFError, OSError):
                raise FmpFailure("provider_unavailable") from None
            if ok:
                return value
            raise FmpFailure(value)
        process.terminate()
        process.join(timeout=0.1)
        connection.close()
        del self.workers[slot]
        raise FmpFailure("time_budget" if time.monotonic() >= self.deadline else "provider_timeout")

    def fetch_fmp(self, endpoint, params, key):
        if time.monotonic() >= self.deadline:
            raise FmpFailure("time_budget")
        self._start(0, "fmp", (endpoint, params, key))
        return self._finish(0, 15)

    def fetch_yahoo_batch(self, batch, now):
        started = time.monotonic()
        for slot, (ticker, needed) in enumerate(batch):
            self._start(slot, "yahoo", (ticker, needed, now))
        results = []
        for slot, (ticker, _) in enumerate(batch):
            try:
                result = self._finish(slot, max(0, 60 - (time.monotonic() - started)))
            except FmpFailure as error:
                result = {"error": error.code}
            results.append((ticker, result))
        return results

    def close(self):
        for process, connection in self.workers.values():
            process.terminate()
            process.join(timeout=0.1)
            connection.close()
        self.workers.clear()


def _statement_complete(dataset, kind):
    fields = {"income": ("revenue", "epsDiluted", "operatingIncome", "netIncome"),
              "cashflow": ("freeCashFlow",), "inventory": ("inventory",)}[kind]
    count = {"income": 5, "cashflow": 4, "inventory": 2}[kind]
    rows = dataset.get("rows", [])
    return consecutive(rows, count) and all(_number(r.get(k)) is not None for r in rows[:count] for k in fields)


def _quality(dataset, kind):
    rows = dataset.get("rows", [])
    return (_statement_complete(dataset, kind), sum(v is not None for r in rows for k, v in r.items()
            if k not in ("periodEnd", "publicDate", "currency", "dateQuality")), len(rows))


def _value_complete(value):
    return bool(value and all(_number(value.get(k)) is not None for k in ("pe", "pb", "fcfYieldPct", "debtEquityPct"))
                and value["pe"] > 0 and value["pb"] > 0 and value["debtEquityPct"] >= 0)


def _dataset_due(row, kind, now):
    ttl = TTLS[kind]
    return not fresh(row.get(kind), now, ttl) and not fresh(
        {"observedAt": row.get("missingDatasets", {}).get(kind)}, now, ttl)


def select_work(tickers: list[str], priority: list[str], cache: dict, now: datetime, limit=600) -> list[str]:
    names = _safe_tickers(tickers)
    priority_set = set(_safe_tickers(priority)) & set(names)
    def due(ticker):
        row = cache.get(ticker, {})
        retry = _stamp(row.get("attemptedAt"))
        if retry and 0 <= (now - retry).total_seconds() < 86400:
            return False
        return any(_dataset_due(row, kind, now) for kind in TTLS)
    sort = lambda ticker: (cache.get(ticker, {}).get("attemptedAt", ""), ticker)
    first = sorted((t for t in names if t in priority_set and due(t)), key=sort)
    rest = sorted((t for t in names if t not in priority_set and due(t)), key=sort)
    chosen = []
    while len(chosen) < limit and (first or rest):
        for pool in (first, first, rest):
            if pool and len(chosen) < limit:
                chosen.append(pool.pop(0))
    return chosen


def enrich(cache_path: Path, ledger_path: Path, tickers: list[str], priority: list[str], session: date,
           key="", time_budget=1200, limit=600, now=None, yahoo=yahoo_fetch,
           transport=request_fmp, worker_factory=ProviderWorkers, refresh=True) -> dict:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    names = _safe_tickers(tickers)
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"rows": {}}
    if not isinstance(cache, dict) or not isinstance(cache.get("rows"), dict):
        raise ValueError("fundamental_cache_unreadable")
    rows = cache["rows"]
    if any(not isinstance(row, dict) or not isinstance(row.get("missingDatasets", {}), dict)
           or any(not isinstance(row[k], dict) for k in TTLS if k in row) for row in rows.values()):
        raise ValueError("fundamental_cache_unreadable")
    deadline = time.monotonic() + min(max(0, time_budget), 1200)
    workers = worker_factory(deadline, yahoo=yahoo, transport=transport)
    fmp, ledger_error = None, None
    if refresh:
        try:
            fmp = FmpBudget(ledger_path, key, now, transport=workers.fetch_fmp)
        except FmpFailure as error:
            ledger_error = error.code  # Never reset a corrupt account quota.
    selected = select_work(names, priority, rows, now, min(max(0, limit), 600)) if refresh else []
    refreshed, stop = 0, "complete" if refresh else "cached"
    try:
        for offset in range(0, len(selected), 2):
            if time.monotonic() >= deadline:
                stop = "time_budget"; break
            batch = []
            for ticker in selected[offset:offset + 2]:
                if time.monotonic() >= deadline:
                    stop = "time_budget"; break
                row = rows.setdefault(ticker, {})
                needed = {k for k in TTLS if _dataset_due(row, k, now)}
                if fmp:
                    for kind, endpoint in (("income", "income-statement"), ("cashflow", "cash-flow-statement"), ("inventory", "balance-sheet-statement")):
                        if kind in needed and time.monotonic() < deadline:
                            normal = fmp_rows(fmp.get(endpoint, {"symbol": ticker, "period": "quarter", "limit": 5}), ticker, kind, now.date())
                            if normal:
                                row[kind] = {"observedAt": now.isoformat(), "source": "FMP", "rows": normal}
                                if _statement_complete(row[kind], kind):
                                    needed.remove(kind)
                    if "profile" in needed and time.monotonic() < deadline:
                        profile = next((p for p in fmp.get("profile", {"symbol": ticker}) if isinstance(p, dict) and p.get("symbol") == ticker), None)
                        if profile:
                            ipo = _iso_date(profile.get("ipoDate"))
                            row["profile"] = {"observedAt": now.isoformat(), "source": "FMP", "name": profile.get("companyName"),
                                              "ipoDate": ipo if ipo and ipo <= now.date().isoformat() else None,
                                              "ipoDateReason": "future_date" if ipo and ipo > now.date().isoformat() else "missing" if not ipo else None,
                                              "currency": profile.get("currency")}
                            needed.remove("profile")
                    if "valuation" in needed and time.monotonic() < deadline:
                        # FMP TTM ratios have ratio units for debt/equity; Yahoo's field is already percent.
                        ratios = next((p for p in fmp.get("ratios-ttm", {"symbol": ticker}) if isinstance(p, dict) and p.get("symbol") == ticker), None)
                        if ratios:
                            row["fmpRatios"] = {"pe": _number(ratios.get("priceToEarningsRatioTTM")), "pb": _number(ratios.get("priceToBookRatioTTM")), "debtEquityPct": _number(ratios.get("debtToEquityRatioTTM")), "observedAt": now.isoformat()}
                # Persist completed FMP calls before potentially slow Yahoo requests.
                write_json(cache_path, cache)
                if needed and time.monotonic() < deadline:
                    batch.append((ticker, needed))
                else:
                    row.update(attemptedAt=now.isoformat(), error="time_budget" if needed else None)
                    if needed:
                        stop = "time_budget"
                    refreshed += 1
            limited = False
            for ticker, result in workers.fetch_yahoo_batch(batch, now) if batch and time.monotonic() < deadline else []:
                row = rows[ticker]
                requested = next(needed for name, needed in batch if name == ticker)
                no_data = row.setdefault("missingDatasets", {})
                if not result.get("error"):
                    for kind in requested:
                        if kind not in result:
                            no_data[kind] = now.isoformat()
                for kind, dataset in result.items():
                    if kind not in TTLS or not isinstance(dataset, dict):
                        continue
                    existing = row.get(kind, {})
                    no_data.pop(kind, None)
                    if kind not in ("income", "cashflow", "inventory") or not fresh(existing, now, TTLS[kind]) or _quality(dataset, kind) > _quality(existing, kind):
                        row[kind] = dataset
                # Only use a complete FMP ratio set, with compatible Yahoo quote/currency context.
                ratios, val = row.get("fmpRatios", {}), row.get("valuation")
                if val and fresh(val, now, 7) and fresh(ratios, now, 7) and all(ratios.get(k) is not None for k in ("pe", "pb", "debtEquityPct")):
                    val.update(pe=ratios["pe"], pb=ratios["pb"], debtEquityPct=ratios["debtEquityPct"] * 100, source="FMP TTM ratios / Yahoo quote",
                               sourceDates={"ratiosObservedAt": ratios["observedAt"], "quoteDate": val.get("date")})
                row.update(attemptedAt=now.isoformat(), error=result.get("error"))
                limited |= result.get("error") == "rate_limited"
                refreshed += 1
                write_json(cache_path, cache)
                if result.get("error") == "time_budget":
                    stop = "time_budget"
            if limited:
                stop = "yahoo_rate_limited"; break
            if stop != "complete":
                break
            remaining = deadline - time.monotonic()
            if offset + 2 < len(selected) and remaining > 0:
                time.sleep(min(1, remaining))
    finally:
        workers.close()
    if time.monotonic() >= deadline and refreshed < len(selected) and stop == "complete":
        stop = "time_budget"
    output = []
    details = {}
    dataset_counts = {k: {"fresh": 0, "stale": 0, "missing": 0, "no_data": 0} for k in TTLS}
    for ticker in names:
        row = rows.get(ticker, {})
        for kind, ttl in TTLS.items():
            dataset_counts[kind]["no_data" if not row.get(kind) and not _dataset_due(row, kind, now) else
                                 "missing" if not row.get(kind) else "fresh" if fresh(row[kind], now, ttl) else "stale"] += 1
        if not row:
            continue
        g, v, reasons = financial_metrics(row.get("income", {}), row.get("cashflow", {}), row.get("inventory", {}), row.get("valuation", {}), session, now)
        if row.get("error"):
            reasons.append(row["error"])
        p = row.get("profile", {})
        sources = sorted({d.get("source") for d in row.values() if isinstance(d, dict) and d.get("source")})
        complete_growth = all(g[k] is not None for k in GROWTH_FIELDS)
        complete_value = _value_complete(v)
        output.append({"ticker": ticker, "source": " / ".join(sources), "status": "ready" if complete_growth and complete_value else "partial" if v or g["periodEnd"] else "unavailable", "observedAt": row.get("attemptedAt"),
                       "profile": {k: p.get(k) for k in ("name", "ipoDate", "currency", "ipoDateReason")}, "growth": g, "value": v, "reasons": reasons,
                       "datasets": {k: {"source": row.get(k, {}).get("source"), "observedAt": row.get(k, {}).get("observedAt"),
                                         "status": "no_data" if not row.get(k) and not _dataset_due(row, k, now) else
                                         "missing" if not row.get(k) else "fresh" if fresh(row[k], now, ttl) else "stale"} for k, ttl in TTLS.items()}})
        details[ticker] = {k: row.get(k) for k in ("income", "cashflow", "inventory", "valuation", "profile")}
    return {"schemaVersion": SCHEMA, "sessionDate": session.isoformat(), "generatedAt": now.isoformat(), "dataVersion": str(uuid4()), "rows": output, "details": details,
            "publicationPolicy": "encrypted_private_reference",
            "coverage": {"universe": len(names), "observed": len(output), "missing": len(names) - len(output), "refreshed": refreshed,
                         "growthComplete": sum(all(r["growth"][k] is not None for k in GROWTH_FIELDS) for r in output),
                         "valueComplete": sum(_value_complete(r["value"]) for r in output)},
            "datasetCoverage": dataset_counts, "stopReason": stop,
            "providerStatus": {"fmp": ledger_error or "cached" if not refresh else ledger_error or (
                fmp.cache.get("blockedReason") if fmp and fmp.disabled and key else "budget_exhausted" if fmp and fmp.today["calls"] >= 100 else "ready" if key else "missing_api_key"),
                               "fmpRequests": fmp.attempts if fmp else 0, "fmpCallsToday": fmp.today["calls"] if fmp else None}}
