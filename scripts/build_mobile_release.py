"""Freeze a completed core or enriched release without changing its rankings."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from scripts.mobile_checkpoint import seal


def run(*command, **kwargs):
    subprocess.run([str(item) for item in command], check=True, **kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--stage", choices=["core", "enriched"], required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    root = Path.cwd().resolve()
    report = (root / "reports" / args.run).resolve()
    assert report.parent == root / "reports" and report.is_dir()
    output = args.output.resolve()
    assert not output.is_relative_to(root), "Release must be outside the checkout"
    assert not output.exists(), "Use a separate output for each release"
    now = datetime.now(timezone.utc).isoformat()
    state_path = report / "mobile_workflow_status.json"
    if args.stage == "core":
        audit = json.loads((report / "mobile_candidate_freshness.json").read_text())
        state = {"schemaVersion": "stockscout-workflow-status/v1", "sessionDate": args.session,
                 "sourceCommit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                 "stage": "core", "updatedAt": now, "modules": {
                     "core": {"status": "complete", "fresh": audit["fresh"], "total": audit["candidates"]},
                     **{name: {"status": "pending"} for name in ("etfs", "swing", "fundamentals", "ipo")},
                     "publication": {"status": "gated", "verification": "exact_build_before_promotion"}}}
    else:
        state = json.loads(state_path.read_text())
        state.update(stage="enriched", updatedAt=now)
        for name, module in state["modules"].items():
            if name != "publication" and module.get("status") == "pending":
                module.update(status="failed", errorCode="stage_incomplete")
    state_path.write_text(json.dumps(state), encoding="utf-8")
    # Reuse cached private observations with their original observation dates.
    if args.stage == "core" or not (root / "work/fundamentals-private.json").exists():
        try:
            run(sys.executable, "scripts/enrich_mobile_fundamentals.py", "--session", args.session,
                "--report-dir", report, "--no-refresh", "--output", "work/fundamentals-private.json", timeout=120)
        except (subprocess.SubprocessError, OSError):
            (root / "work/fundamentals-private.json").unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="stockscout-release-") as temporary:
        copied = Path(temporary)
        shutil.copy2(root / "data/market/market.duckdb", copied / "market.duckdb")
        extra = []
        if (root / "data/market/swing.duckdb").exists():
            shutil.copy2(root / "data/market/swing.duckdb", copied / "swing.duckdb")
            extra = ["--swing-db", copied / "swing.duckdb"]
        run(sys.executable, "scripts/export_mobile_snapshot.py", "--source-root", root,
            "--market-db", copied / "market.duckdb", "--run", args.run, "--output", output, *extra, timeout=900)
        previous = copied / "previous"
        run(sys.executable, "scripts/prepare_mobile_history.py", "--output", previous, "--bootstrap-stage-history", timeout=600)
        run(sys.executable, "scripts/mobile_snapshot_history.py", "--current", output, "--previous", previous, timeout=120)
    if (root / "work/fundamentals-private.json").exists() and os.environ.get("FUNDAMENTALS_DATA_KEY"):
        try:
            run("node", "scripts/encrypt_mobile_fundamentals.mjs", "work/fundamentals-private.json", output, timeout=120)
        except (subprocess.SubprocessError, OSError):
            (output / "private/fundamentals.enc.json").unlink(missing_ok=True)
    run(sys.executable, "scripts/validate_mobile_snapshot.py", "--root", output, timeout=180)
    seal(output)


if __name__ == "__main__":
    main()
