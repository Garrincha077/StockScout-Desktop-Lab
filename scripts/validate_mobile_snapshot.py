"""Validate the frozen snapshot before publishing a full nightly run."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path


def read(path: Path):
    zipped = path.with_suffix(path.suffix + ".gz")
    return json.loads(gzip.decompress(zipped.read_bytes()) if zipped.exists() else path.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("web/snapshot-data"))
    parser.add_argument("--allow-bootstrap", action="store_true")
    args = parser.parse_args()
    manifest = read(args.root / "manifest.json")
    assert manifest["schemaVersion"] == "stockscout-desktop-mobile/v1"
    assert manifest["readOnly"] is True and manifest["liveProviderCalls"] is False
    assert manifest["personalStateIncluded"] is False
    run_id = manifest["latestRun"]
    run_dir = args.root / "data" / "runs" / run_id
    candidates = read(run_dir / "candidates.json")
    assert candidates and len({c["ticker"] for c in candidates}) == len(candidates)
    coverage = read(run_dir / "chart-coverage.json")
    assert coverage["availableCharts"] > 0
    assert coverage["chartAsOf"] == manifest["marketDataDate"]
    missing = set(coverage["missingCharts"])
    stale = set(coverage["staleCharts"])
    names = {c["ticker"] for c in candidates}
    if not args.allow_bootstrap:
        stats = read(run_dir / "stats.json")
        assert stats["release_eligible"] is True and stats["partial"] is False
        assert manifest["sourceReleaseEligible"] is True and manifest["sourcePartial"] is False
        assert len(names - missing) / len(names) >= 0.99, "Candidate chart coverage below 99%"
        assert len(names - stale - missing) / len(names) >= 0.99, "Candidate data freshness below 99%"
    print(json.dumps({"runId": run_id, "candidates": len(candidates), "availableCharts": coverage["availableCharts"],
                      "candidateMissingCharts": len(names & missing), "candidateStaleCharts": len(names & stale),
                      "bootstrap": args.allow_bootstrap}))


if __name__ == "__main__":
    main()
