from __future__ import annotations

import pandas as pd
import pytest

from scripts.run_ma_cluster_stop_oracle import (
    _confirmed_swing_low,
    _position_size,
    _rankings,
    _simulate_one,
)


def _daily(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["open", "high", "low", "close"],
        index=pd.date_range("2025-01-01", periods=len(rows), freq="B"),
    )


def test_confirmed_swing_uses_two_already_closed_right_bars() -> None:
    daily = _daily([(10, 11, low, 10) for low in (9, 8, 7, 8, 9, 6, 7, 8)])
    assert _confirmed_swing_low(daily, 7) == pytest.approx(6)
    assert _confirmed_swing_low(daily, 6) == pytest.approx(7)


def test_simulator_detects_gap_and_rejects_out_of_range_risk() -> None:
    daily = _daily([(100, 101, 99, 100), (100, 101, 99, 100), (94, 96, 93, 95)])
    signal = daily.index[0].date().isoformat()
    row = _simulate_one(daily, signal, 95, 2, 0, 1, 25)
    assert row is not None
    assert row["exit_reason"] == "gap_stop"
    assert row["r"] == pytest.approx(-1.2)
    assert _simulate_one(daily, signal, 99.5, 2, 0, 1, 25) is None


def test_main_winner_requires_frozen_coverage() -> None:
    def cell(n: int, r3: float, r6: float) -> dict[str, object]:
        return {
            "full": {
                "3m": {"n": n, "mean_r": r3, "mean_net_return": 0.1},
                "6m": {"n": n, "mean_r": r6, "mean_net_return": 0.2},
            }
        }

    metrics = {
        "baseline": cell(100, 0.1, 0.2),
        "sparse": cell(20, 10.0, 10.0),
        "broad": cell(95, 0.5, 0.6),
    }
    ranked = _rankings(metrics, "baseline", 0.9)
    assert ranked["coverage_constrained"]["balanced_r"]["candidate"] == "broad"
    assert ranked["unconstrained"]["balanced_r"]["candidate"] == "sparse"


def test_position_size_applies_nav_and_adv_caps() -> None:
    outcome = {"risk_pct": 1.5, "net_return": 0.2}
    sized = _position_size(
        outcome,
        {"avg_dollar_volume_50_prior": 5_000_000},
        {
            "initial_nav": 10_000_000,
            "risk_budget_pct": 0.005,
            "max_position_pct": 0.1,
            "max_adv_pct": 0.1,
        },
    )
    assert sized["binding_constraint"] == "adv_cap"
    assert sized["allocation_dollars"] == 500_000
    assert sized["nav_contribution"] == pytest.approx(0.01)
