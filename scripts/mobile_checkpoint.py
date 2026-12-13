"""Integrity-sealed public snapshot plus encrypted financial envelope; never a DB."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

SCHEMA = "stockscout-mobile-checkpoint/v1"
INDEX = "checkpoint.json"


def inventory(root: Path) -> dict[str, str]:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("checkpoint_symlink")
        if not path.is_file() or path.name == INDEX and path.parent == root:
            continue
        relative = path.relative_to(root).as_posix()
        allowed = relative == "manifest.json" or relative.startswith("data/") and (relative.endswith(".json") or relative.endswith(".json.gz"))
        allowed |= relative == "private/fundamentals.enc.json"
        if not allowed:
            raise ValueError("checkpoint_unexpected_file")
        files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    if "manifest.json" not in files or not any(name.startswith("data/runs/") for name in files):
        raise ValueError("checkpoint_missing_snapshot")
    return files


def seal(root: Path) -> dict:
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    result = {"schemaVersion": SCHEMA, "sourceCommit": manifest["sourceCommit"],
              "snapshotId": manifest["snapshotId"], "sessionDate": manifest["marketDataDate"],
              "files": inventory(root)}
    (root / INDEX).write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    return result


def verify_checkpoint(root: Path) -> dict:
    proof = json.loads((root / INDEX).read_text(encoding="utf-8"))
    if proof.get("schemaVersion") != SCHEMA or proof.get("files") != inventory(root):
        raise ValueError("checkpoint_integrity_failed")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for key, field in (("sourceCommit", "sourceCommit"), ("snapshotId", "snapshotId"), ("sessionDate", "marketDataDate")):
        if proof.get(key) != manifest.get(field):
            raise ValueError("checkpoint_identity_failed")
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["seal", "verify"])
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    proof = (seal if args.operation == "seal" else verify_checkpoint)(args.root.resolve())
    print(json.dumps({key: value for key, value in proof.items() if key != "files"}))


if __name__ == "__main__":
    main()
