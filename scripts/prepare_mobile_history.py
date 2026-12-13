"""Read only compact published observations, without duplicating chart archives."""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from scripts.mobile_weekly_stages import BASELINES
from stock_scout.stage_breadth import HISTORY_FILE, HISTORY_LIMIT, METHOD_SUFFIXES, history_file, breadth_snapshot, full_session


def archived_points(head: str) -> list[dict]:
    """Seed a legacy deployment from its dated, immutable publication commits once."""
    repo = "repos/Garrincha077/StockScout-Desktop-Lab"
    prefix = "web/snapshot-data"

    def get(path: str) -> bytes:
        return subprocess.check_output(["gh", "api", "-H", "Accept: application/vnd.github+json",
                                        f"{repo}/{path}"], timeout=60)

    def artifact(commit: str, name: str):
        file = json.loads(get(f"contents/{prefix}/{quote(name)}?ref={commit}"))
        if file.get("encoding") != "base64":
            file = json.loads(get(f"git/blobs/{file['sha']}"))
        raw = base64.b64decode(file["content"])
        return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)

    points = {}
    page = 1
    while len(points) < HISTORY_LIMIT:
        commits = json.loads(get(f"commits?sha={head}&path={prefix}/manifest.json&per_page=100&page={page}"))
        for commit in commits:
            title = commit["commit"]["message"].splitlines()[0]
            match = re.fullmatch(r"Publish verified mobile scan (\d{4}-\d{2}-\d{2})(?: \([1-9]\d*\))?", title)
            if not match or match[1] in points:
                continue
            session = match[1]
            sha = commit["sha"]
            manifest = artifact(sha, "manifest.json")
            if (manifest.get("marketDataDate") != session or manifest.get("sourcePartial") is not False
                    or manifest.get("sourceReleaseEligible") is not True):
                continue
            run = manifest["latestRun"]
            folder = f"data/runs/{run}"
            stats = artifact(sha, f"{folder}/stats.json.gz")
            if full_session(stats, session):
                rows = artifact(sha, f"{folder}/stages.json.gz")
                points[session] = breadth_snapshot(rows, stats, session, run)["market"]
            if len(points) == HISTORY_LIMIT:
                break
        if len(commits) < 100:
            break
        page += 1
    return [points[day] for day in sorted(points)]


def prepare(output: Path, ref: str = "origin/mobile-live", *, bootstrap: bool = False) -> None:
    def get(name: str, optional: bool = False) -> bytes | None:
        result = subprocess.run(["git", "show", f"{ref}:web/snapshot-data/{name}"], capture_output=True)
        if result.returncode:
            if optional:
                return None
            raise ValueError("Published history artifact is missing")
        if len(result.stdout) > 40 * 1024 * 1024:
            raise ValueError("Published history artifact exceeds size bound")
        return result.stdout

    raw = get("manifest.json")
    manifest = json.loads(raw)
    run_id = manifest["latestRun"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\))?", run_id):
        raise ValueError("Invalid published run ID")
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_bytes(raw)
    for name in (BASELINES, *(history_file(s) for s in METHOD_SUFFIXES), "data/common/scan-history.json", f"data/runs/{run_id}/candidates.json"):
        compressed = get(name + ".gz", optional=True)
        plain = None if compressed is not None else get(name, optional=True)
        if compressed is None and plain is None:
            continue
        target = output / (name + ".gz" if compressed is not None else name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(compressed if compressed is not None else plain)

    history_path = output / (HISTORY_FILE + ".gz")
    if bootstrap and not history_path.exists() and not (output / HISTORY_FILE).exists():
        head = subprocess.check_output(["git", "rev-parse", ref], text=True).strip()
        points = archived_points(head)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_bytes(gzip.compress(json.dumps(points).encode(), mtime=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ref", default="origin/mobile-live")
    parser.add_argument("--bootstrap-stage-history", action="store_true")
    args = parser.parse_args()
    prepare(args.output, args.ref, bootstrap=args.bootstrap_stage_history)
