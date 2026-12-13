from __future__ import annotations

import hashlib
import json

from stock_scout.research.sidecar import merge_preferred_profiles, write_preferred_sidecar


def test_sidecar_merges_without_rewriting_candidates(tmp_path) -> None:
    candidates_path = tmp_path / "candidates.json"
    candidates_path.write_text(json.dumps([{"ticker": "AAA", "score": 10}]), encoding="utf-8")
    before = hashlib.sha256(candidates_path.read_bytes()).hexdigest()
    profile = {"version": 1, "points": 4, "score": 66.7, "coverage": 6}
    write_preferred_sidecar(tmp_path, {"version": 1, "profiles": {"AAA": profile}})

    rows = merge_preferred_profiles(json.loads(candidates_path.read_text()), tmp_path)

    assert rows[0]["ma_cluster_research"] == profile
    assert hashlib.sha256(candidates_path.read_bytes()).hexdigest() == before
