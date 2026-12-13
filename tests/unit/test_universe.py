from __future__ import annotations

import io
import json

from stock_scout.config.schema import UniverseConfig
from stock_scout.data.universe import (
    _looks_like_non_common_security,
    _looks_like_warrant_or_unit,
    _parse_nasdaq_listed,
    build_universe,
    load_smoke_universe,
)


SAMPLE_NASDAQ_LISTED = (
    "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
    "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\n"
    "MSFT|Microsoft Corporation - Common Stock|Q|N|N|100|N|N\n"
    "QQQ|Invesco QQQ Trust|Q|N|N|100|Y|N\n"
    "FAKE|Fake Corp Warrant|Q|N|N|100|N|N\n"
    "TEST|Test Issue|Q|Y|N|100|N|N\n"
    "File Creation Time: 2026-05-17 16:00\n"
)


def test_parse_nasdaq_listed_extracts_rows():
    syms = _parse_nasdaq_listed(SAMPLE_NASDAQ_LISTED)
    tickers = {s.ticker for s in syms}
    assert "AAPL" in tickers
    assert "MSFT" in tickers
    # ETF and test-issue rows should still be present (filtering happens later)
    assert "QQQ" in tickers
    # Footer is dropped
    assert not any(t.startswith("File Creation Time") for t in tickers)


def test_warrant_detection():
    w, u, r, p = _looks_like_warrant_or_unit("ACME WARRANT EXP 2027", "ACMEW")
    assert w is True
    assert u is False

    w, u, r, p = _looks_like_warrant_or_unit("ACME UNITS", "ACMEU")
    assert u is True

    w, u, r, p = _looks_like_warrant_or_unit("ACME 5% PREFERRED SHARES SERIES A", "ACMEPRA")
    assert p is True


def test_preferred_dollar_symbol_dropped():
    # The 31 fetch failures in the latest run were all "$" preferred symbols.
    for tk in ("AHL$D", "TRTN$A", "WRB$E", "NEE$N"):
        w, u, r, p = _looks_like_warrant_or_unit("Some Bank Pref", tk)
        assert p is True, tk


def test_legit_common_stock_not_dropped():
    """Regression: bare endswith('W'/'U'/'R'/'PR') + substring name matching
    used to drop real common stock. None of these may flag as junk."""
    cases = [
        ("Snowflake Inc. - Class A Common Stock", "SNOW"),   # ends 'W'
        ("Edwards Lifesciences Corporation Common Stock", "EW"),  # ends 'W'
        ("Arrow Electronics, Inc. Common Stock", "ARW"),     # ends 'W'
        ("Express, Inc. Common Stock", "EXPR"),              # ends 'PR'
        ("UnitedHealth Group Incorporated Common Stock", "UNH"),  # 'UNIT' substr
        ("Wright Medical Group Common Stock", "WMGI"),       # 'RIGHT' substr
        ("Marathon Petroleum Corporation Common Stock", "MPC"),
    ]
    for name, tk in cases:
        w, u, r, p = _looks_like_warrant_or_unit(name, tk)
        assert not (w or u or r or p), f"{tk} wrongly flagged: w={w} u={u} r={r} p={p}"


def test_ordinary_adr_depositary_shares_not_dropped():
    # NOK-style ordinary ADRs say "Depositary Shares" but are not preferreds.
    w, u, r, p = _looks_like_warrant_or_unit(
        "Nokia Corporation Sponsored American Depositary Shares",
        "NOK",
    )
    assert not (w or u or r or p)


def test_preferred_depositary_shares_still_dropped():
    w, u, r, p = _looks_like_warrant_or_unit(
        "Some Bank Depositary Shares Each Representing Preferred Stock Series A",
        "ABC",
    )
    assert p is True


def test_preference_shares_still_dropped():
    w, u, r, p = _looks_like_warrant_or_unit(
        "Liberty Latin America Ltd. - Preference Shares",
        "LILPV",
    )
    assert p is True


def test_debt_and_when_issued_symbols_are_non_common():
    assert _looks_like_non_common_security("MidCap Financial Investment Corporation - 8.00% Notes due 2028")
    assert _looks_like_non_common_security("Enviri Corporation Common Stock When-Issued")
    assert _looks_like_non_common_security("Liberty Latin America Ltd - Class A Common Stock Ex-Distribution When Issued")
    assert not _looks_like_non_common_security("Apple Inc. - Common Stock")
    assert not _looks_like_non_common_security("Nokia Corporation Sponsored American Depositary Shares")


def test_load_smoke_universe(tmp_path):
    p = tmp_path / "smoke.json"
    p.write_text(json.dumps({"tickers": ["AAPL", "msft", "GOOGL"]}), encoding="utf-8")
    tickers = load_smoke_universe(p)
    assert tickers == ["AAPL", "GOOGL", "MSFT"]


def test_build_universe_falls_back_to_latest_file_when_network_fails(tmp_path, monkeypatch):
    latest = tmp_path / "data" / "universe" / "latest.txt"
    latest.parent.mkdir(parents=True)
    latest.write_text("MSFT\nAAPL\nAAPL\n", encoding="utf-8")

    def fail_fetch(_url: str, timeout: int = 30) -> str:
        raise RuntimeError("offline")

    monkeypatch.setattr("stock_scout.data.universe._fetch_text", fail_fetch)

    tickers, stats = build_universe(UniverseConfig(), tmp_path)

    assert tickers == ["AAPL", "MSFT"]
    assert stats.after_filter == 2
