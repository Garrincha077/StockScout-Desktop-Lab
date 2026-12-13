from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from stock_scout.ranker.io_schema import RankedCandidate
from stock_scout.scoring.models import Candidate


def _default(o: Any):
    if is_dataclass(o):
        return asdict(o)
    if hasattr(o, "model_dump"):
        return o.model_dump()
    if hasattr(o, "isoformat"):
        return o.isoformat()
    raise TypeError(f"Not serializable: {type(o)}")


def write_candidates_json(path: str | Path, candidates: list[Candidate]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = [c.model_dump() for c in candidates]
    p.write_text(json.dumps(data, indent=2, default=_default), encoding="utf-8")
    return p


def write_excluded_json(path: str | Path, excluded: list[Candidate]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = [c.model_dump() for c in excluded]
    p.write_text(json.dumps(data, indent=2, default=_default), encoding="utf-8")
    return p


def write_ranked_json(path: str | Path, ranked: list[RankedCandidate]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = [r.model_dump() for r in ranked]
    p.write_text(json.dumps(data, indent=2, default=_default), encoding="utf-8")
    return p


def write_stages_json(path: str | Path, stage_rows: list[dict]) -> Path:
    """Full-universe Weinstein stage classification (one row per scanned ticker)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Sort by stage then RS rating desc so Stage 2 leaders surface first.
    rows = sorted(
        stage_rows,
        key=lambda r: (r.get("stage", 9), -(r.get("rs_rating") or 0)),
    )
    p.write_text(json.dumps(rows, indent=2, default=_default), encoding="utf-8")
    return p


def write_groups_json(path: str | Path, groups: dict) -> Path:
    """GICS sector/industry RS leaderboard ({"sectors": [...], "industries": [...]})."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(groups, indent=2, default=_default), encoding="utf-8")
    return p


def write_returns_json(path: str | Path, data: dict) -> Path:
    """Cross-asset Returns Leaderboard ({"as_of": ..., "windows": {...}})."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, default=_default), encoding="utf-8")
    return p


def write_run_metadata(path: str | Path, metadata: dict) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(metadata, indent=2, default=_default), encoding="utf-8")
    return p


def write_prompt_artifacts(dir_path: str | Path, ranker_input_json: str, ranker_raw_response: str) -> None:
    d = Path(dir_path)
    d.mkdir(parents=True, exist_ok=True)
    (d / "ranker_input.json").write_text(ranker_input_json, encoding="utf-8")
    (d / "ranker_raw_response.json").write_text(ranker_raw_response, encoding="utf-8")
