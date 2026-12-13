"""Derive Preferred MA v1 for the latest report without rewriting it.

Usage:
    PYTHONPATH=src .venv/Scripts/python.exe scripts/backfill_latest_ma_cluster_preferred.py --no-notify
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

from stock_scout.data.market_store import MarketDataStore
from stock_scout.reporting.runs import report_dir_for_run_id, resolve_run_id
from stock_scout.research.sidecar import write_preferred_sidecar
from stock_scout.setups.ma_cluster_volume_breakout import MAClusterVolumeBreakoutDetector

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
STORE = ROOT / "data" / "market" / "market.duckdb"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(run_id: str = "latest", *, chunk_size: int = 250) -> dict:
    resolved = resolve_run_id(REPORTS, run_id)
    run_dir = report_dir_for_run_id(REPORTS, resolved)
    candidates_path = run_dir / "candidates.json"
    before_hash = _sha256(candidates_path)
    candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
    if not isinstance(candidates, list):
        raise ValueError("candidates.json must contain a list")
    by_ticker = {
        str(row.get("ticker") or "").upper(): row
        for row in candidates
        if isinstance(row, dict) and row.get("ticker")
    }
    as_of = date.fromisoformat(str(resolved)[:10])
    start = as_of - timedelta(days=4000)
    profiles: dict[str, dict] = {}
    store = MarketDataStore(STORE, read_only=True, lock_timeout_seconds=0)
    try:
        tickers = list(by_ticker)
        for offset in range(0, len(tickers), max(1, int(chunk_size))):
            chunk = tickers[offset : offset + max(1, int(chunk_size))]
            frames = store.read_ohlcv_bulk(chunk, start=start, end=as_of, chunk_size=len(chunk))
            for ticker in chunk:
                daily = frames.get(ticker)
                if daily is None or daily.empty:
                    continue
                result = MAClusterVolumeBreakoutDetector().detect(
                    daily,
                    features={**by_ticker[ticker], "ticker": ticker},
                )
                profile = result.raw_features.get("ma_cluster_research_profile")
                if isinstance(profile, dict):
                    profiles[ticker] = profile
    finally:
        store.close()
    after_hash = _sha256(candidates_path)
    if before_hash != after_hash:
        raise RuntimeError("candidates.json changed during backfill; sidecar was not written")
    payload = {
        "version": 1,
        "run_id": resolved,
        "candidate_sha256": before_hash,
        "candidate_count": len(candidates),
        "profile_count": len(profiles),
        "profiles": profiles,
    }
    path = write_preferred_sidecar(run_dir, payload)
    return {"path": str(path), **{key: payload[key] for key in ("run_id", "candidate_count", "profile_count", "candidate_sha256")}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="latest")
    parser.add_argument("--chunk-size", type=int, default=250)
    parser.add_argument("--no-notify", action="store_true")
    args = parser.parse_args()
    if not args.no_notify:
        parser.error("--no-notify is required; this command never sends notifications")
    print(json.dumps(run(args.run, chunk_size=args.chunk_size), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
