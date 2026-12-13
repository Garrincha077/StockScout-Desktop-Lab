from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from stock_scout.pipeline.prefilter import PrefilterResult
from stock_scout.setups.base import SetupResult


def _load_backtest_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "backtest.py"
    spec = importlib.util.spec_from_file_location("stock_scout_backtest_script", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_weekly_rebalance_dates_are_more_frequent_and_point_in_time():
    backtest = _load_backtest_module()
    idx = pd.bdate_range("2024-01-02", "2025-03-31")

    weekly = backtest._rebalance_dates(idx, "weekly", None)
    monthly = backtest._rebalance_dates(idx, "monthly", None)

    assert len(weekly) > len(monthly)
    assert all(d in idx for d in weekly)
    assert weekly[-1] <= idx[-(backtest.MAX_HORIZON + 1)]


def test_scan_keeps_a_non_triggered_prefilter_opportunity(monkeypatch):
    backtest = _load_backtest_module()
    as_of = pd.Timestamp("2024-06-28")
    idx = pd.bdate_range("2023-01-02", "2025-01-31")
    daily = pd.DataFrame({"close": range(10, 10 + len(idx))}, index=idx)

    class Source:
        def daily(self, _ticker):
            return daily

        def weekly(self, _ticker):
            return None

    class Detector:
        def detect(self, *_args):
            return SetupResult(
                setup_name="tight_breakout", triggered=False,
                failed_conditions=["no_atr_contraction(0.90)"],
                raw_features={"atr10_over_atr50": 0.9},
            )

    class BrokenDetector:
        name = "broken"

        def detect(self, *_args):
            raise RuntimeError("fixture error")

    monkeypatch.setattr(backtest, "compute_indicators", lambda *args: daily)
    monkeypatch.setattr(backtest, "latest_features", lambda *_args: {"rs_score_6m": 2.0})
    monkeypatch.setattr(backtest, "prefilter", lambda *_args: PrefilterResult(passed=True))
    monkeypatch.setattr(backtest, "_fwd_returns", lambda *_args: {h: 0.1 for h in backtest.HORIZONS})
    backtest._WORKER.clear()
    backtest._WORKER.update({
        "source": Source(), "settings": SimpleNamespace(prefilter=object()), "min_hist": 1,
        "spy_close": daily["close"], "sma200_lb": 20,
        "reb_dates": [as_of], "spy_fwd_cache": {as_of: {h: 0.01 for h in backtest.HORIZONS}},
        "stages_only": False, "detectors": [Detector(), BrokenDetector()], "spy_weekly_close": None,
    })

    payload = backtest._scan_ticker("AAA")

    assert payload is not None
    assert payload["signals"] == []
    assert len(payload["opportunities"]) == 1
    assert payload["opportunities"][0]["results"][0].failed_conditions == ["no_atr_contraction(0.90)"]
    failed = payload["opportunities"][0]["results"][1]
    assert failed.setup_name == "broken"
    assert failed.failed_conditions == ["detector_error:RuntimeError"]
