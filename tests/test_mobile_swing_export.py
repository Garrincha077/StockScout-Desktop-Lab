"""Swing publication keeps research, price sources and weekly ranking separate."""
from __future__ import annotations

import gzip
import json
from copy import deepcopy
from pathlib import Path

import duckdb
import pytest

from scripts.export_mobile_snapshot import export_snapshot, load_api, swing_artifact
from scripts.validate_mobile_snapshot import validate_swing

SESSION = "2026-10-09"


def _read(path: Path):
    return json.loads(gzip.decompress(path.with_suffix(path.suffix + ".gz").read_bytes()))


def _write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _row(ticker: str, price: float, *, fresh=True):
    return {"ticker": ticker, "name": ticker, "exchange": "NYSE", "securityType": "common",
            "asOf": SESSION if fresh else "2026-10-08", "close": price,
            "return1dPct": 4.0 if fresh else None, "gapPct": 1.0 if fresh else None,
            "rvol20": 3.1 if fresh else None, "avgVolume20": 1_000_000 if fresh else None,
            "avgDollarVolume20": 10_000_000 if fresh else None, "ytdReturnPct": None,
            "new52WeekHigh": None, "beta252SPY": None,
            "quality": {"status": "fresh" if fresh else "stale", "historyBars": 25,
                        "priceBasis": "split_only", "issues": [], "unavailableMetrics": {}}}


def _source(tmp_path: Path, *, with_swing=True):
    source = tmp_path / "source"
    report = source / "reports" / SESSION
    _write(report / "candidates.json", [{"ticker": "ABC", "score": 75, "price": 11.5,
             "primary_setup": "long_base_launch", "setups": {}, "actionability": "watch"}])
    _write(report / "excluded.json", [])
    _write(report / "stages.json", [{"ticker": "ABC", "stage": 1, "price": 11.5},
                                    {"ticker": "NEW", "stage": 1, "price": 6}])
    _write(report / "run_metadata.json", {"created_at": f"{SESSION}T21:00:00Z", "data_status": "OK",
                                           "partial": False, "release_eligible": True})
    rows = [_row("ABC", 11.5), _row("NEW", 7), _row("ONLY", 8), _row("OLD", 9, fresh=False)]
    if with_swing:
        _write(report / "swing.json", {"schemaVersion": "stockscout-swing/v1", "sessionDate": SESSION,
            "universe": {"count": 4, "status": "fresh", "source": "nasdaq"},
            "coverage": {"requested": 4, "fresh": 3, "stale": 1, "missing": 0,
                         "insufficientHistory": 3, "status": "partial"},
            "benchmarks": {"SPY": {"asOf": SESSION, "return1dPct": -1.2},
                           "QQQ": {"asOf": SESSION, "return1dPct": -1.1}}, "rows": rows})
    return source, rows


def _database(path: Path, values):
    with duckdb.connect(str(path)) as connection:
        connection.execute("CREATE TABLE ohlcv_daily(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT)")
        connection.executemany("INSERT INTO ohlcv_daily VALUES(?,?,?,?,?,?,?)", values)


@pytest.mark.parametrize("main_research_date", ["2026-10-08", SESSION])
def test_swing_only_export_uses_private_fresh_bars_and_does_not_change_ranked_rows(tmp_path, main_research_date):
    source, rows = _source(tmp_path)
    database, swing_database = tmp_path / "main-copy.duckdb", tmp_path / "swing-copy.duckdb"
    _database(database, [(name, SESSION, 11, 12, 10, 11.5, 200) for name in ("ABC", "SPY", "QQQ")]
                        + [("NEW", main_research_date, 5, 7, 4, 6, 200)])
    _database(swing_database, [(name, SESSION, price, price + 1, price - 1, price, 300) for name, price in
                              (("ABC", 999), ("NEW", 7), ("ONLY", 8))]
                            + [("ONLY", "2026-10-12", 999, 1000, 998, 999, 900)])
    source_before = {path: path.read_bytes() for path in source.rglob("*") if path.is_file()}
    main_before, swing_before = database.read_bytes(), swing_database.read_bytes()
    output = tmp_path / "published"
    manifest = export_snapshot(source, output, database, [SESSION], None, swing_database=swing_database)
    report = output / "data" / "runs" / SESSION
    api = load_api(source)
    expected = api.get_candidates(SESSION)[0].model_dump(mode="json")
    assert _read(report / "candidates.json") == [expected]
    assert _read(report / "details" / "ABC.json")["row"] == expected
    assert _read(report / "ohlcv" / "ABC.json")[-1]["close"] == 11.5
    for name, price in (("NEW", 7), ("ONLY", 8)):
        detail = _read(report / "details" / f"{name}.json")
        assert detail["row"]["score"] is None and detail["row"]["trade_plan"] is None
        assert detail["row"]["actionability"] == "swing_only" and detail["setups"] == {}
        assert detail["swing_context"] == next(row for row in rows if row["ticker"] == name)
        bars = _read(report / "ohlcv" / f"{name}.json")
        assert bars[-1]["time"] == SESSION and bars[-1]["close"] == price
    assert manifest["swingFreshCount"] == 3
    assert validate_swing(output, manifest, [expected]) == {"status": "partial", "fresh": 3, "stale": 1, "missing": 0}
    assert _read(report / "chart-coverage.json")["charts"]["NEW"]["source"] == "swing-store-copy"
    assert {path: path.read_bytes() for path in source.rglob("*") if path.is_file()} == source_before
    assert database.read_bytes() == main_before and swing_database.read_bytes() == swing_before
    assert not list(output.rglob("*.duckdb"))


def test_old_run_exports_explicit_swing_unavailable(tmp_path):
    source, _ = _source(tmp_path, with_swing=False)
    artifact = swing_artifact(load_api(source), SESSION)
    assert artifact["coverage"]["status"] == "unavailable" and artifact["rows"] == []
    assert artifact["universe"]["reason"] == "run_universe_not_captured"


def test_validator_rejects_future_research_and_fabricated_freshness(tmp_path):
    source, _ = _source(tmp_path)
    payload = json.loads((source / "reports" / SESSION / "swing.json").read_text())
    root = tmp_path / "publication"
    manifest = {"marketDataDate": SESSION, "latestRun": SESSION, "swingSchemaVersion": "stockscout-swing/v1"}
    for changed in ("2026-10-12", "2026-10-08"):
        malformed = deepcopy(payload)
        malformed["rows"][0]["asOf"] = changed
        _write(root / "data" / "runs" / SESSION / "swing.json", malformed)
        with pytest.raises(AssertionError):
            validate_swing(root, manifest, [{"ticker": "ABC"}])


def test_validator_keeps_recovery_compatibility_but_rejects_advertised_missing_swing(tmp_path):
    manifest = {"marketDataDate": SESSION, "latestRun": SESSION}
    assert validate_swing(tmp_path, manifest, []) == {"status": "unavailable", "fresh": 0, "legacy": True}
    manifest["swingSchemaVersion"] = "stockscout-swing/v1"
    with pytest.raises(AssertionError, match="missing"):
        validate_swing(tmp_path, manifest, [])
