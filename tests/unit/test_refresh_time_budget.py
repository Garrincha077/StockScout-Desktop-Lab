"""The refresh budget has to stop the process, not just be checked by it.

The night of 2026-07-30 failed and failed silently. Reconstructed from
`logs/daily_automation_20260730_222714.log`:

    22:28:22  marketdata refresh ... --time-budget-seconds 900
    22:46:25  Command timed out after 1080s

The refresh ran **1080 seconds under a 900 second budget**. The budget was not
ignored - it was consulted, at the only two places it ever is: between bulk
batches and between tickers. Neither binds while a unit of work is running, and
the log shows why that mattered that night: individual fetches were failing with
`curl: (28) Connection timed out after 10015 milliseconds`, so a batch of a
hundred tickers could burn minutes without ever reaching a checkpoint.

The external kill then arrived mid-write and left a WAL that could not be
replayed, which is what actually broke the night.

The first clean night after the competing app was switched off - 2026-07-31 -
refreshed in **422 seconds**, so the budget itself was never the problem. A
timeout of 900s against a 422s job is a 2.1x margin; the defect was that the
margin could be crossed without anything noticing.
"""
from __future__ import annotations

import pytest

from stock_scout.data.marketdata import _budget_too_thin


def test_a_budget_of_zero_is_no_budget():
    assert _budget_too_thin(10_000.0, 500.0, 0.0) is False
    assert _budget_too_thin(10_000.0, 500.0, -1.0) is False


def test_nothing_is_predicted_before_the_first_batch_is_timed():
    # No observation yet, so no guess. The plain elapsed check still applies.
    assert _budget_too_thin(880.0, 0.0, 900.0) is False


def test_the_night_that_failed_would_have_stopped_itself():
    # 880s spent of a 900s budget, and batches have been taking 200s. Starting
    # another lands at 1080 - which is exactly where the external kill fell.
    assert _budget_too_thin(880.0, 200.0, 900.0) is True


def test_a_batch_that_still_fits_is_allowed_to_start():
    assert _budget_too_thin(400.0, 60.0, 900.0) is False


def test_the_boundary_stops_rather_than_starts():
    # Landing exactly on the budget counts as over: the point is to finish
    # inside it, not to finish at it.
    assert _budget_too_thin(700.0, 200.0, 900.0) is True
    assert _budget_too_thin(699.0, 200.0, 900.0) is False


def test_a_fast_run_is_never_interrupted():
    """The clean night of 2026-07-31, to scale.

    422s of work under a 900s budget with batches around 8s. Nothing here
    should trip, or the fix would be buying reliability by throwing away data.
    """
    for elapsed in (0.0, 100.0, 300.0, 422.0):
        assert _budget_too_thin(elapsed, 8.0, 900.0) is False


@pytest.mark.parametrize("slowest", [0.5, 8.0, 60.0, 200.0, 600.0])
def test_the_rule_is_monotone_in_elapsed_time(slowest):
    """Once it says stop it must keep saying stop.

    A predicate that flickered would let a batch start on the second ask after
    refusing on the first.
    """
    tripped = False
    for elapsed in range(0, 1000, 10):
        now = _budget_too_thin(float(elapsed), slowest, 900.0)
        if tripped:
            assert now, f"un-tripped at elapsed={elapsed}, slowest={slowest}"
        tripped = tripped or now
