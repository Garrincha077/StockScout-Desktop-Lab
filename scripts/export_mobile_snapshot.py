"""Export finished reports for the isolated, read-only desktop mobile frontend.

No scanner, provider, AI, notifications, configuration writer or live API runs.
The original API's response transformations are reused from THIS checkout;
market history comes only from a read-only database COPY or existing parquets.
"""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import math
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "stockscout-desktop-mobile/v1"
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,15}$")
SECRET_KEY_RE = re.compile(r"(?:api[_-]?key|secret|password|credential|auth[_-]?token|access[_-]?token|telegram[_-]?(?:token|chat)|private[_-]?key)", re.I)
PRIVATE_KEYS = {"watchlists", "drawings", "alerts", "alert_events", "settings_project"}
SYSTEM_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/][^\n\r\"<>]*|/Users/[^\n\r\"<>]*|/home/[^\n\r\"<>]*)")


def ticker_file(ticker: str) -> str:
    return "_" + ticker if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", ticker, re.I) else ticker


def clean_public(value: Any) -> Any:
    """Keep financial fields; strip credentials, personal stores and host paths."""
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        return {
            str(k): clean_public(v) for k, v in value.items()
            if not SECRET_KEY_RE.search(str(k)) and str(k).lower() not in PRIVATE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [clean_public(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return SYSTEM_PATH_RE.sub("[local path removed]", value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def write_payload(path: Path, value: Any, *, compressed: bool = True) -> int:
    """Atomic JSON publication; reproducible gzip contains no local filename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    destination = path.with_name(path.name + ".gz") if compressed else path
    temporary = destination.with_name(destination.name + ".tmp")
    payload = json.dumps(clean_public(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if compressed:
        with temporary.open("wb") as stream:
            with gzip.GzipFile(filename="", mode="wb", fileobj=stream, compresslevel=9, mtime=0) as archive:
                archive.write(payload)
    else:
        temporary.write_bytes(payload)
    temporary.replace(destination)
    return destination.stat().st_size


def load_api(source_root: Path):
    """Only report-read/pure helpers are reachable; reject provider side effects."""
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    spec = importlib.util.spec_from_file_location("mobile_export_source_api", PROJECT_ROOT / "api" / "main.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Isolated API module unavailable")
    api = importlib.util.module_from_spec(spec)
    # Pydantic resolves postponed TradePlan annotations through sys.modules.
    sys.modules[spec.name] = api
    spec.loader.exec_module(api)
    api.REPORTS_DIR = source_root / "reports"
    api.CACHE_DIR = source_root / "data" / "cache"
    api.GROUP_HISTORY_PATH = source_root / "data" / "group_history.parquet"
    api.IPO_CACHE_PATH = source_root / "data" / "ipo_cache.parquet"
    # ETF detail needs only project_root. Do not load source config/.env.
    api._api_settings = lambda: SimpleNamespace(project_root=source_root)
    # The original ETF fallback parses its cohort for each detail request.
    # Cache only that immutable artifact while retaining the exact API mapping.
    etf_path = source_root / "data" / "etf_stages.json"
    if etf_path.exists():
        etf_text = etf_path.read_text(encoding="utf-8")
        etf_payload = json.loads(etf_text)
        api.json = SimpleNamespace(
            loads=lambda text: etf_payload if text == etf_text else json.loads(text),
            dumps=json.dumps, JSONDecodeError=json.JSONDecodeError,
        )

    def forbidden(*args, **kwargs):
        raise RuntimeError("Live provider/API side effects are forbidden in snapshot export")

    for name in ("get_ohlcv", "_ensure_min_history", "_api_yf_provider", "_api_market_store", "_api_cache", "_write_json", "_write_env_file"):
        setattr(api, name, forbidden)
    return api


def latest_finished_run(api) -> str:
    """Select by API metadata ordering without loading every historical report."""
    runs = []
    for path in api.REPORTS_DIR.iterdir():
        if not path.is_dir() or not (path / "candidates.json").exists():
            continue
        try:
            meta = api.normalize_run_metadata(path)
        except ValueError:
            continue
        if str(meta.get("data_status", "")).upper() != "FAILED":
            runs.append(meta)
    runs.sort(key=lambda r: (str(r.get("created_at", "")), str(r["base_date"]), int(r["version"])), reverse=True)
    for row in runs:
        run_id = str(row["run_id"])
        if api._load_candidates(run_id):
            return run_id
    raise ValueError("No finished, nonempty candidate report found")


def run_summary(api, run_id: str) -> dict:
    meta = api.normalize_run_metadata(api._run_dir(run_id))
    return api.RunSummary(
        date=run_id, run_id=run_id, base_date=meta["base_date"],
        version=meta["version"], is_original=meta["is_original"],
        display_label=meta["display_label"], created_at=meta["created_at"],
        candidates_count=len(api._load_candidates(run_id)),
        excluded_count=len(api._load_excluded(run_id)),
        has_ai=(api._run_dir(run_id) / "ranked.json").exists(),
    ).model_dump(mode="json")


def export_tables(api, run_id: str, destination: Path) -> dict:
    summary = run_summary(api, run_id)
    payloads = {
        "candidates": api.get_candidates(run_id), "excluded": api.get_excluded(run_id),
        "focus": api.get_focus(run_id, limit=200), "stages": api.get_stages(run_id),
        "groups": api.get_groups(run_id), "returns": api.get_returns(run_id),
        "stats": api.get_run_stats(run_id), "ipos": api.get_ipos(run_id),
    }
    for name, payload in payloads.items():
        write_payload(destination / f"{name}.json", payload)
    for item in payloads["ipos"]["years"]:
        year = str(item["year"])
        write_payload(destination / "ipos" / f"{year}.json", api.get_ipos_for_year(run_id, year))
    return summary


def common_artifacts(api, source_root: Path, output: Path, base_date: str) -> dict:
    from stock_scout.reporting.group_history import build_history_series, load_group_history

    etf_path = source_root / "data" / "etf_stages.json"
    etfs = {"as_of": None, "count": 0, "total": 0, "rows": []}
    if etf_path.exists():
        artifact = json.loads(etf_path.read_text(encoding="utf-8"))
        # API defaults to plain ETFs; preserve ALL rows for the adapter's filters.
        rows = artifact.get("rows") or []
        etfs = {"as_of": artifact.get("as_of"), "count": len(rows), "total": artifact.get("count", len(rows)), "rows": rows}
    write_payload(output / "data" / "common" / "etfs.json", etfs)
    hist = load_group_history(api.GROUP_HISTORY_PATH)
    if not hist.empty:
        hist = hist[hist["date"].astype(str) <= base_date]
    history = {
        level: {window: build_history_series(hist, level, range_key=window)
                for window in ("scan", "1m", "3m", "6m", "ytd", "1y")}
        for level in ("sector", "industry")
    }
    write_payload(output / "data" / "common" / "group-history.json", history)
    return etfs


def export_universe(api, run_id: str, etfs: dict) -> list[str]:
    rows = [*api._load_candidates(run_id), *api._load_excluded(run_id), *api._load_stages(run_id), *etfs["rows"]]
    tickers = {str(row.get("ticker", "")).upper() for row in rows}
    tickers.update({"SPY", "QQQ"})
    invalid = sorted(t for t in tickers if not TICKER_RE.fullmatch(t))
    if invalid:
        raise ValueError(f"Unsupported exported ticker names: {invalid[:5]}")
    return sorted(tickers)


def database_bars(database: Path, tickers: list[str], base_date: str, bar_limit: int) -> Iterator[tuple[str, list[dict]]]:
    """Join explicit exported universe; cap at the report date, never today."""
    import duckdb
    import pandas as pd

    with duckdb.connect(str(database), read_only=True) as connection:
        connection.register("exported_scanned_universe", pd.DataFrame({"ticker": tickers}))
        # Pure SELECT on the copied store: no DDL, repairs, imports or backfill.
        # Cleaning matches clean_ohlcv_for_serving, with original price values.
        query = """
            SELECT ticker, date, open, greatest(high, open, close) AS high,
                   least(low, open, close) AS low, close, volume
            FROM (
                SELECT o.*, row_number() OVER (PARTITION BY o.ticker ORDER BY o.date DESC) AS bars_ago
                FROM ohlcv_daily o INNER JOIN exported_scanned_universe u USING (ticker)
                WHERE o.date <= CAST(? AS DATE) AND o.date >= DATE '1900-01-01'
                  AND o.date <> DATE '1970-01-01'
                  AND isfinite(o.open) AND isfinite(o.high) AND isfinite(o.low) AND isfinite(o.close)
                  AND o.open > 0 AND o.high > 0 AND o.low > 0 AND o.close > 0
            ) WHERE bars_ago <= ? ORDER BY ticker, date
        """
        result = connection.execute(query, [base_date, bar_limit])
        current = None
        bars = []
        while batch := result.fetchmany(25000):
            for ticker, timestamp, opening, high, low, closing, volume in batch:
                if current is not None and ticker != current:
                    yield current, bars
                    bars = []
                current = ticker
                bars.append({"time": timestamp.isoformat(), "open": float(opening), "high": float(high), "low": float(low), "close": float(closing), "volume": int(volume) if volume is not None else 0})
        if current is not None:
            yield current, bars


def parquet_bars(api, ticker: str, base_date: str, bar_limit: int) -> list[dict]:
    import pandas as pd

    path = api._resolve_ohlcv_path(ticker, None)
    if path is None:
        return []
    frame = api.clean_ohlcv_for_serving(pd.read_parquet(path))
    frame = frame[frame["date"] <= pd.Timestamp(base_date)].tail(bar_limit)
    return [{"time": row["date"].date().isoformat(), "open": float(row["open"]), "high": float(row["high"]), "low": float(row["low"]), "close": float(row["close"]), "volume": float(row["volume"]) if pd.notna(row.get("volume")) else 0} for _, row in frame.iterrows()]


def source_commit(source_root: Path) -> str:
    result = subprocess.run(["git", "-C", str(source_root), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else "unavailable"


def export_market_seed(api, source_root: Path, database: Path, run_id: str, destination: Path, bar_limit: int = 2530) -> dict:
    """Private cloud warm start; tuple payloads stay outside the deployed web."""
    import duckdb
    import pandas as pd

    validate_paths(source_root, destination, database)
    if destination.is_relative_to(PROJECT_ROOT / "web"):
        raise ValueError("Private market seed must be outside the deployable web checkout")
    etf_path = source_root / "data" / "etf_stages.json"
    etfs = json.loads(etf_path.read_text(encoding="utf-8")) if etf_path.exists() else {"rows": []}
    tickers = export_universe(api, run_id, etfs)
    base_date = api.normalize_run_metadata(api._run_dir(run_id))["base_date"]
    with duckdb.connect(str(database), read_only=True) as connection:
        connection.register("exported_scanned_universe", pd.DataFrame({"ticker": tickers}))
        bases = connection.execute("SELECT DISTINCT basis FROM ohlcv_daily INNER JOIN exported_scanned_universe USING(ticker) WHERE date <= CAST(? AS DATE)", [base_date]).fetchall()
    if len(bases) != 1 or bases[0][0] not in {"split_only", "split_div"}:
        raise ValueError("Market seed requires one measured, supported price basis")
    basis = bases[0][0]
    available, total_bars = [], 0
    for ticker, bars in database_bars(database, tickers, base_date, bar_limit):
        tuples = [[b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in bars]
        write_payload(destination / "daily" / f"{ticker_file(ticker)}.json", {"ticker": ticker, "basis": basis, "asOf": base_date, "bars": tuples})
        available.append(ticker)
        total_bars += len(bars)
    manifest = {"schemaVersion": "stockscout-market-seed/v1", "asOf": base_date, "sourceCommit": source_commit(source_root), "priceBasis": basis, "barLimit": bar_limit, "fields": ["date", "open", "high", "low", "close", "volume"], "tickers": available, "missingTickers": sorted(set(tickers) - set(available)), "totalBars": total_bars, "compression": "gzip", "totalDataBytes": sum(p.stat().st_size for p in (destination / "daily").glob("*.json.gz"))}
    write_payload(destination / "manifest.json", manifest, compressed=False)
    return manifest


def validate_paths(source_root: Path, output: Path, database: Path | None) -> None:
    if output == source_root or output.is_relative_to(source_root):
        raise ValueError("Output must be outside the read-only source checkout")
    if database is not None and database.is_relative_to(source_root):
        raise ValueError("Use a COPY of the source database outside the original checkout")
    if database is not None and (output == database or database.is_relative_to(output)):
        raise ValueError("Database must stay outside the deployable snapshot output")
    if database is not None and not database.is_file():
        raise ValueError("Copied market database not found")


def export_snapshot(source_root: Path, output: Path, database: Path | None, run_ids: list[str], comparison_run: str | None, bar_limit: int = 1265) -> dict:
    validate_paths(source_root, output, database)
    api = load_api(source_root)
    if not run_ids:
        run_ids = [latest_finished_run(api)]
    run_ids = [api._resolve_run_id(r) for r in run_ids]
    summaries = []
    coverage = {}
    primary_date = api.normalize_run_metadata(api._run_dir(run_ids[0]))["base_date"]
    etfs = common_artifacts(api, source_root, output, primary_date)
    for run_id in run_ids:
        destination = output / "data" / "runs" / run_id
        summary = export_tables(api, run_id, destination)
        base_date = summary["base_date"]
        tickers = export_universe(api, run_id, etfs)
        for ticker in tickers:
            try:
                detail = api.get_candidate_detail(run_id, ticker)
            except api.HTTPException as error:
                if error.status_code == 404 and ticker in {"SPY", "QQQ"}:
                    continue
                raise
            write_payload(destination / "details" / f"{ticker_file(ticker)}.json", detail)
        charts = {}
        if database is not None:
            for ticker, bars in database_bars(database, tickers, base_date, bar_limit):
                write_payload(destination / "ohlcv" / f"{ticker_file(ticker)}.json", bars)
                charts[ticker] = {"bars": len(bars), "firstDate": bars[0]["time"], "lastDate": bars[-1]["time"], "source": "market-store-copy"}
        missing = []
        for ticker in tickers:
            if ticker in charts:
                continue
            bars = parquet_bars(api, ticker, base_date, bar_limit)
            write_payload(destination / "ohlcv" / f"{ticker_file(ticker)}.json", bars)
            if bars:
                charts[ticker] = {"bars": len(bars), "firstDate": bars[0]["time"], "lastDate": bars[-1]["time"], "source": "existing-local-parquet"}
            else:
                missing.append(ticker)
        record = {"requestedCharts": len(tickers), "availableCharts": len(charts), "missingCharts": missing,
                  "staleCharts": sorted(t for t, item in charts.items() if item["lastDate"] < base_date),
                  "shortHistoryCharts": sum(item["bars"] < bar_limit for item in charts.values()),
                  "totalBars": sum(x["bars"] for x in charts.values()), "barLimit": bar_limit, "chartAsOf": base_date, "charts": charts}
        write_payload(destination / "chart-coverage.json", record)
        coverage[run_id] = {k: v for k, v in record.items() if k != "charts"}
        summary.update({"chart_available": True, "detail_available": True})
        summaries.append(summary)
        print(json.dumps({"run": run_id, "candidates": summary["candidates_count"], "charts": len(charts), "missing": len(missing)}, separators=(",", ":")), flush=True)
    comparison = None
    if comparison_run:
        comparison = api._resolve_run_id(comparison_run)
        if comparison not in run_ids:
            summary = export_tables(api, comparison, output / "data" / "runs" / comparison)
            summary.update({"chart_available": False, "detail_available": False})
            summaries.append(summary)
        write_payload(output / "data" / "runs" / run_ids[0] / "diff.json", api.get_diff(run_ids[0], vs=comparison))
    summaries.sort(key=lambda x: (x["created_at"], x["base_date"], x["version"]), reverse=True)
    stats = api.get_run_stats(run_ids[0])
    data_bytes = sum(path.stat().st_size for path in (output / "data").rglob("*") if path.is_file())
    manifest = {
        "schemaVersion": SCHEMA_VERSION, "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sourceCommit": source_commit(source_root), "runs": summaries,
        "latestRun": run_ids[0], "marketDataDate": primary_date,
        "chartHistoryYears": round(bar_limit / 253, 2), "chartBarLimit": bar_limit,
        "compression": "gzip", "dataDirectory": "data", "totalDataBytes": data_bytes,
        "chartCoverage": coverage, "etfAsOf": etfs["as_of"],
        "comparisonRun": comparison, "sourcePartial": bool(stats.get("partial", False)),
        "sourceReleaseEligible": stats.get("release_eligible"),
        "readOnly": True, "liveProviderCalls": False,
        "personalStateIncluded": False,
    }
    write_payload(output / "manifest.json", manifest, compressed=False)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path, help="Finished scanner checkout/reports source, read-only")
    parser.add_argument("--market-db", type=Path, help="Copied market.duckdb outside source/output; opened read-only")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "web" / "snapshot-data")
    parser.add_argument("--run", action="append", default=[], help="Finished run ID; repeat for full runs (default: latest)")
    parser.add_argument("--comparison-run", help="Prior tables and diff only; no prior charts/details")
    parser.add_argument("--bar-limit", type=int, default=1265, help="Daily history maximum per ticker, always capped at run date")
    parser.add_argument("--seed-output", type=Path, help="Optional private warm-start cache outside web; separate 2530-bar gzip tuples")
    parser.add_argument("--seed-only", action="store_true", help="Only export the private market seed, without rebuilding UI responses")
    args = parser.parse_args()
    if args.bar_limit < 1:
        parser.error("--bar-limit must be positive")
    if args.seed_only and not args.seed_output:
        parser.error("--seed-only requires --seed-output")
    if args.seed_output and not args.market_db:
        parser.error("--seed-output requires a copied --market-db")
    source_root = args.source_root.resolve()
    database = args.market_db.resolve() if args.market_db else None
    if not args.seed_only:
        manifest = export_snapshot(source_root, args.output.resolve(), database, args.run, args.comparison_run, args.bar_limit)
        print(json.dumps({k: manifest[k] for k in ("schemaVersion", "latestRun", "marketDataDate", "totalDataBytes", "sourcePartial", "etfAsOf")}, separators=(",", ":")), flush=True)
    if args.seed_output:
        api = load_api(source_root)
        run_id = api._resolve_run_id(args.run[0]) if args.run else latest_finished_run(api)
        seed = export_market_seed(api, source_root, database, run_id, args.seed_output.resolve())
        print(json.dumps({k: seed[k] for k in ("schemaVersion", "asOf", "priceBasis", "totalBars", "totalDataBytes")}, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
