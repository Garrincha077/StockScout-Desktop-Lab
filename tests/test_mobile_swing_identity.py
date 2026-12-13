from __future__ import annotations

import copy
import hashlib
import json
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from stock_scout.config.schema import Settings
from stock_scout.data.market_store import MarketDataStore, market_store_path
from stock_scout.pipeline import mobile_swing


SESSION = date(2026, 10, 9)
NASDAQ = (
    "Symbol|Security Name|ETF|Test Issue\n"
    "NA|Nano Labs Ltd - Class A Ordinary Shares|N|N\n"
    "AAA|Example Inc - Common Stock|N|N\n"
    "File Creation Time: 10102026|||\n"
)
OTHER = (
    "ACT Symbol|Security Name|Exchange|ETF|Test Issue\n"
    "NAN|Nuveen New York Quality Municipal Income Fund Common Stock|N|N|N\n"
    "File Creation Time: 10102026||||\n"
)


def _registry():
    # The normal scanner parser has already changed NASDAQ NA into lowercase
    # nan; its registry uppercases both records onto the real NYSE NAN symbol.
    return SimpleNamespace(tickers=["AAA", "NAN", "nan"], records=[
        {"ticker": "NAN", "name": "Nano Labs Ltd - Class A Ordinary Shares", "exchange": "NASDAQ",
         "raw_source": "nasdaq_trader", "is_common_stock": True, "include_in_scan": True},
        {"ticker": "NAN", "name": "Nuveen New York Quality Municipal Income Fund Common Stock", "exchange": "NYSE",
         "raw_source": "nasdaq_trader", "is_common_stock": True, "include_in_scan": True},
        {"ticker": "AAA", "name": "Example Inc - Common Stock", "exchange": "NASDAQ",
         "raw_source": "nasdaq_trader", "is_common_stock": True, "include_in_scan": True},
    ])


@pytest.fixture
def official_sources(monkeypatch):
    calls = []

    def fetch(source):
        calls.append(source)
        return NASDAQ if source == mobile_swing.NASDAQ_LISTED_URL else OTHER

    monkeypatch.setattr(mobile_swing, "_fetch_text", fetch)
    return calls


def test_raw_na_token_recovery_preserves_scanner_scope_and_real_nan_identity(tmp_path, official_sources):
    registry = _registry()
    before = copy.deepcopy(vars(registry))
    payload = mobile_swing.capture_swing_universe(tmp_path, registry, SESSION)
    assert vars(registry) == before
    assert payload["scannerTickers"] == ["AAA", "NAN", "nan"]
    assert payload["tickers"] == ["AAA", "NAN", "NA"]
    assert payload["sourceCount"] == payload["count"] == 3
    assert payload["correctionCount"] == 1 and payload["invalidCount"] == 0
    assert len(official_sources) == 2
    nan, na = payload["rows"][1:]
    assert nan["name"].startswith("Nuveen") and nan["exchange"] == "NYSE"
    assert na["name"].startswith("Nano Labs") and na["exchange"] == "NASDAQ"
    assert nan["securityType"] == na["securityType"] == "common"
    correction = payload["symbolCorrections"][0]
    assert correction["scannerIndex"] == 2 and correction["scannerTicker"] == "nan"
    assert correction["ticker"] == "NA" and correction["verification"] == "unique_name_exchange_match"
    assert correction["source"] == mobile_swing.NASDAQ_LISTED_URL
    assert correction["sourceSha256"] == hashlib.sha256(NASDAQ.encode()).hexdigest()
    assert correction["verifiedAt"]
    assert mobile_swing._load_universe(tmp_path, SESSION) == payload


def test_unavailable_official_recovery_excludes_invalid_symbol_without_guessing_nan(tmp_path, monkeypatch):
    def unavailable(*_):
        raise OSError("fixture source unavailable")

    monkeypatch.setattr(mobile_swing, "_fetch_text", unavailable)
    payload = mobile_swing.capture_swing_universe(tmp_path, _registry(), SESSION)
    assert payload["scannerTickers"] == ["AAA", "NAN", "nan"]
    assert payload["tickers"] == ["AAA", "NAN"]
    assert payload["sourceCount"] == 3 and payload["count"] == 2
    assert payload["invalidCount"] == 1 and payload["symbolCorrections"] == []
    assert payload["invalidSymbols"] == [
        {"scannerIndex": 2, "scannerTicker": "nan", "reason": "official_identity_unavailable"}]
    assert payload["rows"][1]["name"] is None
    assert payload["rows"][1]["securityType"] == "unknown"
    assert payload["rows"][1]["identityStatus"] == "ambiguous_source_identity"
    assert len(payload["identityVerificationFailures"]) == 2
    assert mobile_swing._load_universe(tmp_path, SESSION) == payload


def test_ambiguous_name_exchange_match_cannot_recover_an_invalid_symbol(tmp_path, monkeypatch):
    repeated = NASDAQ.replace("AAA|", "NA2|Nano Labs Ltd - Class A Ordinary Shares|N|N\nAAA|")
    monkeypatch.setattr(mobile_swing, "_fetch_text", lambda source: repeated if source == mobile_swing.NASDAQ_LISTED_URL else OTHER)
    payload = mobile_swing.capture_swing_universe(tmp_path, _registry(), SESSION)
    assert payload["tickers"] == ["AAA", "NAN"]
    assert payload["invalidSymbols"][0]["reason"] == "official_identity_ambiguous"
    assert payload["rows"][1]["name"].startswith("Nuveen")


@pytest.mark.parametrize("missing_name", [float("nan"), "nan", "NaN", pd.NA])
def test_nan_metadata_is_null_and_never_serialized_as_nan(tmp_path, missing_name):
    registry = SimpleNamespace(tickers=["AAA"], records=[
        {"ticker": "AAA", "name": missing_name, "exchange": pd.NA,
         "raw_source": float("nan"), "is_common_stock": True}])
    payload = mobile_swing.capture_swing_universe(tmp_path, registry, SESSION)
    row = payload["rows"][0]
    assert row["name"] is None and row["exchange"] is None
    assert row["rawSource"] == row["metadataSource"] == "unknown"
    assert row["securityType"] == "unknown"
    assert json.loads((tmp_path / "swing-universe.json").read_text()) == payload


@pytest.mark.parametrize("change", ["source_count", "correction_index", "correction_target", "order"])
def test_loaded_universe_checks_valid_count_and_preserved_source_order(tmp_path, official_sources, change):
    payload = mobile_swing.capture_swing_universe(tmp_path, _registry(), SESSION)
    if change == "source_count":
        payload["sourceCount"] = 2
    elif change == "correction_index":
        payload["symbolCorrections"][0]["scannerIndex"] = 1
    elif change == "correction_target":
        payload["symbolCorrections"][0]["ticker"] = "BAD"
    else:
        payload["scannerTickers"] = list(reversed(payload["scannerTickers"]))
    (tmp_path / "swing-universe.json").write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="swing_universe"):
        mobile_swing._load_universe(tmp_path, SESSION)


def test_corrected_na_prices_are_fetched_independently_and_never_aliased_from_nan(tmp_path, official_sources):
    report = tmp_path / "reports" / SESSION.isoformat()
    mobile_swing.capture_swing_universe(report, _registry(), SESSION)
    sessions = mobile_swing.nyse_sessions(SESSION)

    def bars(close):
        return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1,
                             "close": close, "volume": 1_000_000}, index=sessions)

    settings = Settings(project_root=tmp_path)
    main = MarketDataStore(market_store_path(settings))
    try:
        for ticker in ("AAA", "NAN", "SPY", "QQQ"):
            main.upsert_ohlcv(ticker, bars(100), "fixture", adjusted=False)
    finally:
        main.close()
    before = market_store_path(settings).read_bytes()
    calls = []

    class Provider:
        def get_bulk_daily_ohlcv(self, tickers, start, end, adjusted=True):
            calls.append(list(tickers))
            assert adjusted is False
            return {"NA": bars(15)}

    artifact = mobile_swing.enrich_mobile_swing(settings, SESSION, report, provider=Provider())
    assert calls == [["NA"]]
    assert market_store_path(settings).read_bytes() == before
    rows = {row["ticker"]: row for row in artifact["rows"]}
    assert rows["NA"]["close"] == 15 and rows["NAN"]["close"] == 100
    assert rows["NA"]["name"].startswith("Nano Labs") and rows["NAN"]["name"].startswith("Nuveen")
    assert artifact["universe"]["sourceCount"] == 3
    assert artifact["universe"]["correctionCount"] == 1
    assert artifact["universe"]["invalidCount"] == 0
    assert artifact["universe"]["symbolCorrections"][0]["ticker"] == "NA"
