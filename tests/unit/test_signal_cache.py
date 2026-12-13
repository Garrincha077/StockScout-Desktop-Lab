"""The cache is only worth having if a replay is the same analysis.

If a round trip changes a single aggregate, every threshold decision taken from
a replayed report is taken from different numbers than the scan produced - and
nothing would say so. So the test compares the finished calibration report, not
the raw dicts: that is the artifact decisions are actually made from.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_scout.backtest.calibration import build_calibration_report
from stock_scout.backtest.opportunities import opportunity_record
from stock_scout.backtest.signal_cache import (
    CACHE_VERSION,
    describe,
    read_cache,
    split_dates,
    write_cache,
)

DATES = ["2024-01-31", "2024-02-29", "2024-03-29", "2024-04-30", "2024-05-31"]
HORIZONS = ("1m", "3m", "6m")


def _records(n_per_date: int = 40) -> list[dict]:
    rng = np.random.default_rng(7)
    out = []
    for di, d in enumerate(DATES):
        for i in range(n_per_date):
            fwd = {h: float(rng.normal(0.02, 0.10)) for h in HORIZONS}
            out.append({
                "ticker": f"T{i:03d}",
                "date": d,
                "fwd": fwd,
                "sfwd": {h: 0.01 * (di + 1) for h in HORIZONS},
                "primary_setup": ["minervini", "accumulation_base", "guppy"][i % 3],
                "triggered_setups": ["minervini"] if i % 3 == 0 else ["guppy"],
                "setup_combo": "minervini" if i % 3 == 0 else "guppy",
                "score": float(50 + i % 40),
                "focus_score": float(50 + i % 40),
                "actionability": ["actionable_now", "near", "watch"][i % 3],
                "rs_rating": int(40 + (i * 7) % 60),
                "rs_score_3m": float(rng.normal()),
                "accumulation_score": float(40 + (i * 3) % 50),
                "institutional_footprint_score": float(30 + (i * 5) % 60),
                "support_volume_events": int(i % 6),
                "dryup_after_accumulation": bool(i % 2),
                "accumulation_phase": ["quiet_accumulation", "markup", None][i % 3],
                # A detector is free to put anything in raw_features, so the
                # cache has to survive the types one actually can.
                "guppy_raw_features": {
                    "width_pct": np.float64(1.25),
                    "bars": np.int64(30),
                    "asof": pd.Timestamp("2024-01-31"),
                },
            })
    return out


def _baseline_by_date() -> dict:
    rng = np.random.default_rng(11)
    return {d: {h: [float(x) for x in rng.normal(0.01, 0.08, 60)] for h in HORIZONS} for d in DATES}


def _spy_fwd_by_date() -> dict:
    return {d: {h: 0.01 * (i + 1) for h in HORIZONS} for i, d in enumerate(DATES)}


def _build(records, baseline_by_date, spy_fwd_by_date):
    return build_calibration_report(
        records=records,
        baseline_by_date=baseline_by_date,
        spy_fwd_by_date=spy_fwd_by_date,
        metadata={"source": "duckdb", "cadence": "monthly"},
        min_sample=10,
    )


def _strip_volatile(report: dict) -> dict:
    out = dict(report)
    out.pop("generated_utc", None)
    return out


def test_a_replay_is_the_same_analysis(tmp_path):
    records, base, spy = _records(), _baseline_by_date(), _spy_fwd_by_date()
    direct = _build(records, base, spy)

    path = write_cache(
        tmp_path / "cache.json.gz",
        records=records,
        baseline_by_date=base,
        spy_fwd_by_date=spy,
        stage_records=[],
        metadata={"source": "duckdb", "cadence": "monthly", "rebalance_dates": DATES},
    )
    loaded = read_cache(path)
    replayed = _build(loaded["records"], loaded["baseline_by_date"], loaded["spy_fwd_by_date"])

    assert _strip_volatile(replayed) == _strip_volatile(direct)


def test_numpy_and_timestamps_in_raw_features_do_not_lose_the_run(tmp_path):
    """Hours of scanning must not be thrown away because one detector returned
    a numpy float."""
    path = write_cache(
        tmp_path / "c.json.gz",
        records=_records(2),
        baseline_by_date=_baseline_by_date(),
        spy_fwd_by_date=_spy_fwd_by_date(),
        stage_records=[],
        metadata={},
    )
    raw = read_cache(path)["records"][0]["guppy_raw_features"]
    assert raw["width_pct"] == 1.25
    assert raw["bars"] == 30
    assert raw["asof"].startswith("2024-01-31")


def test_something_genuinely_unserialisable_still_raises(tmp_path):
    with pytest.raises(TypeError):
        write_cache(
            tmp_path / "c.json.gz",
            records=[{"date": DATES[0], "obj": object()}],
            baseline_by_date={},
            spy_fwd_by_date={},
            stage_records=[],
            metadata={},
        )


def test_a_partial_write_never_replaces_a_good_cache(tmp_path):
    """The write goes to .tmp and is renamed, so a crash mid-write leaves the
    previous cache intact rather than a truncated gzip nothing can read."""
    path = tmp_path / "c.json.gz"
    write_cache(path, records=_records(2), baseline_by_date={}, spy_fwd_by_date={},
                stage_records=[], metadata={"n": 1})
    with pytest.raises(TypeError):
        write_cache(path, records=[{"obj": object()}], baseline_by_date={},
                    spy_fwd_by_date={}, stage_records=[], metadata={"n": 2})
    assert read_cache(path)["metadata"]["n"] == 1


def test_a_cache_from_another_version_is_refused_not_misread(tmp_path):
    import gzip
    import json

    path = tmp_path / "old.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump({"cache_version": CACHE_VERSION + 1, "records": []}, fh)
    with pytest.raises(ValueError, match="version"):
        read_cache(path)


def test_the_holdout_split_is_by_time_and_disjoint():
    """A random split leaks: dates days apart share most of their forward
    window, so a randomly held-out date is visible from its neighbours."""
    tune, test = split_dates(DATES, 0.4)
    assert tune == DATES[:3]
    assert test == DATES[3:]
    assert not set(tune) & set(test)
    assert max(tune) < min(test)


def test_no_holdout_keeps_every_date_for_tuning():
    tune, test = split_dates(DATES, 0.0)
    assert tune == DATES and test == []


def test_holdout_never_leaves_the_tuning_set_empty():
    tune, test = split_dates(DATES, 1.0)
    assert len(tune) >= 1 and len(test) == len(DATES) - len(tune)


def _records_with_raw_blocks(n_per_date: int = 40) -> list[dict]:
    """Records carrying every setup's raw_features, the way a real scan writes them.

    The guppy block gets the keys `evaluate_guppy_grid` actually reads, so that
    dropping it is *visible* in the report — a test where the kept block made no
    difference would pass just as happily if pruning threw away everything.
    """
    out = _records(n_per_date)
    for i, rec in enumerate(out):
        rec["triggered_setups"] = ["guppy"] if i % 2 else ["minervini", "guppy"]
        rec["guppy_raw_features"] = {
            "bars_since_guppy_rwb_cross": i % 20,
            "guppy_spread_pct": 0.5 + (i % 7) * 0.6,
            "guppy_rlc": 3 + (i % 5),
        }
        for block in ("setup", "long_base", "ema_stack", "rwb_squeeze"):
            rec[f"{block}_raw_features"] = {f"{block}_f{j}": float(j + i) for j in range(12)}
    return out


def test_dropping_unread_raw_features_does_not_change_the_report(tmp_path):
    """The whole justification for pruning: it is a memory saving, not an
    analysis change. If a single aggregate moved, every threshold decision
    taken from a pruned replay would come from different numbers than the scan
    produced, and nothing would say so."""
    records, base, spy = _records_with_raw_blocks(), _baseline_by_date(), _spy_fwd_by_date()
    path = write_cache(tmp_path / "c.json.gz", records=records, baseline_by_date=base,
                       spy_fwd_by_date=spy, stage_records=[], metadata={})

    full = read_cache(path)
    pruned = read_cache(path, keep_raw_features={"guppy_raw_features"})

    assert _strip_volatile(_build(pruned["records"], base, spy)) == \
           _strip_volatile(_build(full["records"], base, spy))


def test_pruning_keeps_the_named_block_and_drops_the_others(tmp_path):
    path = write_cache(tmp_path / "c.json.gz", records=_records_with_raw_blocks(4),
                       baseline_by_date=_baseline_by_date(), spy_fwd_by_date=_spy_fwd_by_date(),
                       stage_records=[], metadata={})
    rec = read_cache(path, keep_raw_features={"guppy_raw_features"})["records"][0]

    assert rec["guppy_raw_features"]["guppy_rlc"] == 3
    assert not [k for k in rec if k.endswith("_raw_features") and k != "guppy_raw_features"]
    # Everything that is not a raw-feature block survives untouched.
    assert rec["primary_setup"] and rec["fwd"] and rec["date"]


def test_dropping_a_block_the_report_does_read_is_visible(tmp_path):
    """Teeth for the two tests above. `evaluate_guppy_grid` reads
    `guppy_raw_features`, so pruning it away has to move the report - otherwise
    'the report did not change' would prove nothing about what was kept."""
    records, base, spy = _records_with_raw_blocks(), _baseline_by_date(), _spy_fwd_by_date()
    path = write_cache(tmp_path / "c.json.gz", records=records, baseline_by_date=base,
                       spy_fwd_by_date=spy, stage_records=[], metadata={})

    kept = _build(read_cache(path, keep_raw_features={"guppy_raw_features"})["records"], base, spy)
    gutted = _build(read_cache(path, keep_raw_features=set())["records"], base, spy)

    assert kept["tuning"]["guppy"] != gutted["tuning"]["guppy"]


def test_the_default_read_still_keeps_every_raw_block(tmp_path):
    """A caller that has not thought about which blocks it needs loses none."""
    path = write_cache(tmp_path / "c.json.gz", records=_records_with_raw_blocks(4),
                       baseline_by_date={}, spy_fwd_by_date={}, stage_records=[], metadata={})
    rec = read_cache(path)["records"][0]
    assert {k for k in rec if k.endswith("_raw_features")} == {
        "guppy_raw_features", "setup_raw_features", "long_base_raw_features",
        "ema_stack_raw_features", "rwb_squeeze_raw_features",
    }


def test_describe_says_what_is_in_the_cache():
    text = describe({
        "records": [{}, {}],
        "stage_records": [{}],
        "metadata": {"rebalance_dates": DATES, "source": "duckdb",
                     "basis": "split_only", "cadence": "monthly"},
    })
    assert "2 signals" in text and "5 rebalance dates" in text and "split_only" in text


def test_opportunities_are_opt_in_and_keep_non_triggered_setup_evaluations(tmp_path):
    from stock_scout.setups.base import SetupResult

    opportunity = opportunity_record(
        ticker="AAA",
        as_of=DATES[0],
        fwd={"1m": 0.03, "3m": 0.08, "6m": 0.12},
        sfwd={"1m": 0.01, "3m": 0.02, "6m": 0.04},
        rs_score=1.2,
        rs_rating=91.0,
        features={"close": 100.0, "rs_rating": 91.0, "not_scalar": {"x": 1}},
        results=[SetupResult(
            setup_name="tight_breakout",
            triggered=False,
            failed_conditions=["no_atr_contraction(0.90)"],
            raw_features={"atr10_over_atr50": 0.9},
            trigger_level=105.0,
            invalidation_level=95.0,
        )],
    )
    path = write_cache(
        tmp_path / "c.json.gz", records=[], opportunities=[opportunity],
        baseline_by_date={}, spy_fwd_by_date={}, stage_records=[],
        metadata={"opportunity_count": 1},
    )

    assert read_cache(path)["opportunities"] == []
    loaded = read_cache(path, include_opportunities=True)["opportunities"]
    assert loaded[0]["path_key"] == "AAA|2024-01-31"
    setup = loaded[0]["setup_evaluations"]["tight_breakout"]
    assert not setup["triggered"]
    assert setup["failed_conditions"] == ["no_atr_contraction(0.90)"]
    assert setup["raw_features"]["atr10_over_atr50"] == 0.9
