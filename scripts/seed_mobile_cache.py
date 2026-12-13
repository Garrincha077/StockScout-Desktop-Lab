"""Initialize this repo's private cache from the immutable bootstrap seed."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

import pandas as pd

from stock_scout.config.loader import load_config
from stock_scout.data.cache import ParquetCache
from stock_scout.data.market_store import MarketDataStore, market_store_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=Path, default=Path("bootstrap-cache"))
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    args = parser.parse_args()
    settings = load_config(args.config)
    target = market_store_path(settings)
    if target.exists():
        print("Independent market cache already exists; bootstrap skipped.")
        return
    manifest_path = args.seed / "manifest.json"
    if not manifest_path.exists():
        print("No bootstrap seed; independent scan will populate its cache from providers.")
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schemaVersion") != "stockscout-market-seed/v1" or manifest.get("priceBasis") != "split_only":
        raise ValueError("unsupported_seed_basis")
    cache = ParquetCache(settings.project_root / settings.cache.base_dir)
    count = bars_count = 0
    store = MarketDataStore(target)
    try:
        for filename in sorted((args.seed / "daily").glob("*.json.gz")):
            payload = json.loads(gzip.decompress(filename.read_bytes()))
            if payload.get("basis") != "split_only":
                raise ValueError("mixed_seed_basis")
            ticker = payload["ticker"]
            frame = pd.DataFrame(payload["bars"], columns=["date", "open", "high", "low", "close", "volume"])
            if frame.empty:
                continue
            frame["date"] = pd.to_datetime(frame["date"])
            frame = frame.set_index("date").sort_index()
            frame = frame.loc[:payload["asOf"]]
            store.upsert_ohlcv(ticker, frame, "desktop-bootstrap", adjusted=False)
            cache.write(frame, "yfinance", ticker, "daily", adjusted=False, quality_status="BOOTSTRAP")
            weekly = frame.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
            cache.write(weekly, "yfinance", ticker, "weekly", adjusted=False, quality_status="BOOTSTRAP")
            count += 1
            bars_count += len(frame)
            if count % 500 == 0:
                print(f"Seeded {count} tickers", flush=True)
    finally:
        store.close()
    print(json.dumps({"seededTickers": count, "seededBars": bars_count, "basis": "split_only"}))


if __name__ == "__main__":
    main()
