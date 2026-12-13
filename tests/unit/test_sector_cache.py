from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from stock_scout.data.sector_cache import (
    STALE_AFTER_DAYS,
    SectorEntry,
    load_sector_cache,
    rebuild_sector_cache,
)


class _FakeFMP:
    def __init__(self, df: pd.DataFrame):
        self._df = df

    def get_bulk_sectors(self) -> pd.DataFrame:
        return self._df


def _df(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_load_missing_returns_empty(tmp_path: Path):
    assert load_sector_cache(tmp_path / "nope.parquet") == {}


def test_rebuild_writes_parquet_and_returns_data(tmp_path: Path):
    fake = _FakeFMP(_df([
        {"ticker": "aapl", "sector": "Technology", "industry": "Consumer Electronics"},
        {"ticker": "XOM", "sector": "Energy", "industry": "Oil & Gas"},
    ]))
    out = tmp_path / "sectors.parquet"
    df = rebuild_sector_cache(fake, out)
    assert not df.empty
    assert out.exists()
    loaded = load_sector_cache(out)
    assert set(loaded.keys()) == {"AAPL", "XOM"}
    assert loaded["AAPL"].sector == "Technology"
    assert loaded["XOM"].industry == "Oil & Gas"


def test_rebuild_empty_returns_empty_and_skips_write(tmp_path: Path):
    fake = _FakeFMP(pd.DataFrame())
    out = tmp_path / "sectors.parquet"
    df = rebuild_sector_cache(fake, out)
    assert df.empty
    assert not out.exists()


def test_stale_fmp_cache_treated_as_missing(tmp_path: Path):
    # Only the weekly FMP bulk cache expires (forces a re-pull).
    stale_ts = (datetime.now(timezone.utc) - timedelta(days=STALE_AFTER_DAYS + 1)).isoformat()
    df = pd.DataFrame([
        {"ticker": "AAPL", "sector": "Technology", "industry": "X", "evaluated_at": stale_ts, "source": "fmp"},
    ])
    out = tmp_path / "sectors.parquet"
    df.to_parquet(out, index=False)
    assert load_sector_cache(out) == {}


def test_stale_profile_cache_does_not_expire(tmp_path: Path):
    # A profile-built (or legacy source-less) cache is self-maintaining and
    # near-static, so it must NOT expire — otherwise Groups would empty out 14
    # days after the last refresh.
    stale_ts = (datetime.now(timezone.utc) - timedelta(days=STALE_AFTER_DAYS + 10)).isoformat()
    df = pd.DataFrame([
        {"ticker": "XOM", "sector": "Energy", "industry": "Oil & Gas", "evaluated_at": stale_ts, "source": "profiles"},
    ])
    out = tmp_path / "sectors.parquet"
    df.to_parquet(out, index=False)
    loaded = load_sector_cache(out)
    assert loaded["XOM"].sector == "Energy"


def test_fresh_cache_loads_fine(tmp_path: Path):
    fresh_ts = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    df = pd.DataFrame([
        {"ticker": "AAPL", "sector": "Technology", "industry": "Consumer Electronics", "evaluated_at": fresh_ts},
    ])
    out = tmp_path / "sectors.parquet"
    df.to_parquet(out, index=False)
    loaded = load_sector_cache(out)
    assert loaded["AAPL"] == SectorEntry(sector="Technology", industry="Consumer Electronics")


def test_missing_sector_field_returns_none(tmp_path: Path):
    fresh_ts = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    df = pd.DataFrame([
        {"ticker": "AAPL", "sector": None, "industry": None, "evaluated_at": fresh_ts},
    ])
    out = tmp_path / "sectors.parquet"
    df.to_parquet(out, index=False)
    loaded = load_sector_cache(out)
    assert loaded["AAPL"].sector is None
    assert loaded["AAPL"].industry is None
