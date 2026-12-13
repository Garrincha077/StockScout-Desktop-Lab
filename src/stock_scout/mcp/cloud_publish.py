from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stock_scout.mcp.data import StockScoutData, StockScoutDataError

SCHEMA_VERSION = "stockscout-full-scan-cloud-v2"
COMPATIBILITY_SCHEMA_VERSION = "stockscout-review-cloud-v1"
DEFAULT_DATA_BRANCH = "stockscout-scan-data"
DEFAULT_WORKTREE = ".stockscout-cloud-worktree"
TICKER_RE = re.compile(r"^[A-Z0-9._-]{1,20}$")
ACTIONABILITY_ORDER = {
    "actionable_now": 0,
    "near_actionable": 1,
    "forming": 2,
    "watch": 3,
    "extended_too_late": 4,
}
ACTIONABILITY_CAPS = {
    "actionable_now": 400,
    "near_actionable": 400,
    "forming": 180,
    "watch": 150,
    "extended_too_late": 50,
}
CANDIDATE_FIELDS = (
    "proposal_id",
    "ticker",
    "exchange",
    "name",
    "sector",
    "industry",
    "setup",
    "phase",
    "setup_triggered",
    "actionability",
    "actionability_reason",
    "source",
    "scan_price",
    "trigger",
    "invalidation",
    "distance_to_trigger_pct",
    "stop_distance_pct",
    "setup_score",
    "candidate_score",
    "focus_score",
    "review_rank",
    "rs_rating",
    "rs_score_3m",
    "rs_score_6m",
    "width_pct",
    "mas_crossed",
    "breakout_rvol",
    "close_location",
    "breakout_age_bars",
    "distance_from_structure_pct",
    "held_above_structure",
    "weekly_30w_slope_pct",
    "sma200_slope_pct",
    "next_earnings_date",
    "m_and_a_confidence",
    "data_status",
    "warnings",
    "failed_conditions",
)


class CloudPublishError(RuntimeError):
    """Raised when a cloud snapshot cannot be built or published."""


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _normalise(value: Any) -> Any:
    """Convert values to canonical JSON types shared by Python and JavaScript.

    Floating-point values are serialized as strings. This avoids Python/JS
    formatting drift when the GitHub workflow and Supabase Edge Function verify
    the same payload hash.
    """

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return format(value, ".15g") if math.isfinite(value) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _normalise(item) for key, item in value.items()}
    if isinstance(value, set):
        return [_normalise(item) for item in sorted(value, key=str)]
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    if hasattr(value, "item"):
        try:
            return _normalise(value.item())
        except Exception:
            pass
    return str(value)


def canonical_json(value: Any) -> str:
    return json.dumps(
        _normalise(value),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def payload_hash(payload_without_hash: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload_without_hash).encode("utf-8")).hexdigest()


def _sort_value(record: dict[str, Any], key: str) -> float:
    return _number(record.get(key)) or 0.0


def _candidate_sort_key(record: dict[str, Any]) -> tuple[Any, ...]:
    actionability = str(record.get("actionability") or "watch")
    return (
        ACTIONABILITY_ORDER.get(actionability, 9),
        -_sort_value(record, "review_rank"),
        -_sort_value(record, "setup_score"),
        -_sort_value(record, "rs_rating"),
        str(record.get("ticker") or ""),
        str(record.get("setup") or ""),
    )


def _compact_candidate(record: dict[str, Any]) -> dict[str, Any] | None:
    ticker = str(record.get("ticker") or "").upper().strip()
    actionability = str(record.get("actionability") or "").strip()
    if not TICKER_RE.fullmatch(ticker) or actionability not in ACTIONABILITY_ORDER:
        return None

    compact = {field: record.get(field) for field in CANDIDATE_FIELDS if field in record}
    compact["ticker"] = ticker
    compact["actionability"] = actionability
    compact["setup"] = str(record.get("setup") or record.get("primary_setup") or "").strip() or None
    compact["side"] = "short" if str(record.get("side") or "").lower() == "short" else "long"
    compact["price_type"] = "scan"
    relative_volume = _number(record.get("breakout_rvol"))
    compact["is_volume_event"] = relative_volume is not None and relative_volume >= 1.5
    return _normalise(compact)


def select_cloud_candidates(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        actionability = str(record.get("actionability") or "")
        if actionability in ACTIONABILITY_CAPS:
            buckets[actionability].append(record)

    selected: list[dict[str, Any]] = []
    for actionability in ACTIONABILITY_ORDER:
        rows = sorted(buckets.get(actionability, []), key=_candidate_sort_key)
        for row in rows[: ACTIONABILITY_CAPS[actionability]]:
            compact = _compact_candidate(row)
            if compact is not None:
                selected.append(compact)
    return selected[:1200]


def build_cloud_payload(data: StockScoutData, run_id: str = "latest") -> dict[str, Any]:
    context = data.load_run(run_id)
    status = data.get_scan_status(context.run_id)
    volume = data.list_volume_events(
        context.run_id,
        direction="both",
        min_rvol=1.5,
        limit=200,
    )
    metadata = context.metadata
    run = {
        "run_id": context.run_id,
        "scan_date": status.get("scan_date"),
        "market_data_date": status.get("market_data_date"),
        "market_regime": status.get("market_regime"),
        "completed_at": metadata.get("completed_at") or metadata.get("created_at"),
        "candidate_count": status.get("candidate_count"),
        "valid_count": status.get("valid_count"),
        "coverage_pct": status.get("coverage_pct"),
        "fresh_pct": status.get("fresh_pct"),
        "stale_count": status.get("stale_count"),
        "data_status": status.get("data_status"),
        "partial": bool(status.get("partial", False)),
        "partial_reason": status.get("partial_reason"),
        "release_eligible": bool(status.get("release_eligible", False)),
        "ai_ranking": status.get("ai_ranking"),
        "ai_skip_reason": status.get("ai_skip_reason"),
        "metadata": {
            "review_source": status.get("review_source"),
            "review_schema_version": status.get("review_schema_version"),
            "review_record_count": status.get("review_record_count"),
            "actionability_counts": status.get("actionability_counts"),
            "limitations": status.get("limitations"),
            "price_type": "scan",
        },
    }
    if hasattr(data, "_full_records"):
        full_records = data._full_records(context)
    else:
        full_records = [
            {**record, "_scan_source": "candidate", "_scan_order": index}
            for index, record in enumerate(context.records)
        ]
    records = []
    for record in full_records:
        normalised = _normalise(record)
        ticker = str(record.get("ticker") or "").upper()
        source = str(record.get("_scan_source") or "candidate")
        record_digest = hashlib.sha256(canonical_json(normalised).encode("utf-8")).hexdigest()
        records.append(
            {
                "id": StockScoutData._document_id(context.run_id, ticker),
                "ticker": ticker,
                "source": source,
                "scan_order": int(record.get("_scan_order") or 0),
                "record_hash": record_digest,
                "record": normalised,
            }
        )
    records.sort(key=lambda item: (item["source"], item["ticker"]))
    records_hash_input = "\n".join(
        f"{item['source']}:{item['ticker']}:{item['record_hash']}" for item in records
    )
    records_hash = hashlib.sha256(records_hash_input.encode("utf-8")).hexdigest()
    compatibility_without_hash = _normalise(
        {
            "schema_version": COMPATIBILITY_SCHEMA_VERSION,
            "run": run,
            "candidates": select_cloud_candidates(context.records),
            "events": volume.get("events", []),
        }
    )
    compatibility = {
        **compatibility_without_hash,
        "payload_hash": payload_hash(compatibility_without_hash),
    }
    catalog = (
        data._field_catalog(full_records)
        if hasattr(data, "_field_catalog")
        else StockScoutData._field_catalog(data, full_records)
    )
    field_catalog = [
        {
            "field": path,
            "types": sorted(item["types"]),
            "count": item["count"],
            "example": _normalise(item.get("example")),
        }
        for path, item in sorted(catalog.items())
    ]
    without_hash = _normalise(
        {
            "schema_version": SCHEMA_VERSION,
            "run": run,
            "record_count": len(records),
            "records_hash": records_hash,
            "records": records,
            "field_catalog": field_catalog,
            "compatibility": compatibility,
        }
    )
    return {**without_hash, "payload_hash": payload_hash(without_hash)}


def write_cloud_payload(payload: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (canonical_json(payload) + "\n").encode("utf-8")
    if path.suffix == ".gz":
        with path.open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0
        ) as stream:
            stream.write(content)
        return
    path.write_bytes(content)


def build_cloud_manifest(payload: dict[str, Any], snapshot_path: str = "cloud/latest.json.gz") -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": payload["run"]["run_id"],
        "record_count": payload["record_count"],
        "records_hash": payload["records_hash"],
        "payload_hash": payload["payload_hash"],
        "snapshot_path": snapshot_path,
    }


def _git(
    repo_root: Path,
    *args: str,
    check: bool = True,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "git command failed").strip()
        raise CloudPublishError(f"git {' '.join(args)} failed: {detail}")
    return result


def _ensure_git_identity(worktree: Path) -> None:
    if _git(worktree, "config", "user.name", check=False, capture=True).returncode != 0:
        _git(worktree, "config", "user.name", "StockScout Cloud Sync")
    if _git(worktree, "config", "user.email", check=False, capture=True).returncode != 0:
        _git(worktree, "config", "user.email", "stockscout-sync@users.noreply.github.com")


def _wait_for_publish_workflow(repo_root: Path, *, branch: str, commit_sha: str) -> dict[str, Any]:
    if shutil.which("gh") is None:
        raise CloudPublishError("gh CLI is required to confirm that the cloud snapshot was activated")
    run_id: str | None = None
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        result = subprocess.run(
            [
                "gh", "run", "list", "--workflow", "publish-stockscout-review.yml",
                "--branch", branch, "--commit", commit_sha, "--limit", "1",
                "--json", "databaseId,status,conclusion,url",
            ],
            cwd=repo_root,
            check=False,
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            raise CloudPublishError(f"Cannot inspect cloud publish workflow: {result.stderr.strip()}")
        rows = json.loads(result.stdout or "[]")
        if rows:
            run_id = str(rows[0]["databaseId"])
            break
        time.sleep(5)
    if run_id is None:
        raise CloudPublishError("Cloud publish workflow did not start within 45 seconds")
    try:
        watched = subprocess.run(
            ["gh", "run", "watch", run_id, "--exit-status", "--interval", "10"],
            cwd=repo_root,
            check=False,
            text=True,
            capture_output=True,
            timeout=600,
        )
    except subprocess.TimeoutExpired as exc:
        raise CloudPublishError("Cloud publish workflow did not finish within 10 minutes") from exc
    if watched.returncode != 0:
        detail = (watched.stderr or watched.stdout or "workflow failed").strip()
        raise CloudPublishError(f"Cloud publish workflow failed: {detail[-2000:]}")
    return {"run_id": run_id, "status": "completed", "conclusion": "success"}


def publish_to_data_branch(
    payload: dict[str, Any],
    *,
    repo_root: Path | None = None,
    branch: str = DEFAULT_DATA_BRANCH,
) -> dict[str, Any]:
    root = (repo_root or _project_root()).resolve()
    if not (root / ".git").exists():
        raise CloudPublishError(f"Not a Git repository: {root}")
    if shutil.which("git") is None:
        raise CloudPublishError("git executable is not available")

    worktree = root / DEFAULT_WORKTREE
    _git(root, "worktree", "remove", "--force", str(worktree), check=False, capture=True)
    if worktree.exists():
        shutil.rmtree(worktree, ignore_errors=True)
    _git(root, "worktree", "prune", check=False)
    _git(root, "fetch", "origin", check=False)

    remote = _git(
        root,
        "ls-remote",
        "--exit-code",
        "--heads",
        "origin",
        f"refs/heads/{branch}",
        check=False,
        capture=True,
    )
    base_ref = f"origin/{branch}" if remote.returncode == 0 else "HEAD"
    _git(root, "worktree", "add", "--force", "-B", branch, str(worktree), base_ref)

    try:
        write_cloud_payload(payload, worktree / "cloud" / "latest.json.gz")
        write_cloud_payload(build_cloud_manifest(payload), worktree / "cloud" / "manifest.json")
        legacy = worktree / "cloud" / "latest.json"
        if legacy.exists():
            legacy.unlink()
        (worktree / "cloud" / "README.md").write_text(
            "# StockScout cloud snapshot\n\n"
            "`latest.json.gz` and `manifest.json` contain the latest complete private scan. "
            "Prices are scan prices, never live prices. The branch is transport, not history.\n",
            encoding="utf-8",
        )

        workflow_source = root / ".github" / "workflows" / "publish-stockscout-review.yml"
        if not workflow_source.exists():
            raise CloudPublishError(f"Cloud publish workflow is missing: {workflow_source}")
        workflow_target = worktree / ".github" / "workflows" / workflow_source.name
        workflow_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(workflow_source, workflow_target)

        _git(
            worktree,
            "add",
            "cloud/latest.json.gz",
            "cloud/manifest.json",
            "cloud/README.md",
            ".github/workflows/publish-stockscout-review.yml",
        )
        legacy_tracked = _git(
            worktree, "ls-files", "--error-unmatch", "cloud/latest.json",
            check=False, capture=True,
        ).returncode == 0
        if legacy_tracked:
            _git(worktree, "add", "-u", "cloud/latest.json")
        unchanged = _git(worktree, "diff", "--cached", "--quiet", check=False).returncode == 0
        if unchanged:
            commit_sha = _git(worktree, "rev-parse", "HEAD", capture=True).stdout.strip()
            workflow = _wait_for_publish_workflow(root, branch=branch, commit_sha=commit_sha)
            return {
                "published": False,
                "reason": "snapshot_unchanged",
                "branch": branch,
                "run_id": payload["run"]["run_id"],
                "payload_hash": payload["payload_hash"],
                "workflow": workflow,
            }

        _ensure_git_identity(worktree)
        _git(worktree, "commit", "-m", f"Publish StockScout scan {payload['run']['run_id']}")
        commit_sha = _git(worktree, "rev-parse", "HEAD", capture=True).stdout.strip()
        _git(worktree, "push", "origin", f"HEAD:{branch}")
        workflow = _wait_for_publish_workflow(root, branch=branch, commit_sha=commit_sha)
        return {
            "published": True,
            "branch": branch,
            "run_id": payload["run"]["run_id"],
            "payload_hash": payload["payload_hash"],
            "record_count": payload.get("record_count", 0),
            "candidate_count": len(payload.get("compatibility", {}).get("candidates", [])),
            "event_count": len(payload.get("compatibility", {}).get("events", [])),
            "workflow": workflow,
        }
    finally:
        _git(root, "worktree", "remove", "--force", str(worktree), check=False, capture=True)
        if worktree.exists():
            shutil.rmtree(worktree, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish the complete latest StockScout scan")
    parser.add_argument("--run-id", default="latest")
    parser.add_argument("--branch", default=DEFAULT_DATA_BRANCH)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-push", action="store_true")
    args = parser.parse_args()

    try:
        payload = build_cloud_payload(StockScoutData.from_environment(), args.run_id)
        output = args.output
        if output is not None:
            write_cloud_payload(payload, output)
        result = (
            {
                "published": False,
                "reason": "no_push",
                "run_id": payload["run"]["run_id"],
                "payload_hash": payload["payload_hash"],
                "output": str(output) if output else None,
            }
            if args.no_push
            else publish_to_data_branch(payload, branch=args.branch)
        )
    except (CloudPublishError, StockScoutDataError, OSError) as exc:
        raise SystemExit(f"StockScout cloud publish failed: {exc}") from exc

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
