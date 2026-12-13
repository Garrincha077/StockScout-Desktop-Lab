from __future__ import annotations

import pytest

from stock_scout.data.etf_classify import classify_etf_name, is_scannable_etf_kind

# Real names from the NASDAQ Trader registry. The "Ultra" pairs are the whole
# reason this module exists, so they are pinned explicitly.
LEVERED = [
    "ProShares UltraPro QQQ",                             # TQQQ
    "ProShares UltraPro Short QQQ",                       # SQQQ
    "UltraPro Short Dow30",                               # SDOW, no issuer prefix
    "ProShares UltraPro S&P 500",                         # UPRO
    "ProShares Ultra Bloomberg Crude Oil",                # UCO
    "ProShares Ultra VIX Short Term Futures ETF",         # UVXY, volatility AND levered
    "Direxion Daily Semiconductor Bull 3X ETF",           # SOXL
    "Direxion Small Cap Bull 3X ETF",                     # TNA
    "GraniteShares 2x Long BULL Daily ETF",
    "Leverage Shares 2X Long AAL Daily ETF",
    "Tradr 2X Long AAOI Daily ETF",
    "Defiance Leveraged Long + Income MSTR ETF",          # MST, "Leveraged" spelled out
]

INVERSE = [
    "ProShares UltraShort S&P500",                        # SDS
    "ProShares UltraShort Lehman 20  Year Treasury",      # TBT — levered despite "Treasury"
    "Direxion Daily Semiconductor Bear 3X ETF",           # SOXS
    "Direxion Small Cap Bear 3X ETF",                     # TZA
    "T-Rex 2X Inverse Bitcoin Daily Target ETF",
    "MicroSectors FANG & Innovation -3x Inverse Leveraged ETN",
]

PLAIN = [
    "State Street SPDR S&P 500 ETF Trust",                # SPY
    "Invesco QQQ Trust, Series 1",                        # QQQ
    "iShares Russell 2000 Index Fund",                    # IWM
    "Vanguard Total Stock Market ETF",                    # VTI
    "State Street Technology Select Sector SPDR ETF",     # XLK
    "iShares 20+ Year Treasury Bond ETF",                 # TLT
    "iShares iBoxx $ High Yield Corporate Bond ETF",      # HYG
    "VanEck Semiconductor ETF",                           # SMH
    "ARK Innovation ETF",                                 # ARKK
    "Invesco BulletShares 2036 Corporate Bond ETF",       # "Bull" is a substring only
]

# Non-ProShares "ultra short" means bond maturity, not leverage. These were the
# false positives that a naive \bshort\b or \bultra\b rule produced.
DURATION_NOT_LEVERAGE = [
    "CrossingBridge Ultra-Short Duration ETF",            # CUSD
    "Putnam ESG Ultra Short ETF",                         # PULT, no bond-context word at all
    "abrdn Ultra Short Municipal Income Active ETF",      # AMUN
    "Vanguard Ultra-Short Bond ETF",                      # VUSB
    "Angel Oak UltraShort Income ETF",                    # UYLD, one word
    "Dimensional Ultrashort Fixed Income ETF",            # DUSB
    "F/m Ultrashort Tax-Free Municipal ETF",              # ZMUN
    "DoubleLine Ultrashort Income ETF",                   # DLUX
    "Stoneport Advisors Commodity Long Short ETF",        # SCLS, a strategy
    "Militia Long/Short Equity ETF",
    "Fidelity Short-Term Bond ETF",
]


@pytest.mark.parametrize("name", LEVERED)
def test_leveraged_names_are_excluded(name):
    assert classify_etf_name(name) == "leveraged"
    assert not is_scannable_etf_kind(classify_etf_name(name))


@pytest.mark.parametrize("name", INVERSE)
def test_inverse_names_are_excluded(name):
    assert classify_etf_name(name) == "inverse"
    assert not is_scannable_etf_kind(classify_etf_name(name))


@pytest.mark.parametrize("name", PLAIN)
def test_ordinary_funds_stay_plain(name):
    assert classify_etf_name(name) == "plain"
    assert is_scannable_etf_kind(classify_etf_name(name))


@pytest.mark.parametrize("name", DURATION_NOT_LEVERAGE)
def test_ultra_short_duration_is_not_leverage(name):
    assert classify_etf_name(name) == "plain"


def test_volatility_products_get_their_own_kind():
    """Unleveraged but roll-decaying: not ordinary holdings, not leveraged either."""
    assert classify_etf_name("VIX Short-Term Futures ETF") == "volatility"
    assert not is_scannable_etf_kind("volatility")


def test_leverage_wins_over_volatility():
    assert classify_etf_name("ProShares Ultra VIX Short Term Futures ETF") == "leveraged"


def test_missing_name_is_unknown_not_plain():
    """A ticker present only in the archive must not be assumed ordinary."""
    for value in (None, "", "   "):
        assert classify_etf_name(value) == "unknown"
    assert not is_scannable_etf_kind("unknown")
