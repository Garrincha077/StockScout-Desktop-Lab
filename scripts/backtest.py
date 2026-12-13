"""Faza P-A — point-in-time event-study backtest.

Proves whether the screener's setups / actionability buckets / Weinstein stages
carry forward-return *edge* on the now-corrected (yfinance consolidated-volume)
data. READ-ONLY: reads the local OHLCV cache only, never the network, never
mutates reports.

Methodology (event study, reusing the *real* production logic):
  * Universe = every cached daily ticker (yfinance), minus the benchmark.
  * Rebalance dates = week/month/quarter-end trading days that still leave
    `max_horizon` trading days of FUTURE bars for forward returns.
  * At each rebalance date, for each ticker, the daily/weekly frames are sliced
    to bars <= date (strict point-in-time, no look-ahead) and fed through the
    SAME compute_indicators -> latest_features -> prefilter -> detectors ->
    rs-gate -> scorer -> actionability path the live scan uses. Stages run the
    real `classify_stage` on the weekly slice.
  * The universe-relative RS Rating is computed cross-sectionally per rebalance
    date (matching the orchestrator's pass-2 percentile), then the RS gate is
    applied before scoring.
  * Forward return = close[t+h] / close[t] - 1 for h in {21,63,126} trading
    days (~1m/3m/6m). Excess = stock fwd return - SPY fwd return over the same
    window.

Edge is judged vs a baseline: the forward return of EVERY liquid ticker (passed
prefilter) at the same dates. A setup has edge only if its signals beat that
baseline (and beat the benchmark) on a risk-adjusted, win-rate basis.

Usage:
  python scripts/backtest.py [--cadence weekly|monthly|quarterly] [--max-tickers N]
                             [--start YYYY-MM-DD] [--out PATH]

Defaults: quarterly cadence over the full cached daily universe.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

# Force UTF-8 stdout/stderr on Windows so non-ASCII report labels don't crash
# the default cp1252 PowerShell console after long calibration runs.
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.calibration import (
    MIN_RELEASE_SAMPLE,
    build_calibration_report,
    markdown_report,
)
from stock_scout.backtest.opportunities import opportunity_record
from stock_scout.backtest.signal_cache import write_cache as write_signal_cache
from stock_scout.config.loader import load_config
from stock_scout.indicators.momentum import percentile_of
from stock_scout.pipeline.enrich import compute_indicators, latest_features
from stock_scout.pipeline.prefilter import prefilter
from stock_scout.pipeline.regime import compute_regime
from stock_scout.pipeline.stage_classifier import classify_stage
from stock_scout.scoring.scorer import CandidateScorer
from stock_scout.setups.accumulation_base import AccumulationBaseDetector
from stock_scout.setups.base import SetupResult
from stock_scout.setups.crash_base_stage1 import CrashBaseStage1Detector
from stock_scout.setups.ema_cross import EMACrossDetector
from stock_scout.setups.ema_stack_launch import EMAStackLaunchDetector
from stock_scout.setups.glb import GLBDetector
from stock_scout.setups.guppy import GuppyDetector
from stock_scout.setups.high_rs import HighRSDetector
from stock_scout.setups.long_base_launch import LongBaseLaunchDetector
from stock_scout.setups.ma_cluster_volume_breakout import MAClusterVolumeBreakoutDetector
from stock_scout.setups.minervini import MinerviniDetector
from stock_scout.setups.rs_gate import apply_rs_rating_gate
from stock_scout.setups.rwb_squeeze_thrust import RWBSqueezeThrustDetector
from stock_scout.setups.tight_breakout import TightBreakoutDetector
from stock_scout.setups.weinstein import WeinsteinDetector

HORIZONS = {"1m": 21, "3m": 63, "6m": 126}
MAX_HORIZON = max(HORIZONS.values())
BENCHMARK = "SPY"
# Non-tradeable index/benchmark proxies that live in the cache but aren't names.
SKIP_TICKERS = {"SPY", "QQQ", "DIA", "IWM", "VIX", "^VIX", "^GSPC", "HYG"}


def _load_frame(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_parquet(path)
    except Exception:  # noqa: BLE001
        return None
    if df.empty or "date" not in df.columns:
        return None
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df


class _ParquetSource:
    """The historical source: per-ticker parquet written by the scan cache.

    Dividend-adjusted and capped at cache.daily_history_years, which is what
    makes it the *baseline* arm rather than the reference one.
    """

    basis = "split_div"

    def __init__(self, root: Path, settings, provider: str):
        self.daily_dir = root / settings.cache.base_dir / provider / "daily"
        self.weekly_dir = root / settings.cache.base_dir / provider / "weekly"

    def available(self) -> bool:
        return self.daily_dir.exists()

    def describe(self) -> str:
        return str(self.daily_dir)

    def tickers(self) -> list[str]:
        return sorted(
            p.stem for p in self.daily_dir.glob("*.parquet") if p.stem.upper() not in SKIP_TICKERS
        )

    def daily(self, ticker: str) -> pd.DataFrame | None:
        return _load_frame(self.daily_dir / f"{ticker}.parquet")

    def weekly(self, ticker: str) -> pd.DataFrame | None:
        return _load_frame(self.weekly_dir / f"{ticker}.parquet")

    def close(self) -> None:
        return None


class _DuckDBSource:
    """The market store: split-only basis, full history back to 1962.

    Weekly is resampled from daily rather than read, matching what the scan
    itself now does — a separately fetched weekly series would reintroduce the
    basis mismatch this arm exists to isolate.
    """

    basis = "split_only"

    def __init__(self, settings, history_years: float = 0.0):
        from stock_scout.data.market_store import MarketDataStore

        self._store = MarketDataStore.from_settings(
            settings, read_only=True, lock_timeout_seconds=30.0
        )
        self._history_years = float(history_years or 0.0)

    def available(self) -> bool:
        return self._store.latest_bar_date_overall() is not None

    def describe(self) -> str:
        window = f", last {self._history_years:g}y" if self._history_years else ", full history"
        return f"market.duckdb{window}"

    def tickers(self) -> list[str]:
        return sorted(
            t for t in self._store.scan_universe_tickers() if str(t).upper() not in SKIP_TICKERS
        )

    def daily(self, ticker: str) -> pd.DataFrame | None:
        start = None
        if self._history_years:
            latest = self._store.latest_bar_date_overall()
            if latest is not None:
                start = latest - timedelta(days=int(round(self._history_years * 365.25)))
        df = self._store.read_ohlcv(ticker, start=start)
        if df is None or df.empty:
            return None
        out = df.copy()
        if "date" in out.columns:
            out["date"] = pd.to_datetime(out["date"])
            out = out.set_index("date")
        out = out.sort_index()
        return out[~out.index.duplicated(keep="last")]

    def weekly(self, ticker: str) -> pd.DataFrame | None:
        daily = self.daily(ticker)
        if daily is None or daily.empty:
            return None
        agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        cols = {c: a for c, a in agg.items() if c in daily.columns}
        weekly = daily.resample("W-FRI").agg(cols).dropna(subset=["close"])
        return weekly if not weekly.empty else None

    def close(self) -> None:
        self._store.close()


def _make_source(kind: str, root: Path, settings, provider: str, history_years: float):
    if kind == "duckdb":
        return _DuckDBSource(settings, history_years=history_years)
    return _ParquetSource(root, settings, provider)


def _make_detectors(settings) -> list:
    """The live setup detectors, in the same order as the scan.

    Kept in one place so the serial and pooled paths cannot drift apart, and so
    a detector added to the scan is one function away from being backtestable.
    """
    return [
        GLBDetector(settings.setups.glb),
        MinerviniDetector(settings.setups.minervini),
        TightBreakoutDetector(settings.setups.tight_breakout),
        WeinsteinDetector(settings.setups.weinstein),
        HighRSDetector(settings.setups.high_rs),
        EMACrossDetector(settings.setups.ema_cross),
        GuppyDetector(settings.setups.guppy),
        RWBSqueezeThrustDetector(settings.setups.rwb_squeeze_thrust),
        EMAStackLaunchDetector(settings.setups.ema_stack_launch),
        AccumulationBaseDetector(settings.setups.accumulation),
        LongBaseLaunchDetector(settings.setups.long_base_launch),
        MAClusterVolumeBreakoutDetector(settings.setups.ma_cluster_volume_breakout),
        CrashBaseStage1Detector(settings.setups.crash_base_stage1),
    ]


# --- worker context ------------------------------------------------------
# The per-ticker work is CPU-bound pandas, and measured on 2026-07-26 four
# threads were *slower* than one (124.5s vs 139.9s over 300 tickers): the GIL
# serialises it. Processes are the only parallelism that helps, and a process
# cannot be handed a DuckDB connection, so each builds its own from settings.
_WORKER: dict = {}


def _worker_init(source_kind, provider, history_years, reb_dates, spy_fwd_cache,
                 stages_only=False, config_path=None, setup_only=None) -> None:
    # The config path has to travel with the other init args rather than being
    # read from the parent's `settings`: a worker is a fresh process and calls
    # `load_config()` itself, so a run pointed at a copied store would quietly
    # scan the live one in every worker while main reported the copy.
    settings = load_config(config_path)
    source = _make_source(source_kind, settings.project_root, settings, provider, history_years)
    spy_daily = source.daily(BENCHMARK)
    spy_weekly = source.weekly(BENCHMARK)
    detectors = [] if stages_only else _make_detectors(settings)
    if setup_only is not None:
        detectors = [detector for detector in detectors if detector.name == setup_only]
        if len(detectors) != 1:
            raise ValueError(f"unknown setup-only detector {setup_only!r}")
    _WORKER.clear()
    _WORKER.update(
        settings=settings,
        source=source,
        stages_only=stages_only,
        # The detectors are 91% of a scan and none of them feed classify_stage,
        # so a stage-only pass simply does not build them.
        detectors=detectors,
        spy_close=spy_daily["close"],
        spy_weekly_close=spy_weekly["close"] if spy_weekly is not None else None,
        reb_dates=reb_dates,
        spy_fwd_cache=spy_fwd_cache,
        sma200_lb=settings.setups.minervini.sma200_rising_lookback_days,
        min_hist=settings.prefilter.min_history_days,
    )


def _scan_ticker(ticker: str) -> dict | None:
    """One ticker across every rebalance date.

    Returns only what the parent needs to merge, because the parent still owns
    the two things that are not per-ticker: the cross-sectional RS percentile,
    which needs every ticker's score at a date before any of them can be rated,
    and the scoring that depends on it.

    The serial path calls this too. One body, two schedulers - that is what
    makes "the pool gives identical output" a property rather than a hope.
    """
    w = _WORKER
    source, settings = w["source"], w["settings"]
    daily = source.daily(ticker)
    if daily is None or len(daily) < w["min_hist"]:
        return None
    weekly = source.weekly(ticker)
    try:
        enriched = compute_indicators(daily, w["spy_close"], w["sma200_lb"])
    except Exception:  # noqa: BLE001
        return None
    d_idx = daily.index
    close = daily["close"]

    rs_by_date: list[tuple] = []
    baseline_rows: list[tuple] = []
    signals: list[dict] = []
    opportunities: list[dict] = []
    stage_recs: list[dict] = []

    for date in w["reb_dates"]:
        sub = enriched.loc[:date]
        if len(sub) < w["min_hist"]:
            continue
        feat = latest_features(sub)
        feat["ticker"] = ticker
        rs = feat.get("rs_score_6m")
        if rs is None:
            rs = feat.get("rs_score_3m")
        if rs is not None:
            rs_by_date.append((date, rs))

        pre = prefilter(feat, settings.prefilter)
        if not pre.passed:
            continue

        fwd = _fwd_returns(close, d_idx, date)
        sfwd = w["spy_fwd_cache"][date]
        for h in HORIZONS:
            if fwd[h] is not None:
                baseline_rows.append((date, h, fwd[h], sfwd[h]))

        d_slice = daily.loc[:date]
        w_slice = weekly.loc[:date] if weekly is not None else None
        # A stage-only pass classifies every name that cleared the prefilter.
        # The full pass only reaches classify_stage after a setup has fired, so
        # its stage records cover signal-bearing pairs alone - a narrower and
        # more bullish population. Comparing the two means restricting to the
        # (ticker, date) pairs both produced, never comparing the totals.
        if not w["stages_only"]:
            results = []
            for detector in w["detectors"]:
                try:
                    results.append(detector.detect(d_slice, w_slice, feat))
                except Exception as exc:  # noqa: BLE001
                    # A malformed detector result must not erase this
                    # prefilter-passing opportunity. Persist a visible failed
                    # evaluation so replay coverage is not conditional on
                    # every unrelated detector succeeding.
                    results.append(SetupResult(
                        setup_name=detector.name,
                        triggered=False,
                        actionability="not_valid",
                        actionability_reason="detector_error",
                        failed_conditions=[f"detector_error:{type(exc).__name__}"],
                    ))
            event = {
                "ticker": ticker, "date": date, "rs": rs,
                "feat": feat, "results": results, "fwd": fwd, "sfwd": sfwd,
            }
            # Every prefilter-passing pair is a replay opportunity. Keeping
            # non-triggered results makes a looser detector threshold
            # measurable rather than conditional on today's rule.
            opportunities.append(event)
            if not any(r.triggered for r in results):
                continue
            signals.append(event)

        if w_slice is not None and w["spy_weekly_close"] is not None:
            try:
                st = classify_stage(
                    w_slice["close"], w_slice["volume"],
                    w["spy_weekly_close"].loc[:date], settings.stage_analysis,
                )
            except Exception:  # noqa: BLE001
                st = None
            if st and st.get("stage"):
                for key in (
                    "stage", "substage", "stage_quality_score", "stage_trade_bias",
                    "stage_range_state", "short_quality_score", "ext_pct",
                    # The long-horizon fields the Stooq depth exists to make
                    # real. Without them on the record, the sharpest question
                    # this backtest was built to answer - does
                    # stage 1 + 1C_pre_breakout + secular_recovery carry
                    # forward edge - cannot be asked of a saved cache at all.
                    "long_term_context", "secular_recovery_score",
                    "stage_context_years", "upper_long_term_window_weeks",
                    "stage_origin", "near_secular_resistance",
                ):
                    feat[f"weinstein_{key}"] = st.get(key)
                stage_recs.append({
                    "ticker": ticker,
                    "date": str(date.date()),
                    "stage": int(st["stage"]),
                    "substage": st.get("substage"),
                    "transition": bool(st.get("transition")),
                    "ma_direction": st.get("ma_direction"),
                    "ext_pct": st.get("ext_pct"),
                    "slope_pct": st.get("slope_pct"),
                    # The prior window's slope. `_is_rolling_over` reads it, so
                    # without it here the deceleration half of the stage 3 rule
                    # cannot be priced from a cache - which is exactly how it
                    # stayed an assumption for so long.
                    "slope_prior_pct": st.get("slope_prior_pct"),
                    "price_slope_pct": st.get("price_slope_pct"),
                    "range_pos": st.get("range_pos"),
                    "stage_range_state": st.get("stage_range_state"),
                    "stage_trade_bias": st.get("stage_trade_bias"),
                    "stage_quality_score": st.get("stage_quality_score"),
                    "support_touches": st.get("support_touches"),
                    "resistance_touches": st.get("resistance_touches"),
                    "breakout_volume_ratio": st.get("breakout_volume_ratio"),
                    "breakdown_volume_ratio": st.get("breakdown_volume_ratio"),
                    "short_quality_score": st.get("short_quality_score"),
                    "long_term_context": st.get("long_term_context"),
                    "secular_recovery_score": st.get("secular_recovery_score"),
                    "stage_context_years": st.get("stage_context_years"),
                    "upper_long_term_window_weeks": st.get("upper_long_term_window_weeks"),
                    "stage_origin": st.get("stage_origin"),
                    "fwd": fwd,
                    "sfwd": sfwd,
                })

    return {
        "rs_by_date": rs_by_date,
        "baseline_rows": baseline_rows,
        "signals": signals,
        "opportunities": opportunities,
        "stage_recs": stage_recs,
    }


def _rebalance_dates(spy_idx: pd.DatetimeIndex, cadence: str, start: pd.Timestamp | None):
    """Last trading day of each period that still has MAX_HORIZON future bars."""
    if start is not None:
        spy_idx = spy_idx[spy_idx >= start]
    period_map = {
        "weekly": "W-FRI",
        "monthly": "M",
        "quarterly": "Q",
    }
    if cadence not in period_map:
        raise ValueError(f"unsupported cadence: {cadence}")
    s = pd.Series(spy_idx, index=spy_idx)
    period_last = s.groupby(s.dt.to_period(period_map[cadence])).max()
    dates = pd.DatetimeIndex(period_last.values)
    # Keep only dates with at least MAX_HORIZON future bars in the SPY index.
    out = []
    for d in dates:
        pos = spy_idx.get_indexer([d], method="ffill")[0]
        if pos >= 0 and pos + MAX_HORIZON < len(spy_idx):
            out.append(spy_idx[pos])
    return pd.DatetimeIndex(sorted(set(out)))


def _fwd_returns(close: pd.Series, idx: pd.DatetimeIndex, date) -> dict[str, float | None]:
    """Forward return from the bar at/just-before `date` to t+h, per horizon."""
    pos = idx.get_indexer([date], method="ffill")[0]
    out: dict[str, float | None] = {h: None for h in HORIZONS}
    if pos < 0:
        return out
    entry = float(close.iloc[pos])
    if entry <= 0 or math.isnan(entry):
        return out
    for h, n in HORIZONS.items():
        ep = pos + n
        if ep < len(close):
            ex = float(close.iloc[ep])
            if ex > 0 and not math.isnan(ex):
                out[h] = ex / entry - 1.0
    return out


def _agg(returns: list[float]) -> dict:
    if not returns:
        return {"n": 0}
    return {
        "n": len(returns),
        "mean_pct": round(statistics.mean(returns) * 100, 2),
        "median_pct": round(statistics.median(returns) * 100, 2),
        "win_rate_pct": round(sum(1 for r in returns if r > 0) / len(returns) * 100, 1),
        "stdev_pct": round((statistics.pstdev(returns) if len(returns) > 1 else 0.0) * 100, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cadence", choices=["weekly", "monthly", "quarterly"], default="quarterly")
    ap.add_argument("--max-tickers", type=int, default=0, help="0 = all cached tickers")
    ap.add_argument("--start", default=None, help="earliest rebalance date YYYY-MM-DD")
    ap.add_argument(
        "--end",
        default=None,
        help="latest rebalance date YYYY-MM-DD. With --start this carves out one "
             "date window, which is how a long run is split to fit in memory: "
             "the only cross-ticker step, the RS percentile, is computed within "
             "a date, so windows are independent and their caches merge.",
    )
    ap.add_argument("--provider", default="yfinance")
    ap.add_argument("--out", default=None)
    ap.add_argument(
        "--no-notify",
        action="store_true",
        help="explicitly confirm this research scan must not send notifications",
    )
    ap.add_argument("--ticker-file", default=None, help="optional newline/comma-separated ticker whitelist")
    ap.add_argument("--random-sample", type=int, default=0, help="deterministic random sample from the selected universe")
    ap.add_argument("--sample-seed", type=int, default=7, help="seed used with --random-sample")
    ap.add_argument("--calibrate", action="store_true", help="emit edge calibration report with focus/top-K and tuning grids")
    ap.add_argument("--min-sample", type=int, default=MIN_RELEASE_SAMPLE, help="minimum signal count for release-grade tuning")
    ap.add_argument("--no-markdown", action="store_true", help="skip companion markdown report in calibration mode")
    ap.add_argument("--setup-focus", choices=["all", "launch"], default="all", help="add focused diagnostics metadata/markdown for a setup family")
    ap.add_argument(
        "--setup-only",
        choices=["ma_cluster_volume_breakout"],
        default=None,
        help="run one detector for a pre-registered setup experiment; never changes live scan behavior",
    )
    ap.add_argument("--max-rebalance-dates", type=int, default=0, help="keep only the most recent N rebalance dates for smoke runs")
    ap.add_argument(
        "--source",
        choices=["parquet", "duckdb"],
        default="parquet",
        help="parquet = the scan cache (dividend-adjusted, capped history); "
             "duckdb = the market store (split-only, full history)",
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="worker PROCESSES for the per-ticker scan. 0 = one per core. "
             "Threads do not help here: measured 2026-07-26, four threads were "
             "slower than one because the work is CPU-bound pandas behind the "
             "GIL. 1 keeps the serial path, which is the reference for "
             "verifying the pool produces identical output.",
    )
    ap.add_argument(
        "--signal-cache",
        default=None,
        help="Write the per-signal records here (.json.gz) so calibration can be "
             "re-run without re-scanning. See scripts/recalibrate.py.",
    )
    ap.add_argument(
        "--history-years",
        type=float,
        default=0.0,
        help="duckdb only: cap history to the last N years. 0 = full. Use 10 to "
             "isolate the change of price basis from the change of depth.",
    )
    ap.add_argument(
        "--stages-only",
        action="store_true",
        help="classify Weinstein stages and nothing else. Skips all twelve "
             "detectors and the scorer, which profiling put at 91%% of a scan, "
             "so a classifier change can be re-measured in minutes instead of "
             "the 5h21m a full pass costs. Writes only stage records, and "
             "covers every name that cleared the prefilter rather than only "
             "those that fired a setup - so compare with a full pass on the "
             "(ticker, date) pairs both produced, not on the totals.",
    )
    ap.add_argument(
        "--config",
        default=None,
        help="alternate config.yaml. The reason this exists: a DuckDB file "
             "takes one read-write process, so a backtest reading the live "
             "store and the nightly writing it cannot both run. Point "
             "`marketdata.base_dir` at a copy (an ABSOLUTE path works - "
             "pathlib returns it unchanged when joined to the project root) "
             "and the two stop competing.",
    )
    args = ap.parse_args()

    settings = load_config(args.config)
    root = settings.project_root
    if args.workers <= 0:
        args.workers = os.cpu_count() or 1
    source = _make_source(args.source, root, settings, args.provider, args.history_years)
    if not source.available():
        print(f"!! no data at {source.describe()}")
        return 1
    print(f"== source: {args.source} ({source.basis}) :: {source.describe()}")

    # The detectors themselves live in the workers now; main only needs the
    # scorer, which runs in the finalize pass once the RS percentile is known.
    scorer = CandidateScorer(settings.scoring)

    # --- benchmark -------------------------------------------------------
    # SKIP_TICKERS keeps these out of the scanned universe, not out of the
    # benchmark reads - RS and excess returns need them.
    spy_daily = source.daily(BENCHMARK)
    qqq_daily = source.daily("QQQ")
    if spy_daily is None:
        print("!! no SPY daily cache — cannot compute RS / excess returns")
        return 1
    spy_close = spy_daily["close"]
    # The weekly benchmark is read inside each worker instead: main needs SPY
    # only for the rebalance calendar, the regime series and the forward-return
    # cache it hands the pool.

    start_ts = pd.Timestamp(args.start) if args.start else None
    reb_dates = _rebalance_dates(spy_daily.index, args.cadence, start_ts)
    if args.end:
        reb_dates = reb_dates[reb_dates <= pd.Timestamp(args.end)]
    if args.max_rebalance_dates and args.max_rebalance_dates > 0:
        reb_dates = reb_dates[-args.max_rebalance_dates :]
    if len(reb_dates) == 0:
        print("!! no rebalance dates in that window")
        return 1
    print(f"== backtest :: cadence={args.cadence} :: {len(reb_dates)} rebalance dates "
          f"{reb_dates[0].date()}..{reb_dates[-1].date()}")

    tickers = source.tickers()
    if args.ticker_file:
        ticker_path = Path(args.ticker_file)
        raw_tickers = ticker_path.read_text(encoding="utf-8")
        allowed = {
            t.strip().upper()
            for chunk in raw_tickers.replace(",", "\n").splitlines()
            for t in [chunk.split("#", 1)[0]]
            if t.strip()
        }
        tickers = [t for t in tickers if t.upper() in allowed]
    if args.random_sample:
        rng = random.Random(args.sample_seed)
        if args.random_sample < len(tickers):
            tickers = sorted(rng.sample(tickers, args.random_sample))
    if args.max_tickers:
        tickers = tickers[: args.max_tickers]
    sample_note = f" (sample_seed={args.sample_seed})" if args.random_sample else ""
    print(f"== universe: {len(tickers)} tickers{sample_note}")

    # universe_rs[date] = list of RS scores (cross-section for the percentile)
    universe_rs: dict[pd.Timestamp, list[float]] = defaultdict(list)
    # baseline forward returns (every prefilter-passing liquid ticker)
    baseline: dict[str, list[float]] = defaultdict(list)
    baseline_excess: dict[str, list[float]] = defaultdict(list)
    # per-date SPY forward returns (cache)
    spy_fwd_cache: dict[pd.Timestamp, dict] = {
        d: _fwd_returns(spy_close, spy_daily.index, d) for d in reb_dates
    }
    spy_fwd_by_date: dict[str, dict[str, float | None]] = {
        str(d.date()): spy_fwd_cache[d] for d in reb_dates
    }
    regime_by_date: dict[str, str] = {}
    for d in reb_dates:
        try:
            qqq_slice = qqq_daily.loc[:d] if qqq_daily is not None else None
            regime_by_date[str(d.date())] = compute_regime(spy_daily.loc[:d], qqq_slice).get("state", "unknown")
        except Exception:  # noqa: BLE001
            regime_by_date[str(d.date())] = "unknown"
    # candidate signals collected for finalize (after RS percentile is known)
    signals: list[dict] = []
    opportunities: list[dict] = []
    scored_records: list[dict] = []
    stage_recs: list[dict] = []
    baseline_by_date: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    t0 = time.monotonic()
    processed = 0
    # One body, two schedulers. _scan_ticker is what runs either way, so the
    # pool cannot quietly compute something different from the serial path.
    init_args = (args.source, args.provider, args.history_years, reb_dates,
                 spy_fwd_cache, args.stages_only, args.config, args.setup_only)

    def _merge(payload: dict | None) -> None:
        nonlocal processed
        if payload is None:
            return
        processed += 1
        for date, rs in payload["rs_by_date"]:
            universe_rs[date].append(rs)
        for date, h, fwd_h, sfwd_h in payload["baseline_rows"]:
            baseline[h].append(fwd_h)
            baseline_by_date[str(date.date())][h].append(fwd_h)
            if sfwd_h is not None:
                baseline_excess[h].append(fwd_h - sfwd_h)
        signals.extend(payload["signals"])
        opportunities.extend(payload["opportunities"])
        stage_recs.extend(payload["stage_recs"])

    if args.workers > 1:
        print(f"== scanning with {args.workers} worker processes")
        with ProcessPoolExecutor(
            max_workers=args.workers, initializer=_worker_init, initargs=init_args
        ) as ex:
            for payload in ex.map(_scan_ticker, tickers, chunksize=4):
                _merge(payload)
                if processed and processed % 500 == 0:
                    print(f"   .. {processed}/{len(tickers)} tickers, {len(signals)} signals, "
                          f"{time.monotonic()-t0:.0f}s")
    else:
        _worker_init(*init_args)
        for ticker in tickers:
            _merge(_scan_ticker(ticker))
            if processed and processed % 500 == 0:
                print(f"   .. {processed}/{len(tickers)} tickers, {len(signals)} signals, "
                      f"{time.monotonic()-t0:.0f}s")

    print(f"== scan done: {processed} tickers, {len(signals)} candidate signals, "
          f"{len(opportunities)} opportunities, {len(stage_recs)} stage records, "
          f"{time.monotonic()-t0:.0f}s")

    if args.stages_only:
        # Nothing below this point is reachable without detectors: the scoring,
        # the RS gate and every calibration grid read `signals`, which a
        # stage-only pass deliberately never fills.
        out = Path(args.signal_cache) if args.signal_cache else (
            root / "reports_benchmark" / "stages_only.json.gz"
        )
        write_signal_cache(
            out,
            records=[],
            baseline_by_date=baseline_by_date,
            spy_fwd_by_date=spy_fwd_by_date,
            stage_records=stage_recs,
            metadata={
                "mode": "stages_only",
                "source": args.source,
                "basis": source.basis,
                "cadence": args.cadence,
                "rebalance_dates": [str(d.date()) for d in reb_dates],
                "tickers_scanned": processed,
            },
        )
        mb = out.stat().st_size / (1024 * 1024)
        print(f"== wrote stage-only cache {out} ({mb:.1f} MB, {len(stage_recs):,} records)")
        return 0

    # --- finalize: cross-sectional RS rating -> gate -> score -----------
    by_setup: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_bucket: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_setup_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_bucket_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    # Apply the post-pass RS gate to every opportunity before selecting the
    # signal subset. An RS threshold is then replayable from the same cached
    # detector output, including names that did not become primary signals.
    for s in opportunities:
        rs_rating = percentile_of(s["rs"], universe_rs.get(s["date"], []))
        s["feat"]["rs_rating"] = rs_rating
        apply_rs_rating_gate(s["results"], rs_rating, settings.setups)

    for s in signals:
        rs_rating = s["feat"].get("rs_rating")
        cand = scorer.score(
            ticker=s["ticker"], features=s["feat"], setups=s["results"],
            provider_used=args.provider,
        )
        ps = cand.primary_setup
        bucket = cand.actionability or "watch"
        triggered_setups = sorted(k for k, v in cand.setups.items() if v.triggered)
        guppy_summary = cand.setups.get("guppy")
        rwb_summary = cand.setups.get("rwb_squeeze_thrust")
        rwb_raw = rwb_summary.raw_features if rwb_summary else {}
        ema_stack_summary = cand.setups.get("ema_stack_launch")
        ema_stack_raw = ema_stack_summary.raw_features if ema_stack_summary else {}
        long_base_summary = cand.setups.get("long_base_launch")
        long_base_raw = long_base_summary.raw_features if long_base_summary else {}
        scored_records.append({
            "ticker": s["ticker"],
            "date": str(s["date"].date()),
            "fwd": s["fwd"],
            "sfwd": s["sfwd"],
            "primary_setup": ps,
            "triggered_setups": triggered_setups,
            "setup_combo": "+".join(triggered_setups),
            "score": cand.score,
            "focus_score": cand.focus_score if cand.focus_score is not None else cand.score,
            "setup_quality": cand.score_breakdown.setup_quality,
            "actionability": bucket,
            "rs_rating": cand.rs_rating,
            "rs_score_3m": cand.rs_score_3m,
            "accumulation_score": cand.accumulation_score,
            "accumulation_phase": cand.accumulation_phase,
            "institutional_footprint_score": cand.institutional_footprint_score,
            "support_volume_events": cand.support_volume_events,
            "dryup_after_accumulation": cand.dryup_after_accumulation,
            "long_base_score": cand.long_base_score,
            "long_base_phase": cand.long_base_phase,
            "demand_spike_count": cand.demand_spike_count,
            "low_volume_pullback_count": cand.low_volume_pullback_count,
            "demand_supply_ratio": cand.demand_supply_ratio,
            "demand_supply_ratio_bucket": long_base_raw.get("demand_supply_ratio_bucket"),
            "dryup_near_pivot": cand.dryup_near_pivot,
            "weekly_base_length_bars": cand.weekly_base_length_bars,
            "monthly_base_length_bars": cand.monthly_base_length_bars,
            "monthly_secular_base": bool(long_base_raw.get("monthly_secular_base")) if long_base_raw else False,
            "support_hold_after_demand": cand.support_hold_after_demand,
            "guppy_compression_state": cand.guppy_compression_state,
            "rwb_squeeze_score": cand.rwb_squeeze_score,
            "rwb_squeeze_phase": cand.rwb_squeeze_phase,
            "weekly_rwb_state": cand.weekly_rwb_state,
            "weekly_rwb_band_width_pct": cand.weekly_rwb_band_width_pct,
            "weekly_short_group_width_pct": cand.weekly_short_group_width_pct,
            "weekly_long_group_width_pct": cand.weekly_long_group_width_pct,
            "weekly_rwb_spread_pct": cand.weekly_rwb_spread_pct,
            "weekly_30w_slope_pct": cand.weekly_30w_slope_pct,
            "price_above_rwb_band": cand.price_above_rwb_band,
            "rwb_thrust_rel_volume": cand.rwb_thrust_rel_volume,
            "rwb_thrust_close_location": cand.rwb_thrust_close_location,
            "prior_rwb_thrust_attempts": cand.prior_rwb_thrust_attempts,
            "weekly_trendline_breakout": cand.weekly_trendline_breakout,
            "rwb_extension_above_band_pct": cand.rwb_extension_above_band_pct,
            "launch_30w_slope_pct": cand.launch_30w_slope_pct,
            "launch_30w_slope_state": cand.launch_30w_slope_state,
            "rwb_squeeze_raw_features": rwb_raw,
            "rwb_squeeze_sub_state": rwb_summary.sub_state if rwb_summary else None,
            "ema_stack_launch_score": cand.ema_stack_launch_score,
            "ema_stack_phase": cand.ema_stack_phase,
            "recent_coil_date": cand.recent_coil_date,
            "recent_coil_bars_ago": cand.recent_coil_bars_ago,
            "recent_coil_score": cand.recent_coil_score,
            "long_ema_compression_score": cand.long_ema_compression_score,
            "short_ema_compression_score": cand.short_ema_compression_score,
            "ema_stack_relationship_score": cand.ema_stack_relationship_score,
            "ema_stack_thrust_score": cand.ema_stack_thrust_score,
            "prior_pressure_score": cand.prior_pressure_score,
            "weekly_stack_width_pct": cand.weekly_stack_width_pct,
            "weekly_short_ema_width_pct": cand.weekly_short_ema_width_pct,
            "weekly_long_ema_width_pct": cand.weekly_long_ema_width_pct,
            "current_thrust_rel_volume": cand.current_thrust_rel_volume,
            "current_thrust_close_location": cand.current_thrust_close_location,
            "price_above_stack_top": cand.price_above_stack_top,
            "prior_stack_thrust_attempts": cand.prior_stack_thrust_attempts,
            "extension_above_stack_pct": cand.extension_above_stack_pct,
            "ema_stack_raw_features": ema_stack_raw,
            "ema_stack_sub_state": ema_stack_summary.sub_state if ema_stack_summary else None,
            "long_base_raw_features": long_base_raw,
            "guppy_sub_state": guppy_summary.sub_state if guppy_summary else None,
            "guppy_raw_features": guppy_summary.raw_features if guppy_summary else {},
            # Every setup's measured quantities, not just the four that got
            # their own key. A threshold can only be retuned from a saved cache
            # if the number it compares against is in the record; without this,
            # eight of the twelve setups would still need a fresh multi-hour
            # scan to answer "what if this were 60 instead of 55".
            "setup_raw_features": {
                name: dict(summary.raw_features)
                for name, summary in cand.setups.items()
                if summary is not None and summary.raw_features
            },
            "setup_triggered": {
                name: bool(summary.triggered)
                for name, summary in cand.setups.items()
                if summary is not None
            },
            # The stage the signal fired in. These live on `feat` because the
            # scan wrote them there, but scored_records was built entirely from
            # `cand`, so none of them reached the cache - which made every
            # setup-by-stage question unanswerable without a fresh scan.
            **{
                k: s["feat"].get(k)
                for k in (
                    "weinstein_stage", "weinstein_substage",
                    "weinstein_stage_quality_score", "weinstein_stage_trade_bias",
                    "weinstein_stage_range_state", "weinstein_long_term_context",
                    "weinstein_secular_recovery_score", "weinstein_stage_context_years",
                    "weinstein_upper_long_term_window_weeks", "weinstein_stage_origin",
                )
            },
            "regime_state": regime_by_date.get(str(s["date"].date()), "unknown"),
        })
        for h in HORIZONS:
            r = s["fwd"][h]
            if r is None:
                continue
            ex = (r - s["sfwd"][h]) if s["sfwd"][h] is not None else None
            if ps:
                by_setup[ps][h].append(r)
                if ex is not None:
                    by_setup_excess[ps][h].append(ex)
            by_bucket[bucket][h].append(r)
            if ex is not None:
                by_bucket_excess[bucket][h].append(ex)

    opportunity_records = [
        opportunity_record(
            ticker=s["ticker"],
            as_of=str(s["date"].date()),
            fwd=s["fwd"],
            sfwd=s["sfwd"],
            rs_score=s["rs"],
            rs_rating=s["feat"].get("rs_rating"),
            features=s["feat"],
            results=s["results"],
        )
        for s in opportunities
    ]

    by_stage: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_excess: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_substage: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_substage_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_range_state: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_range_state_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_trade_bias: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_trade_bias_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_quality_bucket: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_stage_quality_bucket_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_short_quality_bucket: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_short_quality_bucket_excess: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    def _score_bucket(value):
        if value is None:
            return "unknown"
        value = float(value)
        if value >= 80:
            return "80_plus"
        if value >= 65:
            return "65_79"
        if value >= 50:
            return "50_64"
        return "under_50"

    for r in stage_recs:
        substage_key = f"{r['stage']}:{r.get('substage') or 'unknown'}"
        range_state_key = str(r.get("stage_range_state") or "unknown")
        trade_bias_key = str(r.get("stage_trade_bias") or "unknown")
        quality_key = _score_bucket(r.get("stage_quality_score"))
        short_quality_key = _score_bucket(r.get("short_quality_score"))
        for h in HORIZONS:
            v = r["fwd"][h]
            if v is None:
                continue
            by_stage[r["stage"]][h].append(v)
            by_stage_substage[substage_key][h].append(v)
            by_stage_range_state[range_state_key][h].append(v)
            by_stage_trade_bias[trade_bias_key][h].append(v)
            by_stage_quality_bucket[quality_key][h].append(v)
            if trade_bias_key == "short":
                short_v = -v
                by_short_quality_bucket[short_quality_key][h].append(short_v)
            if r["sfwd"][h] is not None:
                by_stage_excess[r["stage"]][h].append(v - r["sfwd"][h])
                by_stage_substage_excess[substage_key][h].append(v - r["sfwd"][h])
                by_stage_range_state_excess[range_state_key][h].append(v - r["sfwd"][h])
                by_stage_trade_bias_excess[trade_bias_key][h].append(v - r["sfwd"][h])
                by_stage_quality_bucket_excess[quality_key][h].append(v - r["sfwd"][h])
                if trade_bias_key == "short":
                    by_short_quality_bucket_excess[short_quality_key][h].append(r["sfwd"][h] - v)

    def _block(raw, excess):
        out = {}
        for key in sorted(raw, key=str):
            out[str(key)] = {
                h: {**_agg(raw[key][h]), "excess": _agg(excess[key].get(h, []))}
                for h in HORIZONS
            }
        return out

    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": args.provider,
        "source": args.source,
        "basis": source.basis,
        "history_years": args.history_years or None,
        "cadence": args.cadence,
        "ticker_file": args.ticker_file,
        "random_sample": args.random_sample,
        "sample_seed": args.sample_seed,
        "setup_focus": args.setup_focus,
        "max_rebalance_dates": args.max_rebalance_dates,
        "rebalance_dates": [str(d.date()) for d in reb_dates],
        "tickers_scanned": processed,
        "signals": len(signals),
        "opportunities": len(opportunity_records),
        "stage_records": len(stage_recs),
        "horizons_trading_days": HORIZONS,
        "baseline_all_liquid": {h: _agg(baseline[h]) for h in HORIZONS},
        "baseline_excess_vs_spy": {h: _agg(baseline_excess[h]) for h in HORIZONS},
        "by_primary_setup": _block(by_setup, by_setup_excess),
        "by_actionability": _block(by_bucket, by_bucket_excess),
        "by_stage": _block(by_stage, by_stage_excess),
        "by_stage_substage": _block(by_stage_substage, by_stage_substage_excess),
        "by_stage_range_state": _block(by_stage_range_state, by_stage_range_state_excess),
        "by_stage_trade_bias": _block(by_stage_trade_bias, by_stage_trade_bias_excess),
        "by_stage_quality_bucket": _block(by_stage_quality_bucket, by_stage_quality_bucket_excess),
        "by_short_quality_bucket": _block(by_short_quality_bucket, by_short_quality_bucket_excess),
    }

    if args.calibrate:
        report = build_calibration_report(
            records=scored_records,
            baseline_by_date=baseline_by_date,
            spy_fwd_by_date=spy_fwd_by_date,
            metadata={
                "provider": args.provider,
                "source": args.source,
                "basis": source.basis,
                "history_years": args.history_years or None,
                "cadence": args.cadence,
                "ticker_file": args.ticker_file,
                "random_sample": args.random_sample,
                "sample_seed": args.sample_seed,
                "setup_focus": args.setup_focus,
                "max_rebalance_dates": args.max_rebalance_dates,
                "rebalance_dates": [str(d.date()) for d in reb_dates],
                "tickers_scanned": processed,
                "signals": len(scored_records),
                "stage_records": len(stage_recs),
                "horizons_trading_days": HORIZONS,
            },
            min_sample=args.min_sample,
        )
        report["baseline_excess_vs_spy"] = {h: _agg(baseline_excess[h]) for h in HORIZONS}
        report["by_stage"] = _block(by_stage, by_stage_excess)
        report["by_stage_substage"] = _block(by_stage_substage, by_stage_substage_excess)
        report["by_stage_range_state"] = _block(by_stage_range_state, by_stage_range_state_excess)
        report["by_stage_trade_bias"] = _block(by_stage_trade_bias, by_stage_trade_bias_excess)
        report["by_stage_quality_bucket"] = _block(by_stage_quality_bucket, by_stage_quality_bucket_excess)
        report["by_short_quality_bucket"] = _block(by_short_quality_bucket, by_short_quality_bucket_excess)

    # --- signal cache ----------------------------------------------------
    # The scan is 91% detectors and hours long; every grid in calibration.py
    # runs on the finished records in milliseconds. Writing them out is what
    # stops the next threshold question from costing another scan.
    if args.signal_cache:
        cache_path = write_signal_cache(
            args.signal_cache,
            records=scored_records,
            opportunities=opportunity_records,
            baseline_by_date=baseline_by_date,
            spy_fwd_by_date=spy_fwd_by_date,
            stage_records=stage_recs,
            metadata={
                "provider": args.provider,
                "source": args.source,
                "basis": source.basis,
                "history_years": args.history_years or None,
                "cadence": args.cadence,
                "ticker_file": args.ticker_file,
                "random_sample": args.random_sample,
                "sample_seed": args.sample_seed,
                "setup_focus": args.setup_focus,
                "max_rebalance_dates": args.max_rebalance_dates,
                "rebalance_dates": [str(d.date()) for d in reb_dates],
                "tickers_scanned": processed,
                "signals": len(scored_records),
                "opportunity_count": len(opportunity_records),
                "stage_records": len(stage_recs),
                "horizons_trading_days": HORIZONS,
            },
        )
        size_mb = cache_path.stat().st_size / (1024 * 1024)
        print(f"== wrote signal cache {cache_path} ({size_mb:.1f} MB, "
              f"{len(scored_records)} records) — replay with scripts/recalibrate.py")

    out_path = Path(args.out) if args.out else (
        root / "reports" / f"{'calibration' if args.calibrate else 'backtest'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    )
    out_path.write_text(json.dumps(report, indent=2))
    print(f"\n== wrote {out_path}")
    if args.calibrate and not args.no_markdown:
        md_path = out_path.with_suffix(".md")
        md_path.write_text(markdown_report(report), encoding="utf-8")
        print(f"== wrote {md_path}")

    # --- console summary -------------------------------------------------
    def _print_block(title, block):
        print(f"\n-- {title} (3m horizon: mean / median / win% | excess mean / win%) --")
        for key, hs in block.items():
            m = hs.get("3m", {})
            ex = m.get("excess", {}) or m.get("excess_vs_spy", {})
            print(f"  {key:18s} n={m.get('n',0):5d}  "
                  f"{m.get('mean_pct','-'):>7}/{m.get('median_pct','-'):>7}/{m.get('win_rate_pct','-'):>6}  "
                  f"| {ex.get('mean_pct','-'):>7}/{ex.get('win_rate_pct','-'):>6}")

    b3 = report["baseline_all_liquid"]["3m"]
    be3 = report["baseline_excess_vs_spy"]["3m"]
    print(f"\n-- BASELINE all-liquid 3m: mean {b3.get('mean_pct')}% / median {b3.get('median_pct')}% "
          f"/ win {b3.get('win_rate_pct')}% (n={b3.get('n')}) | excess mean {be3.get('mean_pct')}%")
    _print_block("by_primary_setup", report["by_primary_setup"])
    _print_block("by_actionability", report["by_actionability"])
    _print_block("by_stage", report["by_stage"])
    _print_block("by_stage_substage", report.get("by_stage_substage", {}))
    source.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
