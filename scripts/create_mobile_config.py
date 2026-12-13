"""Copy analytical settings while creating an independent, keyless cloud runtime."""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from stock_scout.config.schema import Settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = yaml.safe_load(args.source.read_text(encoding="utf-8")) or {}
    settings = Settings(**source)
    runtime = {
        "project_root", "providers", "ibkr", "alpaca", "tiingo", "fmp", "yfinance",
        "cache", "marketdata", "fetch", "ai_ranker", "reports", "logging", "automation",
        "alerts", "validation",
    }
    config = settings.model_dump(mode="json", exclude=runtime)
    config.update({
        "providers": {
            "primary_data_provider": "yfinance", "secondary_validation_provider": None,
            "broker_provider": None, "fallback_provider": "stooq",
            "tertiary_fallback_provider": None, "sector_provider": None,
            "deep_history_provider": "stooq",
        },
        "ibkr": {"enabled": False}, "alpaca": {"enabled": False},
        "tiingo": {"enabled": False}, "fmp": {"enabled": False,
            "sector_enrich_from_profiles": False, "sector_enrich_max_new_per_run": 0},
        "yfinance": {"enabled": True, "max_workers": 4, "batch_size": 20,
            "requests_per_second": 1.5, "retry_attempts": 2,
            "request_timeout_seconds": 30, "bulk_threads": 2},
        "cache": {"base_dir": "data/cache", "daily_history_years": 10,
            "weekly_history_years": 10, "max_staleness_days": 14},
        "marketdata": {"enabled": True, "base_dir": "data/market",
            "duckdb_file": "market.duckdb", "scan_local_first": True,
            "scan_provider_fallback": True, "chart_provider_backfill": False,
            "price_basis": "split_only", "refresh_mode": "network"},
        "fetch": {"health_precheck": True, "per_ticker_timeout_seconds": 90},
        "ai_ranker": {"enabled": False, "provider": "none", "fallback_chain": []},
        "validation": {"enabled": False},
        "reports": {"output_dir": "reports", "output_json": True,
            "output_csv": False, "output_markdown": True,
            "send_email": False, "send_telegram": False},
        "alerts": {"enabled": False, "telegram": False},
        "automation": {"enabled": False, "run_ai": False, "power_action": "None"},
        "logging": {"level": "INFO", "log_file": "logs/mobile-scan.log"},
    })
    validated = Settings(**config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"Independent configuration written; {len(config)} sections, AI and notifications disabled.")
    assert validated.providers.broker_provider is None


if __name__ == "__main__":
    main()
