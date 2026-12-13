from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pytest

from stock_scout.config.schema import Settings
from stock_scout.data.market_store import MarketDataStore
from stock_scout.data.stooq_archive import (
    DOMAINS,
    ImportReport,
    archive_state,
    import_daily_bundles,
    parse_archive,
    resolve_domains,
)

HEADER = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>"


def _write(path: Path, ticker: str, rows: list[tuple[str, float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [HEADER]
    for stamp, close in rows:
        lines.append(f"{ticker},D,{stamp},000000,{close},{close},{close},{close},1000,0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    """A miniature archive covering the shapes that actually caused trouble."""
    us = tmp_path / "d_us_txt" / "data" / "daily" / "us"
    # Nested numbered subdirectory (nasdaq/nyse stocks are split this way)...
    _write(us / "nasdaq stocks" / "1" / "aapl.us.txt", "AAPL.US",
           [("19840907", 0.1), ("20260723", 320.0)])
    # ...class share, dash in the file and in <TICKER>, dot in the registry.
    _write(us / "nyse stocks" / "1" / "brk-b.us.txt", "BRK-B.US",
           [("19960509", 23.6), ("20260723", 500.0)])
    # ...and a FLAT directory, which a us/*/*/*.txt glob would miss entirely.
    _write(us / "nasdaq etfs" / "qqq.us.txt", "QQQ.US", [("20260723", 600.0)])
    _write(us / "nasdaq etfs" / "tqqq.us.txt", "TQQQ.US", [("20260723", 90.0)])
    _write(us / "nysemkt stocks" / "flat.us.txt", "FLAT.US", [("20260723", 5.0)])
    # Junk: pre-1962 bar, a non-positive close, and a malformed row.
    _write(us / "nasdaq stocks" / "1" / "junk.us.txt", "JUNK.US",
           [("19000101", 1.0), ("20260722", -3.0), ("20260723", 7.0)])
    (us / "nasdaq stocks" / "1" / "junk.us.txt").open("a", encoding="utf-8").write(
        "GARBAGE,ROW,NOT,A,BAR\n"
    )
    # An empty file, as 37 of the real archive's are.
    (us / "nasdaq stocks" / "1" / "empty.us.txt").write_text("", encoding="utf-8")

    world = tmp_path / "d_world_txt" / "data" / "daily" / "world"
    _write(world / "indices" / "^ndx.txt", "^NDX", [("19380103", 2.25), ("20260723", 28454.0)])
    _write(world / "bonds" / "10yusy.b.txt", "10YUSY.B", [("18710101", 5.32), ("20260723", 4.69)])

    macro = tmp_path / "d_macro_txt" / "data" / "daily" / "macro" / "us"
    _write(macro / "cpiyus.m.txt", "CPIYUS.M", [("18010331", -2.0), ("20260701", 2.4)])
    return tmp_path


SECURITIES = [
    ("AAPL", "Apple Inc.", False),
    ("BRK.B", "Berkshire Hathaway Inc Class B", False),  # dot form, archive has dash
    ("FLAT", "Flat Directory Corp", False),
    ("JUNK", "Junk Co", False),
    ("EMPTY", "Empty File Co", False),
    ("QQQ", "Invesco QQQ Trust, Series 1", True),
    ("TQQQ", "ProShares UltraPro QQQ", True),
]
SCAN_TICKERS = {"AAPL", "BRK.B", "FLAT", "JUNK", "EMPTY"}


def _run(archive: Path, domains) -> tuple[duckdb.DuckDBPyConnection, ImportReport]:
    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false")
    report = ImportReport(archive_dir=str(archive), dry_run=True)
    parse_archive(con, archive, domains, SECURITIES, report, SCAN_TICKERS)
    return con, report


def test_recursive_glob_reaches_flat_and_nested_directories(archive):
    con, _ = _run(archive, resolve_domains(["us"]))
    try:
        tickers = {r[0] for r in con.execute(
            "SELECT DISTINCT ticker FROM _stg_equity_resolved"
        ).fetchall()}
        # FLAT lives in a flat dir, AAPL in a numbered one; both must arrive.
        assert {"AAPL", "FLAT", "QQQ"} <= tickers
    finally:
        con.close()


def test_class_share_resolves_against_the_registry(archive):
    """BRK-B.US in the archive must land on the registry's BRK.B, not BRK-B."""
    con, _ = _run(archive, resolve_domains(["us"]))
    try:
        tickers = {r[0] for r in con.execute(
            "SELECT DISTINCT ticker FROM _stg_equity_resolved"
        ).fetchall()}
        assert "BRK.B" in tickers
        assert "BRK-B" not in tickers
    finally:
        con.close()


def test_exchange_and_etf_tagged_from_the_path(archive):
    con, _ = _run(archive, resolve_domains(["us"]))
    try:
        row = con.execute(
            "SELECT DISTINCT exchange, etf FROM _stg_equity_resolved WHERE ticker = 'QQQ'"
        ).fetchone()
        assert row == ("nasdaq", True)
        row = con.execute(
            "SELECT DISTINCT exchange, etf FROM _stg_equity_resolved WHERE ticker = 'AAPL'"
        ).fetchone()
        assert row == ("nasdaq", False)
    finally:
        con.close()


def test_leveraged_etfs_are_excluded_but_plain_ones_kept(archive):
    con, report = _run(archive, resolve_domains(["us"]))
    try:
        tickers = {r[0] for r in con.execute(
            "SELECT DISTINCT ticker FROM _stg_equity_resolved"
        ).fetchall()}
        assert "QQQ" in tickers
        assert "TQQQ" not in tickers  # ProShares UltraPro QQQ
        assert report.excluded_leveraged_symbols == 1
        assert report.etf_kinds.get("plain") == 1
        assert report.etf_kinds.get("leveraged") == 1
    finally:
        con.close()


def test_bad_ohlc_is_cleaned_so_the_rebuild_can_pass_verification(tmp_path):
    """The archive carries bars with a zero leg or a wick inside the body.

    These are what made a fresh rebuild fail its own integrity checks, so they
    have to be handled at import rather than patched in the store afterwards.
    """
    us = tmp_path / "d_us_txt" / "data" / "daily" / "us" / "nasdaq stocks" / "1"
    us.mkdir(parents=True)
    (us / "bad.us.txt").write_text(
        "\n".join(
            [
                HEADER,
                # zero low -> dropped outright
                "BAD.US,D,20260720,000000,10,11,0,10,1000,0",
                # high below the body, low above it -> clamped, not dropped
                "BAD.US,D,20260721,000000,10,9,11,12,1000,0",
                "BAD.US,D,20260722,000000,10,11,9,10,1000,0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false")
    report = ImportReport(archive_dir=str(tmp_path), dry_run=True)
    parse_archive(con, tmp_path, resolve_domains(["us"]), [("BAD", "Bad Co", False)], report, {"BAD"})
    try:
        rows = con.execute(
            "SELECT date, open, high, low, close FROM _stg_equity_resolved ORDER BY date"
        ).fetchall()
        assert [r[0] for r in rows] == [date(2026, 7, 21), date(2026, 7, 22)]
        clamped = rows[0]
        assert clamped[2] >= max(clamped[1], clamped[4])  # high encloses the body
        assert clamped[3] <= min(clamped[1], clamped[4])  # low encloses the body
    finally:
        con.close()


def test_junk_rows_dropped_and_deep_history_kept(archive):
    con, _ = _run(archive, resolve_domains(["us"]))
    try:
        dates = [r[0] for r in con.execute(
            "SELECT date FROM _stg_equity_resolved WHERE ticker = 'JUNK' ORDER BY date"
        ).fetchall()]
        # pre-1962 bar and the non-positive close are gone; the good bar stays.
        assert dates == [date(2026, 7, 23)]
        # A genuine 1984 bar is not junk and must survive.
        oldest = con.execute(
            "SELECT min(date) FROM _stg_equity_resolved WHERE ticker = 'AAPL'"
        ).fetchone()[0]
        assert oldest == date(1984, 9, 7)
    finally:
        con.close()


def test_colliding_registry_tickers_do_not_duplicate_bars(archive):
    """NAN is both Nano Labs and a Nuveen fund in the real registry.

    Resolution joins the registry twice (dot and dash spellings), so an
    undeduplicated securities table fans every bar out 2x2 — it produced 21,536
    rows for NAN's 5,384 real ones.
    """
    colliding = [
        *SECURITIES,
        ("AAPL", "Apple Inc. duplicate listing", False),
    ]
    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false")
    report = ImportReport(archive_dir=str(archive), dry_run=True)
    parse_archive(con, archive, resolve_domains(["us"]), colliding, report, SCAN_TICKERS)
    try:
        dupes = con.execute(
            "SELECT count(*) FROM (SELECT ticker, date FROM _stg_equity_resolved"
            " GROUP BY 1, 2 HAVING count(*) > 1)"
        ).fetchone()[0]
        assert dupes == 0
        assert con.execute(
            "SELECT count(*) FROM _stg_equity_resolved WHERE ticker = 'AAPL'"
        ).fetchone()[0] == 2  # the fixture's two AAPL bars, not four
    finally:
        con.close()


def test_reconciliation_reports_missing_scan_tickers(archive):
    con, report = _run(archive, resolve_domains(["us"]))
    try:
        # EMPTY has a file, but it is empty, so it genuinely has no data.
        assert report.registry_only == ["EMPTY"]
        assert report.stooq_only == 0
    finally:
        con.close()


def test_reference_domains_stay_out_of_the_equity_table(archive):
    """^NDX and the Treasury curve must never reach the scan universe."""
    con, _ = _run(archive, resolve_domains(["all"]))
    try:
        equity = {r[0] for r in con.execute(
            "SELECT DISTINCT ticker FROM _stg_equity_resolved"
        ).fetchall()}
        # Note BRK.B is a legitimate equity ticker ending in ".B" — check the
        # actual reference symbols rather than pattern-matching the suffix.
        assert "^NDX" not in equity
        assert "10YUSY.B" not in equity
        assert "CPIYUS.M" not in equity
        assert "BRK.B" in equity

        reference = {
            r[0]: r[1]
            for r in con.execute("SELECT DISTINCT symbol, domain FROM _stg_reference").fetchall()
        }
        assert reference["^NDX"] == "indices"
        assert reference["10YUSY.B"] == "bonds"
        assert reference["CPIYUS.M"] == "macro"
    finally:
        con.close()


def test_reference_domains_keep_their_deeper_date_floors(archive):
    """A 1962 equity floor would delete the Treasury curve's 1871 start."""
    con, _ = _run(archive, resolve_domains(["all"]))
    try:
        assert con.execute(
            "SELECT min(date) FROM _stg_reference WHERE symbol = '10YUSY.B'"
        ).fetchone()[0] == date(1871, 1, 1)
        assert con.execute(
            "SELECT min(date) FROM _stg_reference WHERE symbol = '^NDX'"
        ).fetchone()[0] == date(1938, 1, 3)
        assert con.execute(
            "SELECT min(date) FROM _stg_reference WHERE symbol = 'CPIYUS.M'"
        ).fetchone()[0] == date(1801, 3, 31)
    finally:
        con.close()


def test_macro_frequency_comes_from_the_domain_not_the_per_column(archive):
    """CPIYUS.M rows are monthly but stamped PER=D in the file."""
    con, _ = _run(archive, resolve_domains(["macro"]))
    try:
        assert con.execute(
            "SELECT DISTINCT frequency FROM _stg_reference WHERE symbol = 'CPIYUS.M'"
        ).fetchone()[0] == "monthly"
    finally:
        con.close()


def test_resolve_domains_selects_groups_and_rejects_unknown():
    assert resolve_domains(None) == DOMAINS
    assert {d.name for d in resolve_domains(["us"])} == {"us"}
    assert all(d.kind == "reference" for d in resolve_domains(["reference"]))
    with pytest.raises(ValueError, match="Unknown archive domain"):
        resolve_domains(["nope"])


def test_archive_state_probes_freshness_without_parsing(archive):
    state = archive_state(archive)
    assert state["exists"] is True
    assert state["us_files"] == 7
    assert state["archive_max_date"] is not None


def test_archive_state_on_missing_directory(tmp_path):
    state = archive_state(tmp_path / "nope")
    assert state["exists"] is False
    assert state["us_files"] == 0
    assert state["archive_max_date"] is None


def test_dated_bundle_dropped_into_us_is_not_ingested_as_equity(tmp_path):
    """Stooq drops dated bundles straight into daily/us/, not under an exchange.

    The real one, 20260725_d.txt, carried 56 world indices and 3,938
    money-market rate symbols. Under the old `us/**/*.txt` glob every row would
    have landed in ohlcv_daily — reference symbols in the equity table, in the
    scan universe, and in the cross-sectional RS distribution that every
    rs_rating threshold is calibrated against.
    """
    us = tmp_path / "d_us_txt" / "data" / "daily" / "us"
    (us / "nasdaq stocks" / "1").mkdir(parents=True)
    (us / "nasdaq stocks" / "1" / "good.us.txt").write_text(
        f"{HEADER}\nGOOD.US,D,20260722,000000,10,11,9,10,1000,0\n", encoding="utf-8"
    )
    # The bundle: no exchange directory, and symbols that are not US equities.
    (us / "20260725_d.txt").write_text(
        "\n".join(
            [
                HEADER,
                "^AEX,D,20260724,000000,1081.75,1091.34,1081.75,1090.04,0,0",
                "HUOHUF1M,D,20260723,000000,6.1,6.1,6.1,6.1,0,0",
                "PLBPLN3M,D,20260723,000000,5.8,5.8,5.8,5.8,0,0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false")
    report = ImportReport(archive_dir=str(tmp_path), dry_run=True)
    parse_archive(
        con,
        tmp_path,
        resolve_domains(["us"]),
        [("GOOD", "Good Co", False)],
        report,
        {"GOOD"},
    )
    try:
        symbols = {
            r[0] for r in con.execute("SELECT DISTINCT ticker FROM _stg_equity_resolved").fetchall()
        }
        assert symbols == {"GOOD"}, f"reference symbols leaked into the equity table: {symbols}"
    finally:
        con.close()


def test_a_non_us_symbol_under_an_exchange_directory_is_still_rejected(tmp_path):
    """Second line of defence. Every US equity row in the archive carries the
    .US suffix — checked across all 27.8M rows, zero exceptions — so a row
    without it is a misplaced file however deep it is buried.
    """
    us = tmp_path / "d_us_txt" / "data" / "daily" / "us" / "nyse stocks" / "2"
    us.mkdir(parents=True)
    (us / "mixed.txt").write_text(
        "\n".join(
            [
                HEADER,
                "REAL.US,D,20260722,000000,10,11,9,10,1000,0",
                "^DAX,D,20260722,000000,18000,18100,17900,18050,0,0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false")
    report = ImportReport(archive_dir=str(tmp_path), dry_run=True)
    parse_archive(
        con, tmp_path, resolve_domains(["us"]), [("REAL", "Real Co", False)], report, {"REAL"}
    )
    try:
        symbols = {
            r[0] for r in con.execute("SELECT DISTINCT ticker FROM _stg_equity_resolved").fetchall()
        }
        assert symbols == {"REAL"}
    finally:
        con.close()


def _bundle(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")


def test_bundle_import_takes_only_the_us_daily_slice(tmp_path):
    """Stooq's `dh5` bundle is three feeds in one file.

    The real 20260724_dh5 held 22,258 rows at PER=5 and 1,957 at PER=60 (world
    indices) alongside 11,711 US daily rows. Nothing in the filename says so,
    so the selection has to be by content.
    """
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [{"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True}]
        )
    finally:
        store.close()

    _bundle(
        tmp_path / "bundles" / "20260724_dh5.txt",
        [
            "AAA.US,D,20260724,000000,10,11,9,10.5,1000,0",
            "^AEX,5,20260724,090500,1082.09,1085.11,1082.09,1084.59,0,0",
            "^AEX,60,20260724,090000,1082.09,1090.11,1082.09,1089.59,0,0",
            "HUOHUF1M,D,20260724,000000,6.1,6.1,6.1,6.1,0,0",
        ],
    )

    out = import_daily_bundles(settings, [tmp_path / "bundles"])
    assert out["rows_read"] == 1, "only the US daily row is ours"
    assert out["rows_written"] == 1

    store = MarketDataStore.from_settings(settings, read_only=True)
    try:
        rows = store.read_ohlcv("AAA")
        assert len(rows) == 1
        assert store.read_ohlcv("^AEX").empty
        assert store.read_ohlcv("HUOHUF1M").empty
    finally:
        store.close()


def test_bundle_import_refuses_leveraged_etfs(tmp_path):
    """A bundle carries every US symbol, leveraged ETFs included.

    The full archive import drops them; the first bundle import did not, and
    put 697 of them back into a store that had been cleaned of them.
    """
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "TQQQ", "name": "ProShares UltraPro QQQ", "is_common_stock": False, "include_in_scan": False},
            ]
        )
        store.write_etf_kinds([{"ticker": "TQQQ", "kind": "leveraged"}])
    finally:
        store.close()

    _bundle(
        tmp_path / "b" / "20260724_d.txt",
        [
            "AAA.US,D,20260724,000000,10,11,9,10.5,1000,0",
            "TQQQ.US,D,20260724,000000,80,82,79,81,5000,0",
        ],
    )

    out = import_daily_bundles(settings, [tmp_path / "b"])
    assert out["excluded_leveraged_rows"] == 1
    assert out["rows_written"] == 1

    store = MarketDataStore.from_settings(settings, read_only=True)
    try:
        assert not store.read_ohlcv("AAA").empty
        assert store.read_ohlcv("TQQQ").empty
    finally:
        store.close()


def test_bundle_import_resolves_class_shares_through_the_registry(tmp_path):
    """BRK-B.US in the file, BRK.B in the registry — the dash is a hint, the
    registry decides, exactly as the full import does."""
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [{"ticker": "BRK.B", "name": "Berkshire B", "is_common_stock": True, "include_in_scan": True}]
        )
    finally:
        store.close()

    _bundle(tmp_path / "b" / "20260724_d.txt", ["BRK-B.US,D,20260724,000000,10,11,9,10.5,1000,0"])
    import_daily_bundles(settings, [tmp_path / "b"])

    store = MarketDataStore.from_settings(settings, read_only=True)
    try:
        assert not store.read_ohlcv("BRK.B").empty
        assert store.read_ohlcv("BRK-B").empty
    finally:
        store.close()


def test_bundle_is_not_reimported_every_night(tmp_path):
    """The nightly scans a directory, so without a consumed-marker it would
    re-import every bundle ever downloaded on every run."""
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [{"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True}]
        )
    finally:
        store.close()

    _bundle(tmp_path / "b" / "20260724_d.txt", ["AAA.US,D,20260724,000000,10,11,9,10.5,1000,0"])

    first = import_daily_bundles(settings, [tmp_path / "b"], skip_imported=True)
    assert first["rows_written"] == 1

    second = import_daily_bundles(settings, [tmp_path / "b"], skip_imported=True)
    assert second["rows_written"] == 0
    assert second["skipped_files"][0]["reason"] == "already imported"


def test_a_redownloaded_bundle_is_imported_again(tmp_path):
    """Stooq reuses filenames, so a corrected re-download must not be mistaken
    for one already consumed — the marker is size and mtime, not the path."""
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [
                {"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True},
                {"ticker": "BBB", "name": "BBB Inc", "is_common_stock": True, "include_in_scan": True},
            ]
        )
    finally:
        store.close()

    path = tmp_path / "b" / "20260724_d.txt"
    _bundle(path, ["AAA.US,D,20260724,000000,10,11,9,10.5,1000,0"])
    assert import_daily_bundles(settings, [tmp_path / "b"], skip_imported=True)["rows_written"] == 1

    # Same name, different contents.
    _bundle(
        path,
        [
            "AAA.US,D,20260724,000000,10,11,9,10.6,1000,0",
            "BBB.US,D,20260724,000000,20,21,19,20.5,2000,0",
        ],
    )
    again = import_daily_bundles(settings, [tmp_path / "b"], skip_imported=True)
    assert again["rows_written"] == 2, "a changed file must be re-read"


def test_dry_run_does_not_mark_a_bundle_consumed(tmp_path):
    """Otherwise inspecting a bundle would make the real import skip it."""
    settings = Settings(project_root=tmp_path)
    store = MarketDataStore.from_settings(settings)
    try:
        store.upsert_security_registry(
            [{"ticker": "AAA", "name": "AAA Inc", "is_common_stock": True, "include_in_scan": True}]
        )
    finally:
        store.close()

    _bundle(tmp_path / "b" / "20260724_d.txt", ["AAA.US,D,20260724,000000,10,11,9,10.5,1000,0"])
    import_daily_bundles(settings, [tmp_path / "b"], dry_run=True, skip_imported=True)
    real = import_daily_bundles(settings, [tmp_path / "b"], skip_imported=True)
    assert real["rows_written"] == 1
