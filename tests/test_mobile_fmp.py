from __future__ import annotations

import json
import urllib.error
from datetime import UTC, date, datetime, timedelta

import pytest

from stock_scout.pipeline import mobile_fmp as fmp

SESSION = date(2026, 10, 9)
NOW = datetime(2026, 10, 11, 12, tzinfo=UTC)


def test_priority_probes_never_expand_the_report_universe():
    from scripts.enrich_mobile_fmp import prioritise_tickers
    assert prioritise_tickers(["PRTH", "ROKU", "AAPL", "HUM"], "AAPL,ROKU,MISSING,AAPL") == ["AAPL", "ROKU", "PRTH", "HUM"]
    assert prioritise_tickers(["PRTH"], "AAPL,ROKU") == ["PRTH"]


def _profile(ticker):
    return [{"symbol": ticker, "companyName": ticker + " Corp", "ipoDate": "2026-02-10",
             "marketCap": 12000000, "currency": "USD", "sector": "Technology", "isAdr": False,
             "beta": 9.9, "price": 999, "apikey": "test-secret-only"}]


def _transport(endpoint, params, _key):
    return (_profile(params["symbol"]) if endpoint == "profile" else [], 200)


def test_missing_key_is_optional_and_never_requests_or_writes_prices(tmp_path):
    status, imported = fmp.enrich_mobile_fmp(tmp_path / "private.json", ["IPO"], SESSION, refresh=True,
                                           now=NOW, transport=lambda *_: pytest.fail("network"))
    assert status["status"] == "missing_api_key"
    assert status["requestsThisRun"] == 0
    assert status["coverage"]["profile"] == {"missing": 1}
    assert imported["rows"][0]["profile"]["value"] is None
    assert not list(tmp_path.iterdir())


def test_budget_persists_across_runs_and_resumes_incomplete_symbol(tmp_path):
    path = tmp_path / "private.json"
    first, _ = fmp.enrich_mobile_fmp(path, ["AAA", "BBB"], SESSION, api_key="test-secret-only", refresh=True,
                                   daily_calls=3, now=NOW, transport=_transport, sleep=lambda _: None)
    assert first["requestsThisRun"] == 3
    assert first["status"] == "local_budget_exhausted"
    second, imported = fmp.enrich_mobile_fmp(path, ["AAA", "BBB"], SESSION, api_key="test-secret-only", refresh=True,
                                           daily_calls=3, now=NOW, transport=_transport, sleep=lambda _: None)
    assert second["requestsThisRun"] == 0
    assert second["usage"]["calls"] == 3
    assert imported["rows"][1]["income"]["status"] == "missing"
    next_day, imported = fmp.enrich_mobile_fmp(path, ["AAA", "BBB"], SESSION, api_key="test-secret-only", refresh=True,
                                             daily_calls=3, now=NOW + timedelta(days=1), transport=_transport, sleep=lambda _: None)
    assert next_day["requestsThisRun"] == 1
    assert imported["rows"][1]["income"]["status"] == "no_data"
    assert "test-secret-only" not in path.read_text()
    assert "AAA Corp" not in json.dumps(first)  # Public status is metadata only.


def test_profile_ipo_reference_nullable_and_no_foreign_price_or_beta(tmp_path):
    raw = _profile("IPO")
    raw[0].update({"ipoDate": "2026-10-12", "marketCap": float("nan")})
    profile = fmp.normalise_profile(raw, "IPO", SESSION)
    assert profile["ipoDate"] is None
    assert profile["ipoDateReason"] == "future_date"
    assert profile["marketCap"] is None
    assert profile["sourceAsOf"] is None and profile["dateQuality"] == "current_reference"
    assert "beta" not in profile and "price" not in profile and "apikey" not in profile


def test_annual_statements_exclude_future_periods_and_filings():
    rows = [{"symbol": "AAA", "period": "FY", "date": "2025-12-31", "filingDate": "2026-03-01", "reportedCurrency": "USD", "revenue": 100, "epsDiluted": -1},
            {"symbol": "AAA", "period": "FY", "date": "2025-12-31", "filingDate": "2026-10-12", "revenue": 999},
            {"symbol": "AAA", "period": "FY", "date": "2026-12-31", "revenue": 999},
            {"symbol": "AAA", "period": "FY", "date": "2024-12-31", "reportedCurrency": "EUR", "revenue": 90},
            {"symbol": "AAA", "period": "Q3", "date": "2026-09-30", "revenue": 20},
            {"symbol": "ZZZ", "period": "FY", "date": "2025-12-31", "revenue": 9}]
    result = fmp.normalise_income(rows, "AAA", SESSION)
    assert len(result) == 2
    assert result[0]["revenue"] == 100 and result[0]["epsDiluted"] == -1
    assert result[0]["dateQuality"] == "filed"
    assert result[1]["dateQuality"] == "unknown_publication_date"
    assert result[1]["publicDate"] is None


def test_paid_endpoint_denials_are_bounded_and_preserve_other_dataset(tmp_path):
    calls = []

    def transport(endpoint, params, key):
        calls.append(endpoint)
        if endpoint == "income-statement":
            raise fmp.FmpFailure("plan_unavailable")
        return _transport(endpoint, params, key)

    status, imported = fmp.enrich_mobile_fmp(tmp_path / "private.json", ["A", "B", "C", "D", "E"], SESSION,
                                           api_key="test-secret-only", refresh=True, now=NOW,
                                           transport=transport, sleep=lambda _: None)
    assert calls.count("income-statement") == 3
    assert calls.count("profile") == 5
    assert status["coverage"]["income"] == {"plan_unavailable": 3, "missing": 2}
    assert all(row["profile"]["status"] == "ready" for row in imported["rows"])


@pytest.mark.parametrize("code", ["authentication_failed", "rate_limited", "network_error"])
def test_provider_failures_halt_and_never_leak_details_or_retry_same_day(tmp_path, code):
    path = tmp_path / "private.json"
    calls = []

    def transport(*_):
        calls.append(1)
        raise fmp.FmpFailure(code)

    first, _ = fmp.enrich_mobile_fmp(path, ["AAA", "BBB"], SESSION, api_key="test-secret-only", refresh=True,
                                   now=NOW, transport=transport, sleep=lambda _: None)
    second, _ = fmp.enrich_mobile_fmp(path, ["AAA", "BBB"], SESSION, api_key="test-secret-only", refresh=True,
                                    now=NOW, transport=transport, sleep=lambda _: None)
    assert first["status"] == code and second["status"] == code
    assert len(calls) == 1
    assert "test-secret-only" not in path.read_text()
    assert first["usage"]["bytes30d"] == fmp._MAX_RESPONSE_BYTES


def test_unknown_exception_cannot_leak_secret_in_output_or_cache(tmp_path):
    def fail(*_):
        raise RuntimeError("https://example.test/?apikey=test-secret-only")

    path = tmp_path / "private.json"
    status, imported = fmp.enrich_mobile_fmp(path, ["AAA"], SESSION, api_key="test-secret-only", refresh=True,
                                           now=NOW, transport=fail, sleep=lambda _: None)
    assert status["status"] == "provider_error"
    assert "test-secret-only" not in path.read_text() + json.dumps(status) + json.dumps(imported)


def test_corrupt_ledger_fails_closed_without_resetting_allowance(tmp_path):
    path = tmp_path / "private.json"
    path.write_text("{oops")
    status, _ = fmp.enrich_mobile_fmp(path, ["AAA"], SESSION, api_key="test-secret-only", refresh=True,
                                   now=NOW, transport=lambda *_: pytest.fail("network"))
    assert status["status"] == "cache_unreadable"
    assert path.read_text() == "{oops"


def test_request_uses_secret_header_and_safe_error_code(monkeypatch):
    observed = []

    def denied(request, **_):
        observed.append(request)
        raise urllib.error.HTTPError(request.full_url, 403, "test-secret-only", {}, None)

    monkeypatch.setattr(fmp.urllib.request, "urlopen", denied)
    with pytest.raises(fmp.FmpFailure) as captured:
        fmp.request_fmp("profile", {"symbol": "AAA"}, "test-secret-only")
    assert captured.value.code == "plan_unavailable"
    assert str(captured.value) == "plan_unavailable"
    assert "test-secret-only" not in observed[0].full_url
    assert observed[0].get_header("Apikey") == "test-secret-only"


def test_no_calls_with_fresh_cache_and_future_timestamps_mark_stale(tmp_path):
    path = tmp_path / "private.json"
    fmp.enrich_mobile_fmp(path, ["AAA"], SESSION, api_key="test-secret-only", refresh=True,
                          now=NOW, transport=_transport, sleep=lambda _: None)
    status, imported = fmp.enrich_mobile_fmp(path, ["AAA"], SESSION, api_key="test-secret-only", refresh=True,
                                           now=NOW, transport=lambda *_: pytest.fail("network"))
    assert status["requestsThisRun"] == 0
    assert imported["rows"][0]["profile"]["status"] == "ready"
    _, old = fmp.enrich_mobile_fmp(path, ["AAA"], SESSION, now=NOW - timedelta(days=1))
    assert old["rows"][0]["profile"]["status"] == "stale"
