from __future__ import annotations

from datetime import date

import pandas as pd

from stock_scout.data.cache import ParquetCache
from stock_scout.pipeline.orchestrator import _needs_backfill_refetch


def test_needs_backfill_refetch_logic():
    start = date(2016, 5, 29)
    # Cache already reaches (close to) the requested start -> no refetch.
    assert _needs_backfill_refetch(date(2016, 6, 1), start, "") is False
    # Short cache, never attempted this far back -> refetch (one time).
    assert _needs_backfill_refetch(date(2021, 1, 4), start, "") is True


def test_needs_backfill_refetch_post_ipo_skips():
    start = date(2016, 5, 29)
    # Already tried from 2016 (or earlier); provider only has 2021 -> don't retry.
    assert _needs_backfill_refetch(date(2021, 1, 4), start, "2016-05-29") is False
    assert _needs_backfill_refetch(date(2021, 1, 4), start, "2015-01-01") is False
    # Now asking earlier than we ever tried -> attempt again.
    assert _needs_backfill_refetch(date(2021, 1, 4), start, "2020-01-01") is True
    # Malformed prior floor is ignored (treated as "unknown").
    assert _needs_backfill_refetch(date(2021, 1, 4), start, "not-a-date") is True


def _df(start: str, periods: int) -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=periods)
    return pd.DataFrame(
        {
            "open": [10.0] * periods,
            "high": [10.5] * periods,
            "low": [9.5] * periods,
            "close": [10.0] * periods,
            "volume": [1_000_000] * periods,
        },
        index=idx,
    )


def test_requested_start_persists_through_write_and_merge(tmp_path):
    cache = ParquetCache(tmp_path)
    cache.write(_df("2021-01-04", 60), "yfinance", "RIVN", "daily", requested_start="2016-05-29")
    meta = cache.read_metadata("yfinance", "RIVN", "daily")
    assert meta is not None and meta.requested_start == "2016-05-29"

    # An incremental merge must NOT reset the recorded backfill floor.
    cache.merge_append(_df("2021-03-31", 20), "yfinance", "RIVN", "daily")
    meta2 = cache.read_metadata("yfinance", "RIVN", "daily")
    assert meta2 is not None and meta2.requested_start == "2016-05-29"
    assert meta2.rows > 60


def test_merge_append_noop_skips_rewrite(tmp_path):
    cache = ParquetCache(tmp_path)
    cache.write(_df("2021-01-04", 40), "yfinance", "AAA", "daily", requested_start="2016-01-01")
    path = cache.path("yfinance", "AAA", "daily")
    mtime_before = path.stat().st_mtime_ns

    # Re-merging the identical bars must not rewrite the file (no-op guard).
    cache.merge_append(_df("2021-01-04", 40), "yfinance", "AAA", "daily")
    assert path.stat().st_mtime_ns == mtime_before

    # An empty merge is likewise a no-op and preserves metadata.
    import pandas as pd

    cache.merge_append(pd.DataFrame(), "yfinance", "AAA", "daily")
    assert path.stat().st_mtime_ns == mtime_before
    meta = cache.read_metadata("yfinance", "AAA", "daily")
    assert meta is not None and meta.requested_start == "2016-01-01" and meta.rows == 40

    # A real new bar still triggers a write.
    cache.merge_append(_df("2021-03-08", 5), "yfinance", "AAA", "daily")
    assert path.stat().st_mtime_ns != mtime_before
