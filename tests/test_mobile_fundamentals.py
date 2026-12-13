from __future__ import annotations

import json
import sys
import time
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from stock_scout.pipeline import mobile_fundamentals as fundamentals
from stock_scout.pipeline.mobile_fmp import FmpFailure, write_json

NOW = datetime(2026, 10, 12, 12, tzinfo=UTC)
SESSION = date(2026, 10, 9)
ENDS = ["2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30"]


def statement(kind, source="Yahoo"):
    rows = []
    for i, end in enumerate(ENDS):
        revenue = [160, 150, 140, 130, 100][i]
        values = {"income": {"revenue": revenue, "epsDiluted": 2 if i == 0 else 1,
                             "operatingIncome": revenue * .2, "netIncome": revenue * .15},
                  "cashflow": {"freeCashFlow": 10}, "inventory": {"inventory": 30 if i == 0 else 20}}[kind]
        rows.append({"periodEnd": end, "publicDate": None, "currency": "USD", **values})
    return {"source": source, "observedAt": NOW.isoformat(), "rows": rows}


def datasets():
    return {**{k: statement(k) for k in ("income", "cashflow", "inventory")},
            "valuation": {"source": "Yahoo", "observedAt": NOW.isoformat(), "date": SESSION.isoformat(),
                          "pe": 20, "pb": 2, "debtEquityPct": 50, "marketCap": 1000,
                          "currency": "USD", "financialCurrency": "USD"},
            "profile": {"source": "Yahoo", "observedAt": NOW.isoformat(), "name": "Example", "ipoDate": None, "currency": "USD"}}


def metrics(data):
    return fundamentals.financial_metrics(*(data[k] for k in ("income", "cashflow", "inventory", "valuation")), SESSION, NOW)


class InlineWorkers:
    """Deterministic unit transport; production uses cancellable provider processes."""
    def __init__(self, deadline, yahoo, transport):
        self.yahoo, self.transport = yahoo, transport
    def fetch_fmp(self, *args):
        return self.transport(*args)
    def fetch_yahoo_batch(self, batch, now):
        return [(ticker, self.yahoo(ticker, needed, now)) for ticker, needed in batch]
    def close(self):
        pass


def slow_yahoo(*_):
    time.sleep(30)
    return {}


def slow_fmp(*_):
    time.sleep(30)
    return [], 0


def test_growth_and_ttm_use_the_required_quarters():
    growth, value, reasons = metrics(datasets())
    assert growth["revenueYoY"] == pytest.approx(60)
    assert growth["epsYoY"] == pytest.approx(100)
    assert growth["revenueQoQ"] == pytest.approx(sum([(160 / 150 - 1) * 100, (150 / 140 - 1) * 100, (140 / 130 - 1) * 100]) / 3)
    assert growth["operatingMargin"] == pytest.approx(20)
    assert growth["netMargin"] == pytest.approx(15)
    assert growth["inventoryQoQ"] == 50
    assert value["fcfYieldPct"] == 4
    assert value["sourceDates"]["cashflowPeriodEnd"] == ENDS[0]
    assert not reasons


@pytest.mark.parametrize("prior", [0, -1])
def test_eps_zero_or_loss_is_not_an_invented_growth_percentage(prior):
    data = datasets()
    data["income"]["rows"][4]["epsDiluted"] = prior
    growth, _, reasons = metrics(data)
    assert growth["epsYoY"] is None
    assert growth["epsTurnaround"] is True
    assert growth["epsChange"] == 2 - prior
    assert reasons


@pytest.mark.parametrize("mutation", ["gap", "currency", "duplicate", "missing"])
def test_quarterly_gaps_currencies_and_ipo_history_cannot_create_complete_growth(mutation):
    data = datasets()
    if mutation == "gap":
        data["income"]["rows"][2]["periodEnd"] = "2025-10-01"
    elif mutation == "currency":
        data["income"]["rows"][2]["currency"] = "EUR"
    elif mutation == "duplicate":
        data["income"]["rows"][2]["periodEnd"] = ENDS[1]
    else:
        data["income"]["rows"] = data["income"]["rows"][:2]
    growth, _, _ = metrics(data)
    assert growth["revenueYoY"] is None
    assert growth["epsYoY"] is None
    assert growth["operatingMargin"] is None


def test_fiscal_year_rollover_and_unknown_publication_are_explicit():
    growth, _, _ = metrics(datasets())
    assert growth["revenueQoQ"] is not None
    assert growth["publicDate"] is None
    assert growth["dateQuality"] == "current_reference"


def test_public_date_covers_later_restatements_and_future_filings_are_excluded():
    data = datasets()
    for row in data["income"]["rows"]:
        row["publicDate"] = "2026-08-01"
    data["income"]["rows"][4]["publicDate"] = "2026-10-10"
    growth, _, _ = metrics(data)
    assert growth["publicDate"] == "2026-10-10"
    data["income"]["rows"][4]["publicDate"] = "2026-10-13"
    growth, _, _ = metrics(data)
    assert growth["revenueYoY"] is None


@pytest.mark.parametrize("kind, field, value", [
    ("income", "observedAt", (NOW - timedelta(days=15)).isoformat()),
    ("income", "observedAt", (NOW + timedelta(days=1)).isoformat()),
    ("valuation", "observedAt", (NOW - timedelta(days=8)).isoformat()),
    ("valuation", "date", "2026-10-13"),
    ("valuation", "date", "2026-09-30"),
])
def test_stale_and_future_observations_do_not_produce_scores(kind, field, value):
    data = datasets()
    data[kind][field] = value
    growth, valuation, reasons = metrics(data)
    if kind == "income":
        assert all(growth[k] is None for k in fundamentals.GROWTH_FIELDS)
    else:
        assert valuation is None or all(valuation[k] is None for k in ("pe", "pb", "fcfYieldPct", "debtEquityPct"))
    assert reasons


@pytest.mark.parametrize("mutation", ["missing", "currency", "future_filing", "stale", "info_shortcut"])
def test_fcf_requires_four_real_compatible_quarters(mutation):
    data = datasets()
    if mutation == "missing":
        data["cashflow"]["rows"][1]["freeCashFlow"] = None
    elif mutation == "currency":
        data["cashflow"]["rows"][1]["currency"] = "EUR"
    elif mutation == "future_filing":
        data["cashflow"]["rows"][0]["publicDate"] = "2026-10-13"
        data["cashflow"]["rows"] = data["cashflow"]["rows"][:4]
    elif mutation == "stale":
        data["cashflow"]["observedAt"] = (NOW - timedelta(days=15)).isoformat()
    else:
        data["cashflow"] = {}
        data["valuation"]["freeCashflow"] = 999
    assert metrics(data)[1]["fcfYieldPct"] is None


def test_currency_missing_or_quote_units_mismatch_invalidates_value():
    for currency in (None, "EUR", "GBp"):
        data = datasets()
        data["valuation"]["currency"] = currency
        assert all(metrics(data)[1][k] is None for k in ("pe", "pb", "debtEquityPct", "fcfYieldPct"))


def test_inventory_dates_and_currencies_are_checked_without_growth_penalty():
    data = datasets()
    data["inventory"]["rows"][0]["periodEnd"] = "2026-12-31"
    data["inventory"]["rows"][1]["currency"] = "EUR"
    growth, _, _ = metrics(data)
    assert growth["inventoryQoQ"] is None
    assert all(growth[k] is not None for k in fundamentals.GROWTH_FIELDS)


def test_fmp_statement_normalizer_handles_bad_rows_restatements_and_future_ipo_periods():
    rows = [None, {"symbol": "AAA", "period": "FY", "date": ENDS[0], "revenue": 900},
            {"symbol": "BBB", "period": "Q2", "date": ENDS[0], "revenue": 900},
            {"symbol": "AAA", "period": "Q4", "date": "2026-12-31", "revenue": 900},
            {"symbol": "AAA", "period": "Q2", "date": ENDS[0], "revenue": 100, "filingDate": "2026-08-01", "reportedCurrency": "USD"},
            {"symbol": "AAA", "period": "Q2", "date": ENDS[0], "revenue": 110, "epsdiluted": 1, "acceptedDate": "2026-10-10", "reportedCurrency": "USD"},
            {"symbol": "AAA", "period": "Q2", "date": ENDS[0], "revenue": 999, "acceptedDate": "2026-10-13", "reportedCurrency": "USD"}]
    result = fundamentals.fmp_rows(rows, "AAA", "income", NOW.date())
    assert len(result) == 1
    assert result[0]["revenue"] == 110 and result[0]["epsDiluted"] == 1


def test_two_thirds_priority_quota_is_fair_and_future_attempts_do_not_block_refresh():
    names = ["A", "B", "C", "D", "E", "F", "G", "H", "I"]
    chosen = fundamentals.select_work(names, names[:6], {}, NOW, limit=6)
    assert chosen == ["A", "B", "G", "C", "D", "H"]
    assert fundamentals.select_work(["A"], [], {"A": {"attemptedAt": (NOW + timedelta(days=1)).isoformat()}}, NOW) == ["A"]


def test_cache_only_is_nonmutating_and_coverage_counts_unique_universe(tmp_path):
    cache, ledger = tmp_path / "cache.json", tmp_path / "ledger.json"
    write_json(cache, {"rows": {"AAA": datasets()}})
    before = cache.read_bytes()
    ledger.write_text("invalid ledger")
    result = fundamentals.enrich(cache, ledger, ["aaa", "AAA", "BBB", "bad/ticker"], [], SESSION,
                                 now=NOW, refresh=False, worker_factory=InlineWorkers)
    assert result["coverage"] == {"universe": 2, "observed": 1, "missing": 1, "refreshed": 0, "growthComplete": 1, "valueComplete": 1}
    assert result["datasetCoverage"]["income"] == {"fresh": 1, "stale": 0, "missing": 1, "no_data": 0}
    assert result["stopReason"] == "cached"
    assert cache.read_bytes() == before and ledger.read_text() == "invalid ledger"


@pytest.mark.parametrize("field, value", [("pe", -5), ("pb", 0), ("debtEquityPct", -1)])
def test_value_complete_coverage_matches_meaningful_value_inputs(tmp_path, field, value):
    data = datasets()
    data["valuation"][field] = value
    write_json(tmp_path / "cache.json", {"rows": {"AAA": data}})
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA"], [], SESSION,
                                 now=NOW, refresh=False, worker_factory=InlineWorkers)
    assert result["coverage"]["growthComplete"] == 1
    assert result["coverage"]["valueComplete"] == 0
    assert result["rows"][0]["status"] == "partial"


def test_fmp_first_partial_ipo_survives_empty_fallback_and_does_not_leak_key(tmp_path):
    observed = []
    def transport(endpoint, params, key):
        observed.append(endpoint)
        if endpoint == "income-statement":
            return [{"symbol": "IPO", "period": "Q2", "date": ENDS[0], "revenue": 12, "reportedCurrency": "USD"}], 100
        if endpoint == "profile":
            return [{"symbol": "IPO", "companyName": "Young company", "ipoDate": "2026-12-01", "currency": "USD", "apikey": key}], 100
        return [], 10
    requested = []
    def yahoo(ticker, needed, now):
        requested.append(needed)
        return {}
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["IPO"], [], SESSION,
                                 key="test-secret", now=NOW, yahoo=yahoo, transport=transport, worker_factory=InlineWorkers)
    assert observed[0] == "income-statement"
    assert "income" in requested[0] and "profile" not in requested[0]
    assert result["rows"][0]["growth"]["periodEnd"] == ENDS[0]
    assert result["rows"][0]["growth"]["revenueYoY"] is None
    assert result["rows"][0]["profile"]["ipoDate"] is None
    assert "test-secret" not in json.dumps(result) + (tmp_path / "cache.json").read_text() + (tmp_path / "ledger.json").read_text()


def test_better_yahoo_statement_replaces_incomplete_fmp_as_a_whole(tmp_path):
    def transport(endpoint, params, _key):
        return ([{"symbol": "AAA", "period": "Q2", "date": ENDS[0], "revenue": 999, "reportedCurrency": "EUR"}] if endpoint == "income-statement" else [], 100)
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA"], [], SESSION,
                                 key="test-secret", now=NOW, yahoo=lambda *_: datasets(), transport=transport, worker_factory=InlineWorkers)
    assert result["details"]["AAA"]["income"]["source"] == "Yahoo"
    assert result["rows"][0]["growth"]["revenueYoY"] == pytest.approx(60)


def test_fmp_ratio_debt_equity_is_converted_once_and_incomplete_sets_do_not_mix(tmp_path):
    def transport(endpoint, params, _key):
        return ([{"symbol": "AAA", "priceToEarningsRatioTTM": 15, "priceToBookRatioTTM": 1.5, "debtToEquityRatioTTM": .75}] if endpoint == "ratios-ttm" else [], 100)
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA"], [], SESSION,
                                 key="test-secret", now=NOW, yahoo=lambda *_: datasets(), transport=transport, worker_factory=InlineWorkers)
    assert result["rows"][0]["value"]["debtEquityPct"] == 75
    again = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA"], [], SESSION, now=NOW,
                                refresh=False, worker_factory=InlineWorkers)
    assert again["rows"][0]["value"]["debtEquityPct"] == 75


def test_corrupt_ledger_fails_closed_but_yahoo_can_proceed(tmp_path):
    ledger = tmp_path / "ledger.json"
    ledger.write_text("invalid")
    result = fundamentals.enrich(tmp_path / "cache.json", ledger, ["AAA"], [], SESSION,
                                 key="test-secret", now=NOW, yahoo=lambda *_: datasets(), worker_factory=InlineWorkers,
                                 transport=lambda *_: pytest.fail("FMP request forbidden"))
    assert result["coverage"]["growthComplete"] == 1
    assert result["providerStatus"]["fmp"] == "cache_unreadable"
    assert ledger.read_text() == "invalid"


def test_daily_calls_are_reserved_and_never_reset_or_retry_when_blocked(tmp_path):
    path = tmp_path / "ledger.json"
    def limited(*_):
        raise FmpFailure("rate_limited")
    budget = fundamentals.FmpBudget(path, "test-secret", NOW, limited)
    assert budget.get("profile", {"symbol": "A"}) == []
    assert budget.get("profile", {"symbol": "B"}) == []
    assert budget.today["calls"] == 1
    another = fundamentals.FmpBudget(path, "test-secret", NOW, lambda *_: pytest.fail("no same-day retry"))
    assert another.get("profile", {"symbol": "C"}) == []
    assert another.today["calls"] == 1


def test_existing_daily_budget_and_endpoint_denials_are_bounded(tmp_path):
    path = tmp_path / "ledger.json"
    write_json(path, {"schemaVersion": "stockscout-fmp-cache/v1", "rows": {}, "usage": [{"date": NOW.date().isoformat(), "calls": 99, "bytes": 0}]})
    calls = []
    budget = fundamentals.FmpBudget(path, "test-secret", NOW, lambda *args: (calls.append(args) or [], 0))
    budget.get("profile", {"symbol": "A"})
    budget.get("profile", {"symbol": "B"})
    assert len(calls) == 1 and budget.today["calls"] == 100


def test_real_workers_terminate_hung_provider_at_deadline(tmp_path):
    started = time.monotonic()
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA", "BBB"], [], SESSION,
                                 now=NOW, time_budget=1.5, yahoo=slow_yahoo)
    assert time.monotonic() - started < 4
    assert result["stopReason"] == "time_budget"
    assert (tmp_path / "cache.json").exists()


def test_real_workers_bound_fmp_and_reserve_failed_request(tmp_path):
    started = time.monotonic()
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["AAA"], [], SESSION,
                                 key="test-secret", now=NOW, time_budget=1.5, transport=slow_fmp)
    assert time.monotonic() - started < 4
    assert result["stopReason"] == "time_budget"
    assert result["providerStatus"]["fmpRequests"] == 1
    assert json.loads((tmp_path / "ledger.json").read_text())["usage"][0]["calls"] == 1


def test_yahoo_rate_limit_stops_further_batches_and_persists_partial_data(tmp_path, monkeypatch):
    monkeypatch.setattr(fundamentals.time, "sleep", lambda _: None)
    requested = []
    def yahoo(ticker, needed, now):
        requested.append(ticker)
        return {"profile": datasets()["profile"], "error": "rate_limited"}
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["A", "B", "C"], [], SESSION,
                                 now=NOW, yahoo=yahoo, worker_factory=InlineWorkers)
    assert requested == ["A", "B"]
    assert result["stopReason"] == "yahoo_rate_limited"
    assert result["coverage"]["refreshed"] == 2


def test_swing_priority_has_freshness_security_beta_and_down_day_gates():
    from scripts.enrich_mobile_fundamentals import swing_priority
    base = {"quality": {"status": "fresh"}, "asOf": SESSION.isoformat(), "securityType": "common", "close": 5, "avgDollarVolume20": 5e6}
    rows = [{**base, "ticker": "RVOL", "rvol20": 2, "return1dPct": 1},
            {**base, "ticker": "LOW_BETA_HIGH", "new52WeekHigh": True, "beta252SPY": 1},
            {**base, "ticker": "HIGH", "new52WeekHigh": True, "beta252SPY": 1.1},
            {**base, "ticker": "DOWN", "return1dPct": 1, "beta252SPY": 1.1},
            {**base, "ticker": "ADR_DOUBLE", "securityType": "adr", "ytdReturnPct": 101},
            {**base, "ticker": "STALE", "gapPct": 4, "quality": {"status": "stale"}}]
    data = {"sessionDate": SESSION.isoformat(), "rows": rows, "benchmarks": {"SPY": {"asOf": SESSION.isoformat(), "return1dPct": -1}}}
    assert swing_priority(data) == ["RVOL", "HIGH", "DOWN"]
    data["benchmarks"]["SPY"]["return1dPct"] = -.99
    assert swing_priority(data) == ["RVOL", "HIGH"]


def test_yahoo_partial_statement_failure_preserves_other_datasets(monkeypatch):
    import yfinance
    class Stock:
        def get_info(self):
            return {"financialCurrency": "USD", "currency": "USD", "regularMarketTime": datetime(2026, 10, 9, 20, tzinfo=UTC).timestamp(),
                    "debtToEquity": 75, "trailingPE": 20, "priceToBook": 2, "marketCap": 1000, "freeCashflow": 9999}
        def get_income_stmt(self, **_):
            raise RuntimeError("secret-bearing provider error")
        def get_cash_flow(self, **_):
            return pd.DataFrame([[1, 2, 3, 4, 999]], index=["FreeCashFlow"], columns=pd.to_datetime(ENDS[:4] + ["2026-12-31"]))
        def get_balance_sheet(self, **_):
            return pd.DataFrame([[30, 20]], index=["Inventory"], columns=pd.to_datetime(ENDS[:2]))
    monkeypatch.setattr(yfinance, "Ticker", lambda _: Stock())
    result = fundamentals.yahoo_fetch("AAA", set(fundamentals.TTLS), NOW)
    assert result["error"] == "provider_unavailable"
    assert result["valuation"]["debtEquityPct"] == 75
    assert result["valuation"]["date"] == SESSION.isoformat()
    assert "freeCashflow" not in result["valuation"]
    assert len(result["cashflow"]["rows"]) == 4
    assert result["inventory"]["rows"][0]["publicDate"] is None
    assert "secret-bearing" not in json.dumps(result)


@pytest.mark.parametrize("corrupt", [False, True])
def test_cli_cache_only_exports_valid_empty_without_calls_when_cache_absent_or_corrupt(tmp_path, monkeypatch, capsys, corrupt):
    from scripts import enrich_mobile_fundamentals as cli
    root = tmp_path / "lab"
    (root / "scripts").mkdir(parents=True)
    (root / "AGENTS.md").write_text("StockScout Desktop Mobile Lab")
    report = root / "reports" / SESSION.isoformat()
    report.mkdir(parents=True)
    write_json(report / "swing-universe.json", {"schemaVersion": "stockscout-swing-universe/v1", "sessionDate": SESSION.isoformat(), "tickers": ["AAA"]})
    (report / "candidates.csv").write_text("ticker\nAAA\n")
    if corrupt:
        (root / "data").mkdir()
        (root / "data" / "mobile-fundamentals.json").write_text("corrupt")
    monkeypatch.setattr(cli, "__file__", str(root / "scripts" / "enrich_mobile_fundamentals.py"))
    monkeypatch.setattr(sys, "argv", ["enrich", "--report-dir", "reports/2026-10-09", "--session", "2026-10-09", "--no-refresh"])
    cli.main()
    result = json.loads((root / "work" / "fundamentals-private.json").read_text())
    assert result["schemaVersion"] == fundamentals.SCHEMA
    assert result["sessionDate"] == SESSION.isoformat()
    assert result["rows"] == [] and result["coverage"]["missing"] == 1
    assert not (root / "data" / "mobile-fmp.json").exists()
    assert result["stopReason"] == ("cache_unreadable" if corrupt else "cached")


def test_missing_ipo_financial_history_uses_dataset_ttl_instead_of_daily_redownload(tmp_path):
    result = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["IPO"], [], SESSION,
                                 now=NOW, yahoo=lambda *_: {}, worker_factory=InlineWorkers)
    assert result["datasetCoverage"]["income"]["no_data"] == 1
    next_day = fundamentals.enrich(tmp_path / "cache.json", tmp_path / "ledger.json", ["IPO"], [], SESSION,
                                   now=NOW + timedelta(days=1), yahoo=lambda *_: pytest.fail("no repeated unavailable history"), worker_factory=InlineWorkers)
    assert next_day["coverage"]["refreshed"] == 0
    cache = json.loads((tmp_path / "cache.json").read_text())["rows"]
    assert fundamentals.select_work(["IPO"], [], cache, NOW + timedelta(days=7)) == ["IPO"]
