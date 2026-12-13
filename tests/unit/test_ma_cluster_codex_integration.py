from __future__ import annotations

import inspect
from pathlib import Path

from stock_scout.config.schema import Settings
from stock_scout.pipeline.orchestrator import PipelineRunner
from stock_scout.scoring.models import Candidate

ROOT = Path(__file__).resolve().parents[2]


def test_config_and_pipeline_register_ma_cluster_detector():
    settings = Settings()
    assert settings.setups.ma_cluster_volume_breakout.enabled is True
    source = inspect.getsource(PipelineRunner.__init__)
    assert "MAClusterVolumeBreakoutDetector" in source
    assert "settings.setups.ma_cluster_volume_breakout" in source


def test_candidate_serializes_ma_cluster_audit_fields():
    candidate = Candidate(
        ticker="EXMP",
        as_of="2026-08-03",
        ma_cluster_score=81.5,
        ma_cluster_phase="one_day_thrust",
        ma_cluster_width_pct=5.4,
        ma_cluster_breakout_rel_volume_20d=2.2,
        ma_cluster_mas_crossed=5,
        ma_cluster_research={
            "version": 1,
            "timeframe": "daily",
            "points": 4,
            "score": 66.7,
            "coverage": 6,
            "components": {},
            "metrics": {},
            "archetype": "tight_efficient",
            "archetype_confidence": 75.0,
            "archetype_scores": {"tight_efficient": 75.0},
            "warnings": [],
            "source": "ma_cluster_preferred_research_v1",
        },
    )
    dumped = candidate.model_dump()
    assert dumped["ma_cluster_score"] == 81.5
    assert dumped["ma_cluster_phase"] == "one_day_thrust"
    assert dumped["ma_cluster_mas_crossed"] == 5
    assert dumped["ma_cluster_research"]["points"] == 4


def test_api_and_web_surface_the_new_setup():
    api_source = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    launch_source = (ROOT / "web" / "src" / "components" / "LaunchSetupsView.tsx").read_text(encoding="utf-8")
    breakdown_source = (ROOT / "web" / "src" / "components" / "SetupBreakdownTable.tsx").read_text(encoding="utf-8")
    assert 'ma_cluster_score=c.get("ma_cluster_score")' in api_source
    assert 'preset === "ma_cluster"' in launch_source
    assert 'accessorKey: "ma_cluster_score"' in launch_source
    assert '"ma_cluster_volume_breakout"' in breakdown_source
