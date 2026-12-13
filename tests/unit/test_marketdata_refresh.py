from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from stock_scout.config.schema import Settings
from stock_scout.data import marketdata

HEADER = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>"


def _archive(root: Path, last_bar: date) -> Path:
    """A minimal archive whose newest bar is `last_bar`.

    The d_us_txt level matters: archive_state globs through it, and without it
    the probe reports an empty archive.
    """
    p = (
        root / "DATA_Stooq" / "d_us_txt" / "data" / "daily" / "us"
        / "nasdaq stocks" / "1" / "aaa.us.txt"
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    stamp = last_bar.strftime("%Y%m%d")
    p.write_text(f"{HEADER}\nAAA.US,D,{stamp},000000,10,11,9,10,1000,0\n", encoding="utf-8")
    return root / "DATA_Stooq"


@pytest.fixture
def patched(monkeypatch):
    """Stub the network delta and the store lookups; we are testing the decision."""
    calls: dict[str, object] = {"network": 0}

    class FakeResult:
        def to_dict(self):
            return {"stub": True}

    def fake_backfill(*_args, **_kwargs):
        calls["network"] = int(calls["network"]) + 1
        return FakeResult()

    monkeypatch.setattr(marketdata, "backfill_marketdata", fake_backfill)
    return calls


def _settings(
    tmp_path: Path,
    store_max: date | None,
    monkeypatch,
    *,
    last_imported: date | None = None,
) -> Settings:
    """A settings object whose store is a stub.

    `last_imported` is the archive watermark — what the last import actually
    took the store to. It is deliberately separate from `store_max`, because
    the store's newest bar moves every night from the network and says nothing
    about whether a given archive has been imported.

    Patched through monkeypatch rather than by assigning the class attribute:
    the latter leaked a FakeStore into every test that ran afterwards.
    """
    s = Settings(project_root=tmp_path)
    # refresh_marketdata skips its read-only probe when no database exists;
    # this fixture models an existing store while the fake supplies its data.
    store_path = marketdata.market_store_path(s)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.touch()

    class FakeStore:
        @staticmethod
        def latest_bar_date_overall():
            return store_max

        @staticmethod
        def archive_import_state():
            if last_imported is None:
                return None
            return {"archive_max_date": last_imported.isoformat()}

        @staticmethod
        def close():
            return None

    monkeypatch.setattr(
        marketdata.MarketDataStore, "from_settings", staticmethod(lambda *a, **k: FakeStore())
    )
    return s


def test_auto_skips_an_archive_it_has_already_imported(tmp_path, patched, monkeypatch):
    archive = _archive(tmp_path, date(2026, 7, 23))
    settings = _settings(tmp_path, date(2026, 7, 23), monkeypatch, last_imported=date(2026, 7, 23))

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive)

    # Specifically because this dump was already imported — not because the
    # probe failed to read the archive at all.
    assert out["archive"] == "skipped: this archive has already been imported"
    assert out["archive_files"] == 1
    assert not out.get("archive_import_required")
    # The delta still runs — that is what makes a forgotten download harmless.
    assert patched["network"] == 1


def test_auto_flags_import_when_the_archive_is_newer(tmp_path, patched, monkeypatch):
    fresh = marketdata.last_trading_day()
    archive = _archive(tmp_path, fresh)
    settings = _settings(tmp_path, fresh - timedelta(days=30), monkeypatch)

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive)

    assert out.get("archive_import_required") is True
    assert patched["network"] == 1


def test_stale_archive_is_not_imported_without_force(tmp_path, patched, monkeypatch):
    old = marketdata.last_trading_day() - timedelta(days=60)
    archive = _archive(tmp_path, old)
    settings = _settings(tmp_path, old - timedelta(days=90), monkeypatch)

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive)
    assert "old" in out["archive"]
    assert not out.get("archive_import_required")

    forced = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=archive, force=True)
    assert forced.get("archive_import_required") is True


def test_network_mode_ignores_the_archive_entirely(tmp_path, patched, monkeypatch):
    archive = _archive(tmp_path, marketdata.last_trading_day())
    settings = _settings(tmp_path, date(2020, 1, 1), monkeypatch)

    out = marketdata.refresh_marketdata(settings, mode="network", archive_dir=archive)

    assert "archive" not in out or not out.get("archive_import_required")
    assert patched["network"] == 1


def test_network_refresh_bootstraps_without_a_store(tmp_path, monkeypatch):
    """The initial status probe must not open a missing DuckDB read-only."""
    settings = Settings(project_root=tmp_path)
    missing_store = tmp_path / "data" / "market" / "market.duckdb"
    calls = 0

    class FakeResult:
        @staticmethod
        def to_dict():
            return {"stub": True}

    def fake_backfill(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return FakeResult()

    def unexpected_store_open(*_args, **_kwargs):
        pytest.fail("refresh should not open a missing store in read-only mode")

    monkeypatch.setattr(marketdata, "market_store_path", lambda _settings: missing_store)
    monkeypatch.setattr(marketdata, "backfill_marketdata", fake_backfill)
    monkeypatch.setattr(
        marketdata.MarketDataStore,
        "from_settings",
        staticmethod(unexpected_store_open),
    )

    out = marketdata.refresh_marketdata(settings, mode="network")

    assert calls == 1
    assert out["store_max_date_before"] is None
    assert out["store_max_date_after"] is None


def test_archive_mode_skips_the_network(tmp_path, patched, monkeypatch):
    archive = _archive(tmp_path, marketdata.last_trading_day())
    settings = _settings(tmp_path, date(2020, 1, 1), monkeypatch)

    out = marketdata.refresh_marketdata(settings, mode="archive", archive_dir=archive)

    assert out["network"] == "skipped"
    assert patched["network"] == 0


def test_missing_archive_directory_is_survivable_in_auto(tmp_path, patched, monkeypatch):
    settings = _settings(tmp_path, date(2026, 7, 23), monkeypatch)

    out = marketdata.refresh_marketdata(settings, mode="auto", archive_dir=tmp_path / "nope")

    assert "not found" in out["archive"]
    assert patched["network"] == 1  # the delta still covers us


def test_unknown_mode_is_rejected(tmp_path, patched, monkeypatch):
    settings = _settings(tmp_path, date(2026, 7, 23), monkeypatch)
    with pytest.raises(ValueError, match="archive, network, or auto"):
        marketdata.refresh_marketdata(settings, mode="sideways")


def test_fetch_vix_falls_back_to_realized_vol(tmp_path, monkeypatch):
    """The archive has no VIX series, so a failed network call must not blind
    the stress gauge — but the substitute has to be labelled."""
    from stock_scout.pipeline import market_stress

    monkeypatch.setattr(
        market_stress, "realized_vol_proxy", lambda *_a, **_k: 12.5
    )

    def boom(*_a, **_k):
        raise RuntimeError("network down")

    monkeypatch.setattr("stock_scout.data.factory.build_provider", boom)
    value, source = market_stress.fetch_vix(Settings(project_root=tmp_path))
    assert value == 12.5
    assert source == "realized_proxy"

    # And when even the proxy is unavailable, say so rather than guessing.
    monkeypatch.setattr(market_stress, "realized_vol_proxy", lambda *_a, **_k: None)
    value, source = market_stress.fetch_vix(Settings(project_root=tmp_path))
    assert value is None
    assert source == "none"
