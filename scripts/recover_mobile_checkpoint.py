"""Scheduled retries publish a validated durable artifact before considering scans."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from scripts.mobile_checkpoint import verify_checkpoint
from scripts.publish_mobile_release import PUBLIC, release
from scripts.run_mobile_nightly import completed_session
from scripts.validate_mobile_snapshot import validate_snapshot
from scripts.verify_mobile_publication import fetch_json

REPO = "Garrincha077/StockScout-Desktop-Lab"


def github(path):
    result = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError("checkpoint_listing_unavailable")
    return json.loads(result.stdout)


def recover(session: str, source_commit: str, *, get=github, downloader=None, publisher=release, public_get=fetch_json) -> dict:
    health = public_get(PUBLIC + "/api/health")
    if (health.get("sourceSession") == session and health.get("ok") is True and health.get("readOnly") is True
            and health.get("releaseEligible") is True and health.get("sourcePartial") is False):
        return {"recovered": False, "satisfied": True, "reason": "session_already_public", "session": session}
    started = time.monotonic()
    runs = get("actions/workflows/mobile-nightly.yml/runs?branch=main&per_page=10")["workflow_runs"]
    downloads = 0
    for run in runs:
        if str(run["id"]) == os.environ.get("GITHUB_RUN_ID"):
            continue
        if time.monotonic() - started > 240 or downloads >= 4:
            break
        artifacts = get(f"actions/runs/{run['id']}/artifacts?per_page=100")["artifacts"]
        by_name = {row["name"]: row for row in artifacts if not row.get("expired") and row.get("size_in_bytes", 0) < 800 * 1024 * 1024}
        for stage in ("enriched", "core"):
            name = f"mobile-checkpoint-{stage}-{run['id']}"
            if name not in by_name or downloads >= 4:
                continue
            downloads += 1
            with tempfile.TemporaryDirectory(prefix="stockscout-recover-") as temporary:
                root = Path(temporary)
                try:
                    if downloader:
                        downloader(run["id"], name, root)
                    else:
                        subprocess.run(["gh", "run", "download", str(run["id"]), "--repo", REPO, "--name", name, "--dir", str(root)],
                                       check=True, capture_output=True, timeout=180)
                    proof = verify_checkpoint(root)
                    if proof["sessionDate"] != session:
                        continue
                    validate_snapshot(root)
                except (ValueError, AssertionError, KeyError, OSError, subprocess.SubprocessError):
                    continue
                # A healthy finished package exists. Publication failure must
                # fail this retry, rather than trigger an expensive new ranking.
                publisher(root, source_commit, Path("work/mobile-publication-status.json"))
                return {"recovered": True, "satisfied": True, "sourceRun": run["id"], "stage": stage, "session": session}
    return {"recovered": False, "reason": "no_matching_healthy_checkpoint", "session": session}


def main():
    if not os.environ.get("VERCEL_TOKEN") or not os.environ.get("VERCEL_AUTOMATION_BYPASS_SECRET"):
        result = {"recovered": False, "reason": "deployment_credentials_unavailable"}
    else:
        session = completed_session(datetime.now(timezone.utc)).isoformat()
        result = recover(session, os.environ["GITHUB_SHA"])
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write("recovered=" + str(result["recovered"]).lower() + "\n")
            output.write("satisfied=" + str(result.get("satisfied", False)).lower() + "\n")
    path = Path("work/mobile-checkpoint-recovery-status.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
