"""Validate the frozen snapshot before publishing a full nightly run."""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
from datetime import date
from pathlib import Path

from stock_scout.mobile_policy import MIN_CANDIDATE_FRESH_RATIO, MIN_COVERAGE_PCT


def read(path: Path):
    zipped = path.with_suffix(path.suffix + ".gz")
    return json.loads(gzip.decompress(zipped.read_bytes()) if zipped.exists() else path.read_bytes())


def validate_swing(root: Path, manifest: dict, candidates: list[dict]) -> dict:
    run_dir = root / "data" / "runs" / manifest["latestRun"]
    path = run_dir / "swing.json"
    if not path.exists() and not path.with_suffix(".json.gz").exists():
        assert not manifest.get("swingSchemaVersion"), "Advertised Swing artifact is missing"
        return {"status": "unavailable", "fresh": 0, "legacy": True}
    payload = read(path)
    session = manifest["marketDataDate"]
    assert payload["schemaVersion"] == "stockscout-swing/v1"
    assert payload["sessionDate"] == session, "Swing artifact belongs to another session"
    date.fromisoformat(session)
    rows = payload["rows"]
    assert isinstance(rows, list)
    names = [row["ticker"] for row in rows]
    assert len(names) == len(set(names)), "Duplicate Swing symbols"
    assert all(isinstance(name, str) and re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,19}", name) and ".." not in name for name in names)
    counters = {key: 0 for key in ("fresh", "stale", "missing")}
    for row in rows:
        assert "score" not in row and "trade_plan" not in row, "Swing research must remain unranked"
        status = row["quality"]["status"]
        assert status in counters
        counters[status] += 1
        assert row["quality"]["priceBasis"] == "split_only"
        observed = row.get("asOf")
        assert observed is None or date.fromisoformat(observed).isoformat() <= session, "Future Swing observation"
        if status == "fresh":
            assert observed == session, "Fresh Swing row has an older source date"
            assert isinstance(row.get("close"), (int, float)) and row["close"] > 0
        elif status == "stale":
            assert observed is not None and observed < session
        else:
            assert observed is None
        for key in ("close", "return1dPct", "gapPct", "rvol20", "avgVolume20", "avgDollarVolume20", "ytdReturnPct", "beta252SPY"):
            value = row.get(key)
            assert value is None or isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value), f"Invalid Swing {key}"
        assert row.get("new52WeekHigh") is None or isinstance(row["new52WeekHigh"], bool)
    coverage = payload["coverage"]
    assert coverage["requested"] == len(rows) == payload["universe"]["count"]
    assert all(coverage[key] == value for key, value in counters.items()), "Swing coverage counts disagree with rows"
    if coverage["status"] == "unavailable":
        assert not rows and payload["universe"].get("reason"), "Unavailable Swing artifact needs an explicit reason"
    else:
        assert coverage["status"] == ("complete" if counters["fresh"] == len(rows) else "partial")
    if "swingFreshCount" in manifest:
        assert manifest["swingFreshCount"] == counters["fresh"]
    for benchmark in payload["benchmarks"].values():
        observed = benchmark.get("asOf")
        assert observed is None or observed <= session
        if benchmark.get("return1dPct") is not None:
            assert observed == session and math.isfinite(benchmark["return1dPct"])
    excluded = read(run_dir / "excluded.json")
    ranked = {row["ticker"] for row in [*candidates, *excluded]}
    for row in rows:
        if row["quality"]["status"] != "fresh":
            continue
        name = "_" + row["ticker"] if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", row["ticker"], re.I) else row["ticker"]
        detail = read(run_dir / "details" / f"{name}.json")
        assert detail["row"]["ticker"] == row["ticker"] and detail.get("swing_context") == row
        bars = read(run_dir / "ohlcv" / f"{name}.json")
        assert bars and all(bar["time"] <= session for bar in bars), "Swing chart missing or contains a future bar"
        if row["ticker"] not in ranked:
            assert detail["row"]["score"] is None and detail["row"].get("trade_plan") is None
            assert detail["row"]["actionability"] == "swing_only" and not detail.get("setups") and detail.get("ai") is None
            assert bars[-1]["time"] == session, "Swing-only chart does not reach its fresh research session"
            assert math.isclose(bars[-1]["close"], row["close"], rel_tol=1e-9, abs_tol=1e-8), "Swing-only chart price disagrees with research"
    return {"status": coverage["status"], **counters}


def validate_breadth(root: Path, run_dir: Path, session: str, method: str = "") -> None:
    from stock_scout.stage_breadth import HISTORY_LIMIT, history_file, breadth_snapshot, full_session

    stats = read(run_dir / "stats.json")
    assert full_session(stats, session), "Stage breadth requires a complete session"
    original = read(run_dir / "stages.json")
    actual = read(run_dir / f"stage-breadth{method}.json")
    if method:
        membership = {r["ticker"]: r for r in original}
        rows = read(run_dir / "stage-comparison.json")
        replica_version = actual["market"].get("replicaVersion")
        assert replica_version in (None, 2), "Unsupported stage replica"
        indicators = ("price", "sma10", "sma40") if replica_version is None else ("price", "sma10", "sma30", "sma40")
        for row in rows:
            source = membership[row["ticker"]]
            assert row["stockScoutStage"] == source["stage"] and row["sector"] == ((source.get("sector") or "").strip() or None)
            assert all(math.isfinite(row[k]) and row[k] > 0 for k in indicators)
        expected = breadth_snapshot(rows, {}, session, run_dir.name, blend=method == "-blend")
        if replica_version is not None:
            expected["market"]["replicaVersion"] = replica_version
        coverage = actual["coverage"]
        assert coverage["scanned"] == len(original) == len(rows) + coverage["missingFreshChart"] + coverage["insufficientHistory"]
        expected["coverage"] = coverage
    else:
        expected = breadth_snapshot(original, stats, session, run_dir.name)
    assert actual == json.loads(json.dumps(expected)), "Market or sector counts disagree with stage rows"
    history = read(root / history_file(method))
    dates = [p["date"] for p in history]
    assert 0 < len(history) <= HISTORY_LIMIT and dates == sorted(set(dates))
    assert history[-1] == actual["market"], "Last history point must match the displayed run"
    for point in history:
        assert point.get("replicaVersion") == actual["market"].get("replicaVersion")
        counts = point["counts"]
        assert set(counts) == {"1", "2", "3", "4"} and all((type(n) is int or method == "-blend" and type(n) is float and (n * 2).is_integer()) and n >= 0 for n in counts.values())
        assert sum(counts.values()) == point["total"] and point["date"] <= session


def validate_snapshot(root: Path, allow_bootstrap=False) -> dict:
    manifest = read(root / "manifest.json")
    assert manifest["schemaVersion"] == "stockscout-desktop-mobile/v1"
    assert manifest["readOnly"] is True and manifest["liveProviderCalls"] is False
    assert manifest["personalStateIncluded"] is False
    run_id = manifest["latestRun"]
    run_dir = root / "data" / "runs" / run_id
    if manifest.get("stageBreadthVersion") == 1:
        validate_breadth(root, run_dir, manifest["marketDataDate"])
    if manifest.get("stageMethodsVersion") == 1:
        for method in ("-ma1040", "-blend"):
            validate_breadth(root, run_dir, manifest["marketDataDate"], method)
    candidates = read(run_dir / "candidates.json")
    assert candidates and len({c["ticker"] for c in candidates}) == len(candidates)
    coverage = read(run_dir / "chart-coverage.json")
    assert coverage["availableCharts"] > 0
    assert coverage["chartAsOf"] == manifest["marketDataDate"]
    missing = set(coverage["missingCharts"])
    stale = set(coverage["staleCharts"])
    names = {c["ticker"] for c in candidates}
    swing = validate_swing(root, manifest, candidates)
    if not allow_bootstrap:
        stats = read(run_dir / "stats.json")
        assert stats["release_eligible"] is True and stats["partial"] is False
        assert manifest["sourceReleaseEligible"] is True and manifest["sourcePartial"] is False
        assert float(stats.get("coverage_pct") or 0) >= MIN_COVERAGE_PCT, "Scan coverage below 95%"
        assert len(names - missing) / len(names) >= MIN_CANDIDATE_FRESH_RATIO, "Candidate chart coverage below 95%"
        assert len(names - stale - missing) / len(names) >= MIN_CANDIDATE_FRESH_RATIO, "Candidate data freshness below 95%"
    return {"runId": run_id, "candidates": len(candidates), "availableCharts": coverage["availableCharts"],
                      "candidateMissingCharts": len(names & missing), "candidateStaleCharts": len(names & stale),
                      "bootstrap": allow_bootstrap, "swing": swing}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("web/snapshot-data"))
    parser.add_argument("--allow-bootstrap", action="store_true")
    args = parser.parse_args()
    print(json.dumps(validate_snapshot(args.root, args.allow_bootstrap)))


if __name__ == "__main__":
    main()
