from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from stock_scout.config.schema import Settings
from stock_scout.cli import _local_eligible_scan_universe
from stock_scout.data import marketdata
from stock_scout.data.market_store import MarketDataStore
from stock_scout.pipeline import orchestrator as orchestrator_module
from stock_scout.pipeline.orchestrator import PipelineRunner


def _frame(start: str, n: int) -> pd.DataFrame:
    idx = pd.bdate_range(start=start, periods=n)
    return pd.DataFrame(
        {
            "open": np.linspace(10, 20, n),
            "high": np.linspace(11, 21, n),
            "low": np.linspace(9, 19, n),
            "close": np.linspace(10.5, 20.5, n),
            "volume": np.full(n, 500_000),
        },
        index=idx,
    )


def _frame_ending(end: date, n: int) -> pd.DataFrame:
    idx = pd.bdate_range(end=pd.Timestamp(end), periods=n)
    return pd.DataFrame(
        {
            "open": np.linspace(10, 20, n),
            "high": np.linspace(11, 21, n),
            "low": np.linspace(9, 19, n),
            "close": np.linspace(10.5, 20.5, n),
            "volume": np.full(n, 500_000),
        },
        index=idx,
    )


def test_market_store_upsert_deduplicates_by_ticker_date(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        first = _frame("2024-01-02", 5)
        second = first.copy()
        second.loc[second.index[-1], "close"] = 99.0

        assert store.upsert_ohlcv("aaa", first, "test") == 5
        assert store.upsert_ohlcv("AAA", second, "test") == 5

        out = store.read_ohlcv("AAA")
        assert len(out) == 5
        assert float(out["close"].iloc[-1]) == 99.0
    finally:
        store.close()


def test_init_schema_removes_legacy_feature_snapshot_index(tmp_path):
    """Feature snapshots are delete/insert writes on every scan, not an index target."""
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store._conn.execute(
            "CREATE INDEX feature_daily_ticker_date_idx ON feature_daily (ticker, date)"
        )

        store.init_schema()

        indexes = store._conn.execute(
            "SELECT index_name FROM duckdb_indexes() WHERE table_name = 'feature_daily'"
        ).fetchall()
        assert indexes == []
    finally:
        store.close()


def test_latest_bar_dates_matches_per_ticker_lookup(tmp_path):
    """The grouped query replaced a per-ticker loop; it must answer identically."""
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 5), "test")
        store.upsert_ohlcv("BBB", _frame("2024-02-01", 9), "test")
        store.upsert_ohlcv("CCC", _frame("2023-06-01", 3), "test")

        grouped = store.latest_bar_dates()
        assert grouped == {t: store.latest_bar_date(t) for t in ("AAA", "BBB", "CCC")}

        # Explicit subset, and case/whitespace normalized like latest_bar_date.
        assert store.latest_bar_dates([" aaa ", "BBB"]) == {
            "AAA": store.latest_bar_date("AAA"),
            "BBB": store.latest_bar_date("BBB"),
        }
        # A ticker with no bars is absent, mirroring latest_bar_date -> None.
        assert store.latest_bar_date("ZZZ") is None
        assert "ZZZ" not in store.latest_bar_dates(["ZZZ"])
        assert store.latest_bar_dates([]) == {}
    finally:
        store.close()


def test_read_ohlcv_bulk_matches_per_ticker_reads(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 30), "test")
        store.upsert_ohlcv("BBB", _frame("2024-01-02", 12), "test")

        bulk = store.read_ohlcv_bulk(["AAA", "BBB", "ZZZ"])
        assert set(bulk) == {"AAA", "BBB"}  # empty tickers omitted
        for ticker in ("AAA", "BBB"):
            pd.testing.assert_frame_equal(bulk[ticker], store.read_ohlcv(ticker))

        # Date bounds and chunking must not change the result.
        start, end = date(2024, 1, 10), date(2024, 1, 20)
        windowed = store.read_ohlcv_bulk(["AAA", "BBB"], start, end, chunk_size=1)
        for ticker in ("AAA", "BBB"):
            pd.testing.assert_frame_equal(
                windowed[ticker], store.read_ohlcv(ticker, start, end)
            )
        assert store.read_ohlcv_bulk([]) == {}
    finally:
        store.close()


def test_liquidity_metrics_matches_manual_computation(tmp_path):
    """Guards the SQL rewrite of compute_liquidity_snapshots' per-ticker loop."""
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 80), "test")
        store.upsert_ohlcv("BBB", _frame("2024-01-02", 20), "test")

        metrics = store.liquidity_metrics(["AAA", "BBB", "ZZZ"], lookback_bars=60)
        assert "ZZZ" not in metrics

        for ticker, expected_bars in (("AAA", 60), ("BBB", 20)):
            df = store.read_ohlcv(ticker, limit=60)
            tail = df.tail(50)
            m = metrics[ticker]
            # bars_available stays capped at lookback_bars, as the old loop did
            assert m["bars_available"] == expected_bars
            assert m["last_close"] == float(df["close"].iloc[-1])
            # approx: DuckDB and pandas sum in different orders, so the averages
            # differ in the last float bits.
            assert m["avg_volume_50d"] == pytest.approx(float(tail["volume"].mean()))
            assert m["avg_dollar_volume_50d"] == pytest.approx(
                float((tail["close"] * tail["volume"]).mean())
            )
    finally:
        store.close()


def test_basis_conflicts_detects_a_spliced_ticker(tmp_path):
    """Mixing split-only and dividend-adjusted bars fabricates a breakout."""
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_ohlcv("CLEAN", _frame("2024-01-02", 10), "stooq", adjusted=False)
        store.upsert_ohlcv("MIXED", _frame("2024-01-02", 10), "stooq", adjusted=False)
        store.upsert_ohlcv("MIXED", _frame("2024-03-01", 10), "yfinance", adjusted=True)

        assert store.basis_conflicts() == [("MIXED", 2)]
        assert store.basis_summary() == {"split_only": 20, "split_div": 10}
    finally:
        store.close()


def test_readiness_hard_fails_on_mixed_price_basis(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        as_of = date(2024, 1, 31)
        store.upsert_ohlcv("MIXED", _frame_ending(as_of, 300), "stooq", adjusted=False)
        store.upsert_ohlcv("MIXED", _frame_ending(as_of, 5), "yfinance", adjusted=True)
        store.write_liquidity_snapshot(
            [{
                "ticker": "MIXED", "last_close": 20.5, "avg_volume_50d": 500_000,
                "avg_dollar_volume_50d": 10_000_000, "bars_available": 300, "eligible": True,
            }],
            as_of,
        )
        summary = store.readiness_summary(
            latest_expected=as_of, max_lag_days=5, min_eligible_tickers=1,
            benchmark_tickers=(),
        )
        assert summary["ready"] is False
        assert "mixed_price_basis:1" in summary["hard_failures"]
        assert summary["basis_conflict_sample"] == ["MIXED"]
    finally:
        store.close()


def test_price_basis_setting_drives_what_fetches_write(tmp_path):
    """The nightly delta must not reintroduce the seam the rebuild removed."""
    from stock_scout.data.marketdata import _is_adjusted

    split_only = Settings(project_root=tmp_path)
    split_only.marketdata.price_basis = "split_only"
    assert _is_adjusted(split_only) is False

    split_div = Settings(project_root=tmp_path)
    split_div.marketdata.price_basis = "split_div"
    assert _is_adjusted(split_div) is True

    # Default must be the archive's basis, so a fresh config cannot splice.
    assert Settings(project_root=tmp_path).marketdata.price_basis == "split_only"


def test_yfinance_bulk_passes_the_requested_basis(monkeypatch):
    """auto_adjust=True was hardcoded, which would write dividend-adjusted bars."""
    from stock_scout.data.providers import yfinance_provider as yp

    seen: dict[str, object] = {}

    class FakeYF:
        @staticmethod
        def download(**kwargs):
            seen.update(kwargs)
            return pd.DataFrame()

    provider = yp.YFinanceDataProvider.__new__(yp.YFinanceDataProvider)
    provider._yf = FakeYF()
    provider._session = None
    provider.cfg = SimpleNamespace(bulk_threads=2)
    provider._pause = SimpleNamespace(wait_if_paused=lambda: None, note_success=lambda: None)
    provider._bucket = SimpleNamespace(acquire=lambda: None)

    provider._download_bulk(["AAA"], date(2024, 1, 1), date(2024, 2, 1), "1d", adjusted=False)
    assert seen["auto_adjust"] is False

    provider._download_bulk(["AAA"], date(2024, 1, 1), date(2024, 2, 1), "1d", adjusted=True)
    assert seen["auto_adjust"] is True


def test_market_store_keeps_write_heavy_ohlcv_table_unindexed(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        indexes = {
            row[0]
            for row in store._conn.execute(
                "SELECT index_name FROM duckdb_indexes()"
            ).fetchall()
        }
        assert "ohlcv_daily_ticker_date_idx" not in indexes
    finally:
        store.close()


def test_missing_ranges_respects_ipo_short_history(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_ipo_dates([{"ticker": "IPO", "ipo_date": "2024-01-05", "source": "test"}])
        store.upsert_ohlcv("IPO", _frame("2024-01-05", 2), "test")

        missing = store.missing_ranges("IPO", date(2024, 1, 1), date(2024, 1, 10))

        assert missing[0].start >= date(2024, 1, 5)
    finally:
        store.close()


def test_liquidity_snapshot_and_health_summary(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        store.upsert_security_registry(
            [
                {
                    "ticker": "AAA",
                    "name": "AAA Inc",
                    "exchange": "NASDAQ",
                    "is_common_stock": True,
                    "include_in_scan": True,
                }
            ]
        )
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 60), "test")
        store.write_liquidity_snapshot(
            [
                {
                    "ticker": "AAA",
                    "last_close": 20.5,
                    "avg_volume_50d": 500_000,
                    "avg_dollar_volume_50d": 10_000_000,
                    "bars_available": 60,
                    "eligible": True,
                }
            ],
            date(2024, 3, 29),
        )
        store.mark_sync_state("test", "AAA", "daily", status="ok", end=date(2024, 3, 29))

        assert store.scan_universe_tickers() == ["AAA"]
        assert store.scan_universe_tickers(eligible_only=True) == ["AAA"]
        health = store.health_summary(coverage_years=1, latest_expected=date(2024, 3, 29))
        assert health["ohlcv_tickers"] == 1
        assert health["eligible_tickers"] == 1
        assert health["failed_sync"] == 0
    finally:
        store.close()


def test_liquidity_snapshot_replaces_same_day_snapshot(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        as_of = date(2024, 3, 29)
        store.write_liquidity_snapshot(
            [
                {"ticker": "AAA", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 60, "eligible": True},
                {"ticker": "BBB", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 60, "eligible": True},
            ],
            as_of,
        )
        store.write_liquidity_snapshot(
            [
                {"ticker": "AAA", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 60, "eligible": True},
            ],
            as_of,
        )

        latest = store.latest_liquidity_snapshot()

        assert latest["ticker"].tolist() == ["AAA"]
    finally:
        store.close()


def test_health_distinguishes_provider_failures_from_actionable_failures(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        expected = date(2024, 3, 29)
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
            ]
        )
        current = pd.DataFrame(
            {
                "open": [10.0],
                "high": [11.0],
                "low": [9.0],
                "close": [10.5],
                "volume": [500_000],
            },
            index=pd.to_datetime([expected]),
        )
        store.upsert_ohlcv("AAA", current, "test")
        store.mark_sync_state("yfinance", "AAA", "daily", status="failed", end=expected, error="old miss")
        store.mark_sync_state("yfinance", "BBB", "daily", status="failed", end=expected, error="no data")

        health = store.health_summary(coverage_years=1, latest_expected=expected, details=True)

        assert health["failed_provider_events"] == 2
        assert health["failed_provider_tickers"] == 2
        assert health["failed_sync"] == 1
        assert health["scan_without_ohlcv_tickers"] == 1
        assert health["details"]["failed_no_ohlcv"][0]["ticker"] == "BBB"
    finally:
        store.close()


def test_expected_coverage_respects_ipo_date(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        expected = date(2024, 3, 29)
        store.upsert_ipo_dates([{"ticker": "IPO", "ipo_date": "2024-03-01", "source": "test"}])
        df = pd.DataFrame(
            {
                "open": [10.0, 20.0],
                "high": [11.0, 21.0],
                "low": [9.0, 19.0],
                "close": [10.5, 20.5],
                "volume": [500_000, 500_000],
            },
            index=pd.to_datetime(["2024-03-01", expected]),
        )
        store.upsert_ohlcv("IPO", df, "test")

        health = store.health_summary(coverage_years=10, latest_expected=expected)

        assert health["tickers_with_full_coverage"] == 0
        assert health["tickers_with_expected_coverage"] == 1
    finally:
        store.close()


def test_repair_targets_find_missing_latest_and_eligible_gaps(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        expected = date(2024, 1, 5)
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "CCC", "name": "CCC Inc", "is_common_stock": True, "include_in_scan": True},
            ]
        )
        store.upsert_ohlcv("BBB", _frame("2024-01-02", 2), "test")
        store.upsert_ipo_dates([{"ticker": "CCC", "ipo_date": "2024-01-02", "source": "test"}])
        gap = _frame("2024-01-02", 4).drop(pd.Timestamp("2024-01-03"))
        store.upsert_ohlcv("CCC", gap, "test")
        store.write_liquidity_snapshot(
            [
                {"ticker": "CCC", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 3, "eligible": True},
            ],
            expected,
        )

        no_ohlcv = store.repair_targets(mode="no-ohlcv", latest_expected=expected)
        stale = store.repair_targets(mode="missing-latest", latest_expected=expected)
        gaps = store.repair_targets(mode="eligible-gaps", scope="eligible", latest_expected=expected)

        assert [t.ticker for t in no_ohlcv] == ["AAA"]
        assert [t.ticker for t in stale] == ["BBB"]
        assert [(t.ticker, t.start) for t in gaps] == [("CCC", date(2024, 1, 3))]
    finally:
        store.close()


def test_repair_targets_do_not_fetch_before_coverage_floor(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        expected = date(2024, 1, 5)
        store.upsert_security_registry(
            [{"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True}]
        )
        store.upsert_ipo_dates([{"ticker": "AAA", "ipo_date": "1999-11-18", "source": "test"}])

        targets = store.repair_targets(mode="no-ohlcv", coverage_years=1, latest_expected=expected)

        assert len(targets) == 1
        assert targets[0].start == date(2023, 1, 5)
    finally:
        store.close()


def test_repair_marketdata_uses_provider_chain(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    expected = marketdata.last_trading_day()
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [{"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True}]
        )
        store.upsert_ipo_dates([{"ticker": "AAA", "ipo_date": expected, "source": "test"}])
    finally:
        store.close()

    class EmptyProvider:
        name = "empty"

        def get_daily_ohlcv(self, *_args, **_kwargs):
            return pd.DataFrame()

    class GoodProvider:
        name = "good"

        def get_daily_ohlcv(self, _ticker, start, end, adjusted=True):
            idx = pd.bdate_range(start=start, end=end)
            return pd.DataFrame(
                {
                    "open": np.full(len(idx), 10.0),
                    "high": np.full(len(idx), 11.0),
                    "low": np.full(len(idx), 9.0),
                    "close": np.full(len(idx), 10.5),
                    "volume": np.full(len(idx), 500_000),
                },
                index=idx,
            )

    monkeypatch.setattr(marketdata, "_provider_chain", lambda *_args, **_kwargs: [EmptyProvider(), GoodProvider()])

    result = marketdata.repair_marketdata(settings, mode="no-ohlcv", limit=5, sleep_seconds=0)

    assert result.attempted == 1
    assert result.repaired_tickers == 1
    assert result.provider_counts == {"good": 1}
    store = MarketDataStore.from_settings(settings)
    try:
        health = store.health_summary(latest_expected=expected)
        assert health["failed_provider_events"] == 1
        assert health["failed_sync"] == 0
    finally:
        store.close()


def test_local_eligible_scan_universe_reads_liquidity_snapshot(tmp_path):
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
            ]
        )
        store.write_liquidity_snapshot(
            [
                {"ticker": "AAA", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 260, "eligible": True},
                {"ticker": "BBB", "last_close": 2.5, "avg_volume_50d": 50_000, "avg_dollar_volume_50d": 125_000, "bars_available": 260, "eligible": False},
            ],
            date(2024, 3, 29),
        )
    finally:
        store.close()

    assert _local_eligible_scan_universe(settings) == ["AAA"]


def test_health_full_coverage_tolerates_calendar_edge(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        df = pd.DataFrame(
            {
                "open": [10.0, 20.0],
                "high": [11.0, 21.0],
                "low": [9.0, 19.0],
                "close": [10.5, 20.5],
                "volume": [500_000, 500_000],
            },
            index=pd.to_datetime(["2016-06-01", "2026-05-29"]),
        )
        store.upsert_ohlcv("AAA", df, "test")

        health = store.health_summary(coverage_years=10, latest_expected=date(2026, 5, 29))

        assert health["tickers_with_full_coverage"] == 1
    finally:
        store.close()


def test_health_coverage_uses_latest_local_bar_when_update_pending(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        df = pd.DataFrame(
            {
                "open": [10.0, 20.0],
                "high": [11.0, 21.0],
                "low": [9.0, 19.0],
                "close": [10.5, 20.5],
                "volume": [500_000, 500_000],
            },
            index=pd.to_datetime(["2016-06-01", "2026-05-29"]),
        )
        store.upsert_ohlcv("AAA", df, "test")
        store.mark_sync_state("test", "AAA", "daily", status="failed", end=date(2026, 6, 1), error="pending")

        health = store.health_summary(coverage_years=10, latest_expected=date(2026, 6, 1))

        assert health["tickers_with_full_coverage"] == 1
        assert health["missing_latest_tickers"] == 1
        assert health["failed_sync"] == 0
    finally:
        store.close()


def test_pipeline_fetch_prefers_local_store_when_available(tmp_path):
    settings = Settings(project_root=tmp_path)
    settings.marketdata.scan_provider_fallback = False
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 260), "test")
    finally:
        store.close()

    runner = PipelineRunner(settings)
    try:
        daily, weekly, provider_used, source = runner._fetch_with_fallback(
            "AAA", date(2024, 1, 2), date(2024, 12, 31)
        )
    finally:
        if runner.market_store is not None:
            runner.market_store.close()

    assert source == "local"
    assert provider_used == "local"
    assert len(daily) == 260
    assert not weekly.empty


def test_local_data_only_run_skips_provider_side_effects(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    settings.marketdata.scan_provider_fallback = False
    settings.fetch.sector_enrich_from_profiles = True
    end = marketdata.last_trading_day()
    store = MarketDataStore.from_settings(settings)
    try:
        frame = _frame_ending(end, 320)
        store.upsert_ohlcv("SPY", frame, "test")
        store.upsert_ohlcv("QQQ", frame, "test")
    finally:
        store.close()

    runner = PipelineRunner(settings)

    def fail_bulk(*_args, **_kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("bulk pre-warm should not run in local-data-only mode")

    def fail_external(*_args, **_kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("external market-stress fetch should not run in local-data-only mode")

    monkeypatch.setattr(runner, "_bulk_prewarm", fail_bulk)
    monkeypatch.setattr(runner.primary, "health_check", fail_external)
    monkeypatch.setattr(orchestrator_module, "fetch_vix", fail_external)
    monkeypatch.setattr(orchestrator_module, "fetch_hy_spread", fail_external)

    try:
        result = runner.run(["SPY", "QQQ"])
    finally:
        if runner.market_store is not None:
            runner.market_store.close()

    assert result.stats.tickers_fetched_primary == 0
    assert result.stats.tickers_fetched_fallback == 0
    assert result.stats.timings_seconds["bulk_prewarm"] >= 0


def test_scope_common_excludes_benchmarks_and_ipo_seed(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    settings.marketdata.benchmarks = ["SPY", "QQQ"]
    seed = tmp_path / settings.ipo.seed_file
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text('{"2026": ["IPOX"]}', encoding="utf-8")
    monkeypatch.setattr(
        marketdata,
        "build_universe_registry",
        lambda *_args, **_kwargs: SimpleNamespace(tickers=["AAA", "BBB"]),
    )

    assert marketdata.scope_tickers(settings, scope="common") == ["AAA", "BBB"]
    assert marketdata.scope_tickers(settings, scope="scan") == ["AAA", "BBB", "IPOX", "QQQ", "SPY"]


def test_backfill_partial_stop_defers_without_failed_sync(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    tickers = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    records = [
        {"ticker": ticker, "name": f"{ticker} Inc", "is_common_stock": True, "include_in_scan": True}
        for ticker in tickers
    ]
    monkeypatch.setattr(
        marketdata,
        "build_universe_registry",
        lambda *_args, **_kwargs: SimpleNamespace(tickers=tickers, records=records),
    )

    class PartialBulkProvider:
        name = "yfinance"

        def __init__(self):
            self.calls = 0

        def get_bulk_daily_ohlcv(self, batch, start, end):  # noqa: ANN001
            self.calls += 1
            if self.calls == 1:
                return {batch[0]: _frame(start.isoformat(), 1)}
            return {batch[0]: pd.DataFrame()}

    provider = PartialBulkProvider()
    monkeypatch.setattr(marketdata, "_provider_chain", lambda *_args, **_kwargs: [provider])

    result = marketdata.backfill_marketdata(
        settings,
        scope="common",
        years=1,
        update_only=True,
        batch_size=1,
        provider_names=["yfinance"],
        max_empty_batches=3,
        allow_partial=True,
        bulk_empty_action="stop-partial",
    )

    assert result.partial is True
    assert result.failed == 0
    assert result.deferred_tickers == 4
    assert result.rate_limit_suspected is True
    store = MarketDataStore.from_settings(settings)
    try:
        health = store.health_summary(latest_expected=marketdata.last_trading_day())
        assert health["failed_provider_events"] == 0
        assert health["failed_sync"] == 0
    finally:
        store.close()


def test_readiness_warns_on_low_fresh_eligible_without_hard_fail(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    expected = date(2024, 3, 29)
    try:
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "SPY", "name": "SPY ETF", "is_common_stock": True, "include_in_scan": True},
            ]
        )
        current = pd.DataFrame(
            {"open": [10.0], "high": [11.0], "low": [9.0], "close": [10.5], "volume": [500_000]},
            index=pd.to_datetime([expected]),
        )
        stale = pd.DataFrame(
            {"open": [10.0], "high": [11.0], "low": [9.0], "close": [10.5], "volume": [500_000]},
            index=pd.to_datetime(["2024-03-28"]),
        )
        store.upsert_ohlcv("AAA", current, "test")
        store.upsert_ohlcv("BBB", stale, "test")
        store.upsert_ohlcv("SPY", current, "test")
        store.write_liquidity_snapshot(
            [
                {"ticker": "AAA", "last_close": 10.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 260, "eligible": True},
                {"ticker": "BBB", "last_close": 10.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 260, "eligible": True},
            ],
            expected,
        )

        summary = store.readiness_summary(
            latest_expected=expected,
            max_lag_days=10,
            min_eligible_tickers=1,
            fresh_warning_pct=80,
            benchmark_tickers=("SPY",),
        )

        assert summary["ready"] is True
        assert summary["fresh_eligible_pct"] == 50.0
        assert summary["stale_eligible_tickers"] == 1
        assert "fresh_eligible_pct<80" in summary["warnings"]
        assert summary["hard_failures"] == []
    finally:
        store.close()


def test_upsert_result_ignores_provider_rows_outside_requested_range(tmp_path):
    store = MarketDataStore(tmp_path / "market.duckdb")
    try:
        existing = pd.DataFrame(
            {"open": [10.0], "high": [11.0], "low": [9.0], "close": [10.5], "volume": [500_000]},
            index=pd.to_datetime(["2025-12-22"]),
        )
        store.upsert_ohlcv("IAS", existing, "test")
        returned_too_early = existing.copy()
        returned_too_early.loc[returned_too_early.index[0], "close"] = 99.0

        result = marketdata.MarketDataSyncResult()
        ok = marketdata._upsert_result(
            store,
            "IAS",
            returned_too_early,
            SimpleNamespace(name="yfinance"),
            date(2025, 12, 23),
            date(2026, 6, 1),
            result,
        )

        out = store.read_ohlcv("IAS")
        assert ok is False
        assert result.stored_tickers == 0
        assert len(out) == 1
        assert float(out["close"].iloc[0]) == 10.5
    finally:
        store.close()


def test_read_only_store_can_read_health(tmp_path):
    path = tmp_path / "market.duckdb"
    store = MarketDataStore(path)
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 5), "test")
    finally:
        store.close()

    ro = MarketDataStore(path, read_only=True)
    try:
        health = ro.health_summary(latest_expected=date(2024, 1, 8))
        assert health["ohlcv_tickers"] == 1
    finally:
        ro.close()


def test_pipeline_fetch_uses_provider_when_local_store_is_stale(tmp_path, monkeypatch):
    settings = Settings(project_root=tmp_path)
    settings.marketdata.scan_provider_fallback = True
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("AAA", _frame("2024-01-02", 5), "test")
    finally:
        store.close()

    runner = PipelineRunner(settings)

    def fake_ensure(_provider, _ticker, freq, _start, _end):
        frame = _frame("2024-01-02", 260)
        if freq == "weekly":
            frame = runner._weekly_from_daily(frame)
        return frame, False

    monkeypatch.setattr(runner, "_ensure_history_for", fake_ensure)
    try:
        daily, weekly, provider_used, source = runner._fetch_with_fallback(
            "AAA", date(2024, 1, 2), date(2024, 12, 31)
        )
    finally:
        if runner.market_store is not None:
            runner.market_store.close()

    assert source == "primary"
    assert provider_used == runner.primary.name
    assert len(daily) == 260
    assert not weekly.empty


def test_eligible_scope_keeps_benchmarks_that_the_eligible_query_cannot_return(tmp_path):
    """The trap: benchmarks are ETFs, so `include_in_scan` is false for them and
    the eligible query never returns them — but the regime read, the Mansfield
    RS line and every RS rating depend on SPY being fresh.

    A narrowed delta that silently drops the benchmarks would leave the scan
    reading a stale SPY, which is worse than the slow full-scope delta it
    replaced.
    """
    settings = Settings(project_root=tmp_path)
    settings.marketdata.benchmarks = ["SPY", "QQQ"]
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
                # ETFs: present in the registry, excluded from the scan universe.
                {"ticker": "SPY", "name": "SPDR S&P 500", "is_common_stock": False, "include_in_scan": False},
                {"ticker": "QQQ", "name": "Invesco QQQ", "is_common_stock": False, "include_in_scan": False},
            ]
        )
        store.write_liquidity_snapshot(
            [
                {"ticker": "AAA", "last_close": 20.5, "avg_volume_50d": 500_000, "avg_dollar_volume_50d": 10_000_000, "bars_available": 260, "eligible": True},
                {"ticker": "BBB", "last_close": 2.5, "avg_volume_50d": 50_000, "avg_dollar_volume_50d": 125_000, "bars_available": 260, "eligible": False},
            ],
            date(2024, 3, 29),
        )
        assert store.scan_universe_tickers(eligible_only=True) == ["AAA"]

        tickers = marketdata.eligible_scope_tickers(store, settings, ipo_years=0)
    finally:
        store.close()

    assert "SPY" in tickers and "QQQ" in tickers, "benchmarks must survive the narrowing"
    assert "AAA" in tickers
    assert "BBB" not in tickers, "an illiquid ticker the scan skips must not cost network budget"


def test_eligible_scope_is_a_strict_subset_of_the_scan_scope(tmp_path):
    """The point of the narrowing: fewer tickers, and nothing new invented."""
    settings = Settings(project_root=tmp_path)
    settings.marketdata.benchmarks = ["SPY"]
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [
                {"ticker": f"T{i:03d}", "name": f"T{i}", "is_common_stock": True, "include_in_scan": True}
                for i in range(20)
            ]
            + [{"ticker": "SPY", "name": "SPDR", "is_common_stock": False, "include_in_scan": False}]
        )
        store.write_liquidity_snapshot(
            [
                {
                    "ticker": f"T{i:03d}", "last_close": 20.5, "avg_volume_50d": 500_000,
                    "avg_dollar_volume_50d": 10_000_000, "bars_available": 260,
                    "eligible": i < 5,
                }
                for i in range(20)
            ],
            date(2024, 3, 29),
        )
        eligible = marketdata.eligible_scope_tickers(store, settings, ipo_years=0)
        full = store.scan_universe_tickers(eligible_only=False)
    finally:
        store.close()

    assert len(eligible) == 6, "5 eligible + SPY"
    assert len(eligible) < len(full)
    assert set(eligible) - {"SPY"} <= set(full)


def test_throttled_provider_stops_the_delta_by_default(tmp_path, monkeypatch):
    """Yahoo sheds load by answering with nothing, not by erroring.

    Measured 2026-07-25: two concurrent bulk downloads came back with half
    their frames empty, four with none at all — no exception either time. With
    the empty-batch guard disabled (it defaulted to 0) the delta grinds through
    every remaining batch storing nothing and reports success, which is exactly
    the silently-partial data the reliability criterion forbids.
    """
    settings = Settings(project_root=tmp_path)
    tickers = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    monkeypatch.setattr(
        marketdata,
        "build_universe_registry",
        lambda *_args, **_kwargs: SimpleNamespace(
            tickers=tickers,
            records=[
                {"ticker": t, "name": f"{t} Inc", "is_common_stock": True, "include_in_scan": True}
                for t in tickers
            ],
        ),
    )

    class ThrottledProvider:
        name = "yfinance"

        def __init__(self):
            self.calls = 0

        def get_bulk_daily_ohlcv(self, batch, start, end):  # noqa: ANN001
            self.calls += 1
            return {}  # throttled: no frames, no exception

    provider = ThrottledProvider()
    monkeypatch.setattr(marketdata, "_provider_chain", lambda *_args, **_kwargs: [provider])

    # No max_empty_batches and no bulk_empty_action: the defaults have to carry it.
    result = marketdata.backfill_marketdata(
        settings,
        scope="common",
        years=1,
        update_only=True,
        batch_size=1,
        provider_names=["yfinance"],
        allow_partial=True,
    )

    assert result.partial is True, "a throttle must not be reported as a clean run"
    assert result.rate_limit_suspected is True
    assert provider.calls <= 4, (
        f"stopped after {provider.calls} empty batches; the guard should trip at 3"
    )


def test_empty_batch_guard_can_still_be_disabled(tmp_path, monkeypatch):
    """0 keeps the old behaviour for anyone who needs to grind through."""
    settings = Settings(project_root=tmp_path)
    tickers = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    monkeypatch.setattr(
        marketdata,
        "build_universe_registry",
        lambda *_args, **_kwargs: SimpleNamespace(
            tickers=tickers,
            records=[
                {"ticker": t, "name": f"{t} Inc", "is_common_stock": True, "include_in_scan": True}
                for t in tickers
            ],
        ),
    )

    class ThrottledProvider:
        name = "yfinance"

        def __init__(self):
            self.calls = 0

        def get_bulk_daily_ohlcv(self, batch, start, end):  # noqa: ANN001
            self.calls += 1
            return {}

    provider = ThrottledProvider()
    monkeypatch.setattr(marketdata, "_provider_chain", lambda *_args, **_kwargs: [provider])

    marketdata.backfill_marketdata(
        settings,
        scope="common",
        years=1,
        update_only=True,
        batch_size=1,
        provider_names=["yfinance"],
        allow_partial=True,
        max_empty_batches=0,
    )
    assert provider.calls == len(tickers), "with the guard off every batch is attempted"


def test_auto_refresh_still_imports_an_archive_the_network_has_overtaken(tmp_path, monkeypatch):
    """The erosion bug: `auto` used to compare the archive against the store's
    newest bar.

    The store's max date moves every night from the network delta, so once a
    delta has run, "archive newer than store" is false forever — and a freshly
    downloaded archive is never imported again. The store drifts onto
    network-sourced data and the archive stops being the authority, which is
    exactly what the split-only basis depends on.

    Here the archive covers 2026-07-24, the store is already there from the
    network, but the last import only took it to 2026-07-23. That archive must
    still be imported.
    """
    settings = Settings(project_root=tmp_path)
    archive_dir = tmp_path / "DATA_Stooq"
    archive_dir.mkdir()

    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("AAA", _frame_ending(date(2026, 7, 24), 30), "yfinance", adjusted=False)
        store.record_archive_import(
            archive_dir=str(archive_dir),
            archive_max_date=date(2026, 7, 23),
            files=13179,
            rows=27_000_000,
        )
    finally:
        store.close()

    # refresh_marketdata imports archive_state inside the function, so the
    # patch has to land on the defining module, not on marketdata.
    monkeypatch.setattr(
        "stock_scout.data.stooq_archive.archive_state",
        lambda *_a, **_k: {"exists": True, "archive_max_date": date(2026, 7, 24), "us_files": 13179},
    )
    monkeypatch.setattr(marketdata, "last_trading_day", lambda: date(2026, 7, 24))

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive_dir)

    assert out["store_max_date_before"] == "2026-07-24"
    assert out["last_imported_archive_max_date"] == "2026-07-23"
    assert out.get("archive_import_required") is True, (
        "a fresher archive must be imported even when the network already "
        f"moved the store past it; got {out.get('archive')!r}"
    )


def test_auto_refresh_skips_an_archive_it_has_already_imported(tmp_path, monkeypatch):
    """The other side: re-importing the same dump every night is 11 minutes of
    nothing."""
    settings = Settings(project_root=tmp_path)
    archive_dir = tmp_path / "DATA_Stooq"
    archive_dir.mkdir()

    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_ohlcv("AAA", _frame_ending(date(2026, 7, 24), 30), "yfinance", adjusted=False)
        store.record_archive_import(
            archive_dir=str(archive_dir),
            archive_max_date=date(2026, 7, 24),
            files=13179,
            rows=27_000_000,
        )
    finally:
        store.close()

    # refresh_marketdata imports archive_state inside the function, so the
    # patch has to land on the defining module, not on marketdata.
    monkeypatch.setattr(
        "stock_scout.data.stooq_archive.archive_state",
        lambda *_a, **_k: {"exists": True, "archive_max_date": date(2026, 7, 24), "us_files": 13179},
    )
    monkeypatch.setattr(marketdata, "last_trading_day", lambda: date(2026, 7, 24))

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive_dir)
    assert out.get("archive_import_required") is not True
    assert "already been imported" in out["archive"]
