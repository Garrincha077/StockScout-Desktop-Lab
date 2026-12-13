from __future__ import annotations

import json

from stock_scout.data.base import CompanyProfile
from stock_scout.data.ipo_cache import (
    build_ipo_index,
    load_ipo_cache,
    resolve_ipos,
    seed_ipo_cache,
)


class _FakeProfileProvider:
    """Returns a fixed ipo_date per ticker; None for unknown ones."""

    def __init__(self, dates: dict[str, str | None]):
        self.dates = dates
        self.calls: list[str] = []

    def get_company_profile(self, ticker: str) -> CompanyProfile:
        self.calls.append(ticker)
        return CompanyProfile(ticker=ticker, ipo_date=self.dates.get(ticker))


def _write_seed(tmp_path) -> str:
    p = tmp_path / "ipo_seed.json"
    p.write_text(json.dumps({"_comment": "x", "2020": ["ABNB", "SNOW"], "2021": ["RIVN"]}), encoding="utf-8")
    return str(p)


def test_seed_then_index(tmp_path):
    cache = tmp_path / "ipo_cache.parquet"
    seed = _write_seed(tmp_path)
    assert seed_ipo_cache(cache, seed) == 3
    # Idempotent: re-seeding adds nothing.
    assert seed_ipo_cache(cache, seed) == 0
    index = build_ipo_index(cache)
    assert index["2020"] == ["ABNB", "SNOW"]
    assert index["2021"] == ["RIVN"]


def test_resolve_upgrades_seed_and_caps(tmp_path):
    cache = tmp_path / "ipo_cache.parquet"
    seed = _write_seed(tmp_path)
    seed_ipo_cache(cache, seed)
    prov = _FakeProfileProvider({"ABNB": "2020-12-10", "SNOW": "2020-09-16", "RIVN": "2021-11-10", "NEWT": "2023-04-01"})
    # Cap at 2 → only two of the seed/unknown tickers resolved this run.
    n = resolve_ipos(cache, ["ABNB", "SNOW", "RIVN", "NEWT"], prov, max_new=2)
    assert n == 2
    assert len(prov.calls) == 2
    # Finish the rest on a second pass.
    resolve_ipos(cache, ["ABNB", "SNOW", "RIVN", "NEWT"], prov, max_new=10)
    df = load_ipo_cache(cache)
    abnb = df[df["ticker"] == "ABNB"].iloc[0]
    assert abnb["ipo_date"] == "2020-12-10" and abnb["source"] == "yfinance"
    # NEWT (not in seed) is added with its resolved date.
    assert "NEWT" in set(df["ticker"]) and int(df[df["ticker"] == "NEWT"].iloc[0]["ipo_year"]) == 2023


def test_unresolved_marked_and_universe_filter(tmp_path):
    cache = tmp_path / "ipo_cache.parquet"
    prov = _FakeProfileProvider({"GOOD": "2022-06-01", "BAD": None})
    resolve_ipos(cache, ["GOOD", "BAD"], prov, max_new=10)
    df = load_ipo_cache(cache)
    assert df[df["ticker"] == "BAD"].iloc[0]["source"] == "unresolved"
    # Universe filter keeps only requested tickers; BAD has no year so is excluded.
    index = build_ipo_index(cache, universe=["GOOD", "BAD"])
    assert index == {"2022": ["GOOD"]}
