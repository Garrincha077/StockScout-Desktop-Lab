"""Safety and point-in-time contract checks for the offline mobile exporter."""
from __future__ import annotations

import gzip
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("export_mobile_snapshot", ROOT / "scripts" / "export_mobile_snapshot.py")
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)


def read_payload(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


class ExportMobileSnapshotTests(unittest.TestCase):
    def test_public_sanitizer_keeps_prices_and_removes_credentials_paths_private_state(self):
        public = exporter.clean_public({"price": 123.456, "score": float("nan"), "api_key": "secret", "watchlists": ["personal"], "reason": "cached at C:\\Users\\Name\\file.json", "setups": {"long_base_launch": {"triggered": True}}})
        self.assertEqual(public["price"], 123.456)
        self.assertIsNone(public["score"])
        self.assertNotIn("api_key", public)
        self.assertNotIn("watchlists", public)
        self.assertNotIn("Users", public["reason"])
        self.assertTrue(public["setups"]["long_base_launch"]["triggered"])

    def test_refuses_source_output_and_live_source_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            database = source / "market.duckdb"
            database.touch()
            with self.assertRaises(ValueError):
                exporter.validate_paths(source, source / "snapshot", None)
            with self.assertRaises(ValueError):
                exporter.validate_paths(source, root / "output", database)

    def test_public_source_urls_are_not_mistaken_for_windows_drive_paths(self):
        urls = ["https://home.treasury.gov/treasury-daily-interest-rate-xml-feed",
                "https://fred.stlouisfed.org/series/VIXCLS",
                "http://example.org/home/public-data"]
        self.assertEqual(exporter.clean_public(urls), urls)
        for value in ["C:/Users/Name/file.json", "cached:C:\\Users\\Name\\file.json",
                      "/Users/Name/file.json", "cached:/home/name/file.json"]:
            self.assertIn("[local path removed]", exporter.clean_public(value))
            self.assertNotIn("file.json", exporter.clean_public(value))

    def test_reproducible_gzip_has_no_host_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            exporter.write_payload(path, {"ticker": "ABC", "price": 12.0})
            first = path.with_suffix(".json.gz").read_bytes()
            exporter.write_payload(path, {"ticker": "ABC", "price": 12.0})
            self.assertEqual(first, path.with_suffix(".json.gz").read_bytes())
            self.assertEqual(json.loads(gzip.decompress(first)), {"ticker": "ABC", "price": 12.0})

    def test_history_is_capped_at_run_date_and_joined_to_exported_universe(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "market-copy.duckdb"
            with duckdb.connect(str(database)) as connection:
                connection.execute("CREATE TABLE ohlcv_daily(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT)")
                connection.executemany("INSERT INTO ohlcv_daily VALUES(?, ?, ?, ?, ?, ?, ?)", [
                    ("ABC", "2026-08-27", 10, 11, 9, 10, 100),
                    ("ABC", "2026-08-28", 11, 10, 12, 11.5, 200),
                    ("ABC", "2026-08-31", 99, 101, 98, 100, 500),
                    ("OUTSIDER", "2026-08-28", 1, 2, 1, 2, 1),
                    ("ABC", "1970-01-01", 1, 2, 1, 2, 1),
                ])
            original = database.read_bytes()
            actual = list(exporter.database_bars(database, ["ABC"], "2026-08-28", 1))
            self.assertEqual(len(actual), 1)
            ticker, bars = actual[0]
            self.assertEqual(ticker, "ABC")
            self.assertEqual(bars, [{"time": "2026-08-28", "open": 11.0, "high": 11.5, "low": 11.0, "close": 11.5, "volume": 200}])
            self.assertEqual(database.read_bytes(), original)

    def test_finished_fixture_exports_api_models_and_no_source_mutations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "source", root / "output"
            report = source / "reports" / "2026-08-28"
            report.mkdir(parents=True)
            files = {
                "candidates.json": [{"ticker": "ABC", "score": 75, "price": 11.5, "primary_setup": "long_base_launch", "setups": {}, "actionability": "watch"}],
                "excluded.json": [], "stages.json": [{"ticker": "ABC", "stage": 1, "price": 11.5}],
                "ranked.json": [], "run_metadata.json": {"created_at": "2026-08-28T21:00:00Z", "data_status": "OK", "partial": True, "release_eligible": False},
            }
            for name, payload in files.items():
                (report / name).write_text(json.dumps(payload), encoding="utf-8")
            before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
            database = root / "market-copy.duckdb"
            with duckdb.connect(str(database)) as connection:
                connection.execute("CREATE TABLE ohlcv_daily(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT)")
                connection.execute("INSERT INTO ohlcv_daily VALUES('ABC', DATE '2026-08-28', 11, 12, 10, 11.5, 200)")
            manifest = exporter.export_snapshot(source, output, database, ["2026-08-28"], None)
            dest = output / "data" / "runs" / "2026-08-28"
            api = exporter.load_api(source)
            self.assertEqual(read_payload(dest / "candidates.json.gz"), [r.model_dump(mode="json") for r in api.get_candidates("2026-08-28")])
            self.assertEqual(read_payload(dest / "details" / "ABC.json.gz"), api.get_candidate_detail("2026-08-28", "ABC").model_dump(mode="json"))
            self.assertEqual(read_payload(dest / "ohlcv" / "SPY.json.gz"), [])
            self.assertTrue(manifest["sourcePartial"])
            self.assertFalse(manifest["sourceReleaseEligible"])
            self.assertEqual(manifest["marketDataDate"], "2026-08-28")
            self.assertEqual(manifest["chartCoverage"]["2026-08-28"]["missingCharts"], ["QQQ", "SPY"])
            self.assertEqual({p: p.read_bytes() for p in source.rglob("*") if p.is_file()}, before)

    def test_cloud_seed_retains_actual_basis_and_tuple_prices_without_future_bars(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            report = source / "reports" / "2026-08-28"
            report.mkdir(parents=True)
            (report / "candidates.json").write_text(json.dumps([{"ticker": "ABC", "score": 50}]), encoding="utf-8")
            (report / "run_metadata.json").write_text(json.dumps({"created_at": "2026-08-28T21:00:00Z"}), encoding="utf-8")
            database = root / "copy.duckdb"
            with duckdb.connect(str(database)) as connection:
                connection.execute("CREATE TABLE ohlcv_daily(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT, basis VARCHAR)")
                connection.execute("INSERT INTO ohlcv_daily VALUES('ABC',DATE '2026-08-28',10,11,9,10.5,120,'split_only'),('ABC',DATE '2026-08-31',99,100,98,99,900,'split_only')")
            before = database.read_bytes()
            destination = root / "private-seed"
            seed = exporter.export_market_seed(exporter.load_api(source), source, database, "2026-08-28", destination)
            self.assertEqual(seed["priceBasis"], "split_only")
            self.assertEqual(seed["totalBars"], 1)
            self.assertEqual(read_payload(destination / "daily" / "ABC.json.gz")["bars"], [["2026-08-28", 10.0, 11.0, 9.0, 10.5, 120]])
            self.assertEqual(database.read_bytes(), before)


    def test_fresh_split_only_cache_recovers_stale_chart_only_when_prices_match(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ABC.parquet"
            data = pd.DataFrame({
                "date": pd.to_datetime(["2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13"]),
                "open": [10.0, 10.1, 10.2, 10.3],
                "high": [10.5, 10.6, 10.7, 10.8],
                "low": [9.8, 9.9, 10.0, 10.1],
                "close": [10.2, 10.3, 10.4, 10.5],
                "volume": [100, 110, 120, 130],
            })
            api = SimpleNamespace(
                _resolve_ohlcv_path=lambda ticker, provider: path,
                clean_ohlcv_for_serving=lambda df: df,
            )
            old = [{"time": d, "close": c} for d, c in zip(
                ["2026-10-08", "2026-10-09", "2026-10-12"], [10.2, 10.3, 10.4]
            )]

            def write_cache(adjusted=False, frame=data):
                table = pa.Table.from_pandas(frame, preserve_index=False)
                table = table.replace_schema_metadata({
                    b"scout_meta": json.dumps({"adjusted": adjusted}).encode("utf-8")
                })
                pq.write_table(table, path)

            write_cache()
            recovered = exporter.verified_fresh_local_bars(api, "ABC", "2026-10-13", old, 10)
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered[-1]["time"], "2026-10-13")
            self.assertEqual(recovered[-1]["close"], 10.5)

            write_cache(adjusted=True)
            self.assertIsNone(exporter.verified_fresh_local_bars(api, "ABC", "2026-10-13", old, 10))
            write_cache(frame=data.iloc[:-1].copy())
            self.assertIsNone(exporter.verified_fresh_local_bars(api, "ABC", "2026-10-13", old, 10))
            altered = data.copy()
            altered.loc[altered["date"] == pd.Timestamp("2026-10-09"), "close"] = 13.0
            write_cache(frame=altered)
            self.assertIsNone(exporter.verified_fresh_local_bars(api, "ABC", "2026-10-13", old, 10))

            write_cache()
            self.assertIsNone(exporter.verified_fresh_local_bars(api, "ABC", "2026-10-12", old, 10))
            path.unlink()
            self.assertIsNone(exporter.verified_fresh_local_bars(api, "ABC", "2026-10-13", old, 10))


if __name__ == "__main__":
    unittest.main()
