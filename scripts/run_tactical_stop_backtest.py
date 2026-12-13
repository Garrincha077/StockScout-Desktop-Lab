"""Run the locked entry-ready tactical-stop comparison on a copied DuckDB.

Example:

  PYTHONPATH=src .venv/Scripts/python.exe scripts/run_tactical_stop_backtest.py \
      --config config/backtest_tactical_stops_20260802.yaml \
      --is-cache reports_benchmark/deep_2026/n1.json.gz \
      --is-path reports_benchmark/deep_2026/n1.paths.json.gz \
      --is-cache reports_benchmark/deep_2026/n2.json.gz \
      --is-path reports_benchmark/deep_2026/n2.paths.json.gz \
      --oos-cache reports_benchmark/deep_2026/n3.json.gz \
      --oos-path reports_benchmark/deep_2026/n3.paths.json.gz \
      --out reports_benchmark/tactical_stops_20260802

The cache fixes historical signals and primary setup identity.  This runner
replays just that primary detector to restore raw trigger/invalidation levels
that cache version 1 did not preserve.  It never scans, ranks, writes market
data, calls a provider or changes production stops.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from stock_scout.backtest.signal_cache import read_cache
from stock_scout.backtest.tactical_stops import (
    build_tactical_stop_report,
    markdown_report,
    stop_levels,
)
from stock_scout.config.loader import load_config
from stock_scout.data.market_store import MarketDataStore, market_store_path
from stock_scout.pipeline.enrich import compute_indicators, latest_features
from stock_scout.pipeline.regime import compute_regime
from stock_scout.scoring.trade_plan import calculate_trade_plan
from stock_scout.setups.accumulation_base import AccumulationBaseDetector
from stock_scout.setups.crash_base_stage1 import CrashBaseStage1Detector
from stock_scout.setups.ema_cross import EMACrossDetector
from stock_scout.setups.ema_stack_launch import EMAStackLaunchDetector
from stock_scout.setups.glb import GLBDetector
from stock_scout.setups.guppy import GuppyDetector
from stock_scout.setups.high_rs import HighRSDetector
from stock_scout.setups.long_base_launch import LongBaseLaunchDetector
from stock_scout.setups.minervini import MinerviniDetector
from stock_scout.setups.rwb_squeeze_thrust import RWBSqueezeThrustDetector
from stock_scout.setups.tight_breakout import TightBreakoutDetector
from stock_scout.setups.weinstein import WeinsteinDetector

ENTRY_CLOSE_TOLERANCE = 0.001  # 10 bp; rejects the known split-basis seams.
RAW_REL_TOLERANCE = 1e-4
RAW_ABS_TOLERANCE = 1e-4


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _values_match(saved: Any, replayed: Any) -> bool:
    """Compare archived primary raw features without requiring new keys to match."""
    if isinstance(saved, bool) or isinstance(replayed, bool):
        return saved is replayed
    saved_number, replayed_number = _finite(saved), _finite(replayed)
    if saved_number is not None or replayed_number is not None:
        return (
            saved_number is not None
            and replayed_number is not None
            and math.isclose(saved_number, replayed_number, rel_tol=RAW_REL_TOLERANCE, abs_tol=RAW_ABS_TOLERANCE)
        )
    if isinstance(saved, Mapping) and isinstance(replayed, Mapping):
        return all(key in replayed and _values_match(value, replayed[key]) for key, value in saved.items())
    if isinstance(saved, Sequence) and not isinstance(saved, str) and isinstance(replayed, Sequence) and not isinstance(replayed, str):
        return len(saved) == len(replayed) and all(_values_match(left, right) for left, right in zip(saved, replayed, strict=True))
    return saved == replayed


def _raw_mismatch_keys(saved: Mapping[str, Any], replayed: Mapping[str, Any]) -> list[str]:
    return [key for key, value in saved.items() if key not in replayed or not _values_match(value, replayed[key])]


class CopiedMarket:
    """Read-only daily/weekly access whose configured path must be non-live."""

    def __init__(self, settings) -> None:
        self.settings = settings
        self.path = market_store_path(settings).resolve()
        self.store = MarketDataStore.from_settings(settings, read_only=True, lock_timeout_seconds=30.0)
        self._spy_daily: pd.DataFrame | None = None

    def daily(self, ticker: str) -> pd.DataFrame | None:
        symbol = str(ticker).upper()
        if symbol == "SPY" and self._spy_daily is not None:
            return self._spy_daily
        frame = self.store.read_ohlcv(symbol)
        if frame is None or frame.empty:
            return None
        out = frame.copy()
        if "date" in out.columns:
            out["date"] = pd.to_datetime(out["date"])
            out = out.set_index("date")
        out = out.sort_index()
        out = out[~out.index.duplicated(keep="last")]
        if symbol == "SPY":
            self._spy_daily = out
        return out

    @staticmethod
    def weekly_from_daily(daily: pd.DataFrame | None) -> pd.DataFrame | None:
        if daily is None or daily.empty:
            return None
        return daily.resample("W-FRI").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna(subset=["close"])

    def close(self) -> None:
        self.store.close()


DetectorFactory = Callable[[Any], Any]
DETECTORS: dict[str, DetectorFactory] = {
    "glb": lambda settings: GLBDetector(settings.setups.glb),
    "minervini": lambda settings: MinerviniDetector(settings.setups.minervini),
    "tight_breakout": lambda settings: TightBreakoutDetector(settings.setups.tight_breakout),
    "weinstein": lambda settings: WeinsteinDetector(settings.setups.weinstein),
    "high_rs": lambda settings: HighRSDetector(settings.setups.high_rs),
    "ema_cross": lambda settings: EMACrossDetector(settings.setups.ema_cross),
    "guppy": lambda settings: GuppyDetector(settings.setups.guppy),
    "rwb_squeeze_thrust": lambda settings: RWBSqueezeThrustDetector(settings.setups.rwb_squeeze_thrust),
    "ema_stack_launch": lambda settings: EMAStackLaunchDetector(settings.setups.ema_stack_launch),
    "accumulation_base": lambda settings: AccumulationBaseDetector(settings.setups.accumulation),
    "long_base_launch": lambda settings: LongBaseLaunchDetector(settings.setups.long_base_launch),
    "crash_base_stage1": lambda settings: CrashBaseStage1Detector(settings.setups.crash_base_stage1),
}


def _weekly_sma30(weekly_through_signal: pd.DataFrame | None) -> float | None:
    if weekly_through_signal is None or len(weekly_through_signal) < 30:
        return None
    value = weekly_through_signal["close"].rolling(30).mean().iloc[-1]
    return _finite(value)


def _extension_atr(entry: float, reference: float | None, atr20: Any) -> float | None:
    """Return an explanatory existing-level extension without inventing a level."""
    atr = _finite(atr20)
    if reference is None or atr is None or atr <= 0:
        return None
    return _finite((entry - reference) / atr)


def _nearest_existing_ma_support(
    *, entry: float, features: Mapping[str, Any], completed_weekly_sma30: float | None
) -> float | None:
    """Highest signal-date trend MA below entry, for attribution only."""
    levels = [
        _finite(features.get(name))
        for name in ("sma50", "sma150", "sma200")
    ]
    levels.append(completed_weekly_sma30)
    supports = [level for level in levels if level is not None and 0 < level < entry]
    return max(supports) if supports else None


class PrimaryReplayer:
    """Restore a cached primary result on copied bars, without rescoring it."""

    def __init__(self, settings, market: CopiedMarket) -> None:
        self.settings = settings
        self.market = market
        spy = market.daily("SPY")
        if spy is None or spy.empty:
            raise ValueError("copied DuckDB has no SPY daily history")
        self.spy_daily = spy
        self.spy_close = spy["close"]
        self.qqq_daily = market.daily("QQQ")
        self._regime_by_date: dict[str, str] = {}
        self.detectors = {name: factory(settings) for name, factory in DETECTORS.items()}

    def regime_state(self, as_of: pd.Timestamp) -> str:
        """Reconstruct the existing SPY/QQQ regime using no future bars."""
        key = as_of.date().isoformat()
        cached = self._regime_by_date.get(key)
        if cached is not None:
            return cached
        try:
            qqq = self.qqq_daily.loc[:as_of] if self.qqq_daily is not None else None
            state = str(compute_regime(self.spy_daily.loc[:as_of], qqq).get("state") or "unknown")
        except Exception:
            state = "unknown"
        self._regime_by_date[key] = state
        return state

    def prepare_ticker(self, ticker: str) -> tuple[pd.DataFrame, pd.DataFrame | None] | None:
        daily = self.market.daily(ticker)
        if daily is None or daily.empty:
            return None
        try:
            enriched = compute_indicators(
                daily,
                self.spy_close,
                self.settings.setups.minervini.sma200_rising_lookback_days,
            )
        except Exception:
            return None
        return enriched, self.market.weekly_from_daily(daily)

    def replay(
        self,
        cached: Mapping[str, Any],
        prepared: tuple[pd.DataFrame, pd.DataFrame | None] | None,
        entry: float,
        path: list[float],
    ) -> tuple[dict[str, Any] | None, str | None]:
        if prepared is None:
            return None, "missing_copied_history"
        primary = str(cached.get("primary_setup") or "")
        if primary not in DETECTORS:
            return None, "unknown_primary_setup"
        if primary not in set(cached.get("triggered_setups") or []):
            return None, "cached_primary_not_triggered"
        raw_by_setup = cached.get("setup_raw_features")
        saved_raw = raw_by_setup.get(primary) if isinstance(raw_by_setup, Mapping) else None
        if not isinstance(saved_raw, Mapping):
            return None, "missing_cached_primary_raw_features"

        enriched, weekly = prepared
        as_of = pd.Timestamp(str(cached["date"]))
        if as_of not in enriched.index:
            return None, "missing_exact_signal_bar"
        daily_through_signal = enriched.loc[:as_of]
        weekly_through_signal = weekly.loc[:as_of] if weekly is not None else None
        try:
            features = latest_features(daily_through_signal)
            result = self.detectors[primary].detect(daily_through_signal, weekly_through_signal, features)
        except Exception:
            return None, "primary_detector_replay_error"
        if not result.triggered:
            return None, "replayed_primary_not_triggered"
        mismatches = _raw_mismatch_keys(saved_raw, result.raw_features)
        if mismatches:
            return None, f"primary_raw_feature_mismatch:{mismatches[0]}"

        copied_close = _finite(features.get("close"))
        if copied_close is None or abs(copied_close / entry - 1.0) > ENTRY_CLOSE_TOLERANCE:
            return None, "entry_basis_mismatch"
        plan = calculate_trade_plan(
            price=entry,
            atr20=features.get("atr20"),
            trigger_reference_level=result.trigger_level,
            structural_invalidation_level=result.invalidation_level,
            source="historical_primary_detector_replay",
        )
        if plan.status != "entry_ready":
            return None, f"trade_status:{plan.status}"

        try:
            signal_position = int(enriched.index.get_loc(as_of))
        except (KeyError, TypeError, ValueError):
            return None, "ambiguous_signal_bar"
        forward_dates = [
            pd.Timestamp(value).date().isoformat()
            for value in enriched.index[signal_position + 1 : signal_position + 1 + len(path)]
        ]
        completed_weekly_sma30 = _weekly_sma30(weekly_through_signal)
        nearest_ma_support = _nearest_existing_ma_support(
            entry=entry,
            features=features,
            completed_weekly_sma30=completed_weekly_sma30,
        )
        return {
            "ticker": str(cached["ticker"]).upper(),
            "date": str(cached["date"]),
            "entry": entry,
            "path": path,
            "forward_dates": forward_dates,
            "avg_dollar_volume_50d": _finite(features.get("avg_dollar_volume_50d")),
            "attribution": {
                "primary_setup": primary,
                "market_regime": self.regime_state(as_of),
                "trigger_extension_atr": _extension_atr(
                    entry,
                    plan.trigger_reference_level,
                    features.get("atr20"),
                ),
                "nearest_ma_support": nearest_ma_support,
                "ma_support_extension_atr": _extension_atr(
                    entry,
                    nearest_ma_support,
                    features.get("atr20"),
                ),
                "structural_entry_risk_pct": plan.entry_risk_pct,
                "avg_dollar_volume_50d": _finite(features.get("avg_dollar_volume_50d")),
            },
            "stops": stop_levels(
                entry=entry,
                structural_invalidation=plan.structural_invalidation_level,
                daily_through_signal=daily_through_signal,
                as_of=str(cached["date"]),
                sma50=features.get("sma50"),
                completed_weekly_sma30=completed_weekly_sma30,
            ),
        }, None


def _load_paths(path: Path) -> tuple[dict[str, list[float]], dict[str, float]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    paths, entries = payload.get("paths"), payload.get("entries")
    if not isinstance(paths, dict) or not isinstance(entries, dict):
        raise ValueError(f"invalid path sidecar: {path}")
    return paths, entries


def _process_cache(
    *,
    block: str,
    cache_path: Path,
    path_path: Path,
    replayer: PrimaryReplayer,
    seen_keys: set[tuple[str, str]],
) -> tuple[list[dict[str, Any]], Counter[str], dict[str, Any]]:
    paths, entries = _load_paths(path_path)
    cache = read_cache(cache_path, keep_raw_features={"setup_raw_features"})
    by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)
    skipped: Counter[str] = Counter()
    for record in cache["records"]:
        ticker, as_of = str(record.get("ticker") or "").upper(), str(record.get("date") or "")
        key = (ticker, as_of)
        if not ticker or not as_of:
            skipped["missing_cache_identity"] += 1
            continue
        if key in seen_keys:
            raise ValueError(f"duplicate cache key across windows: {ticker}|{as_of}")
        seen_keys.add(key)
        path_key = f"{ticker}|{as_of}"
        entry = _finite(entries.get(path_key))
        path_values = paths.get(path_key)
        if entry is None:
            skipped["missing_sidecar_entry"] += 1
            continue
        if not isinstance(path_values, list):
            skipped["missing_sidecar_path"] += 1
            continue
        by_ticker[ticker].append({"record": record, "entry": entry, "path": path_values})
    metadata = cache.get("metadata") or {}
    del cache

    points: list[dict[str, Any]] = []
    for position, ticker in enumerate(sorted(by_ticker), start=1):
        prepared = replayer.prepare_ticker(ticker)
        for item in by_ticker[ticker]:
            point, reason = replayer.replay(item["record"], prepared, item["entry"], item["path"])
            if reason is not None:
                skipped[reason] += 1
            elif point is not None:
                points.append(point)
        if position % 250 == 0:
            print(f"{block}: replayed {position}/{len(by_ticker)} tickers; entry-ready {len(points):,}")
    return points, skipped, {
        "cache": str(cache_path),
        "cache_sha256": _hash_file(cache_path),
        "paths": str(path_path),
        "paths_sha256": _hash_file(path_path),
        "records": sum(len(rows) for rows in by_ticker.values()),
        "metadata": metadata,
    }


def _pairs(caches: list[Path], paths: list[Path], label: str) -> list[tuple[Path, Path]]:
    if len(caches) != len(paths):
        raise ValueError(f"{label}: pass one --{label}-path for each --{label}-cache")
    return list(zip(caches, paths, strict=True))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, type=Path, help="YAML pointing to a copied DuckDB store")
    parser.add_argument("--is-cache", action="append", type=Path, required=True)
    parser.add_argument("--is-path", action="append", type=Path, required=True)
    parser.add_argument("--oos-cache", action="append", type=Path, required=True)
    parser.add_argument("--oos-path", action="append", type=Path, required=True)
    parser.add_argument("--out", required=True, type=Path, help="output stem, without .json/.md")
    args = parser.parse_args()

    settings = load_config(args.config)
    copied_path = market_store_path(settings).resolve()
    live_path = market_store_path(load_config()).resolve()
    if copied_path == live_path:
        raise ValueError("refusing live DuckDB: --config must resolve to an isolated market-store copy")
    if not copied_path.is_file():
        raise ValueError(f"copied DuckDB does not exist: {copied_path}")

    market = CopiedMarket(settings)
    try:
        replayer = PrimaryReplayer(settings, market)
        seen: set[tuple[str, str]] = set()
        points_by_block: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
        skipped: dict[str, Counter[str]] = {"is": Counter(), "oos": Counter()}
        inputs: dict[str, list[dict[str, Any]]] = {"is": [], "oos": []}
        for block, pairs in (
            ("is", _pairs(args.is_cache, args.is_path, "is")),
            ("oos", _pairs(args.oos_cache, args.oos_path, "oos")),
        ):
            for cache_path, path_path in pairs:
                points, counts, source = _process_cache(
                    block=block,
                    cache_path=cache_path,
                    path_path=path_path,
                    replayer=replayer,
                    seen_keys=seen,
                )
                points_by_block[block].extend(points)
                skipped[block].update(counts)
                inputs[block].append(source)
        summary = {
            "copied_duckdb": str(copied_path),
            "copied_duckdb_sha256": _hash_file(copied_path),
            "config": str(args.config),
            "entry_close_tolerance": ENTRY_CLOSE_TOLERANCE,
            "windows": inputs,
            "exclusions": {block: dict(sorted(counts.items())) for block, counts in skipped.items()},
            "entry_ready_after_replay": {block: len(points) for block, points in points_by_block.items()},
        }
        report = build_tactical_stop_report(points_by_block=points_by_block, input_summary=summary)
    finally:
        market.close()

    output_json = args.out.with_suffix(".json")
    output_markdown = args.out.with_suffix(".md")
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    output_markdown.write_text(markdown_report(report), encoding="utf-8")
    print(f"wrote {output_json}")
    print(f"wrote {output_markdown}")
    print(f"decision: {report['recommendation']['recommended_stop']} ({report['recommendation']['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
