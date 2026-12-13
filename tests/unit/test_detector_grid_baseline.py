from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]


def _load_grid_module():
    spec = importlib.util.spec_from_file_location(
        "stock_scout_detector_grids", REPO / "scripts" / "detector_grids.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_detector_grid_uses_the_cached_all_liquid_cohort(tmp_path, monkeypatch) -> None:
    """A setup-bearing row must never silently become the benchmark universe."""
    grids = _load_grid_module()
    monkeypatch.setattr(grids, "CACHE", tmp_path)
    payload = {
        # The only setup-bearing name had a large winner.
        "records": [{"ticker": "SIGNAL", "date": "2024-01-31", "fwd": {"3m": 0.50, "6m": 0.40}}],
        # The actual prefilter-passing liquid cohort contains three names.
        "baseline_by_date": {
            "2024-01-31": {"3m": [0.10, -0.10, 0.00], "6m": [0.06, -0.02, 0.02]}
        },
    }
    with gzip.open(tmp_path / "fixture.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(payload, fh)

    rows, baseline_by_date = grids._load(("fixture",))
    baseline = grids._baselines(baseline_by_date)

    assert rows == payload["records"]
    assert baseline[("2024-01-31", "3m")] == 0.0
    assert baseline[("2024-01-31", "6m")] == 0.02


def test_detector_grid_refuses_overlapping_baseline_dates(tmp_path, monkeypatch) -> None:
    grids = _load_grid_module()
    monkeypatch.setattr(grids, "CACHE", tmp_path)
    for name in ("a", "b"):
        with gzip.open(tmp_path / f"{name}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump(
                {
                    "records": [],
                    "baseline_by_date": {"2024-01-31": {"3m": [0.01], "6m": [0.02]}},
                },
                fh,
            )

    import pytest

    with pytest.raises(ValueError, match="overlap"):
        grids._load(("a", "b"))
