"""Test the exact production build, promote it, restore last healthy on failure."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from functools import partial
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from scripts.mobile_checkpoint import verify_checkpoint
from scripts.verify_mobile_publication import NoRedirect, fetch_json, fetch_page, verify
from scripts.verify_mobile_pwa import verify_pwa

PROJECT = "prj_1SX92cW0MMLKRL7uohwoRUEQNaIN"
TEAM = "team_JWLznbfg7CaiWzanxHONivzH"
PUBLIC = "https://stockscout-desktop-mobile-lab.vercel.app"


class Vercel:
    def __init__(self, token):
        token = token.strip()
        if not token:
            raise ValueError("VERCEL_TOKEN_missing")
        if len(token) > 4096 or any(ord(char) < 33 or ord(char) > 126 for char in token):
            raise ValueError("invalid_vercel_token")
        self.token = token

    def __call__(self, method, path, body=None, **query):
        url = "https://api.vercel.com" + path + "?" + urlencode({"teamId": TEAM, **query})
        request = Request(url, method=method, headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"},
                          data=json.dumps(body).encode() if body is not None else None)
        for attempt in range(3):
            try:
                with build_opener(NoRedirect).open(request, timeout=30) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                    if len(raw) > 8 * 1024 * 1024:
                        raise ValueError("vercel_response_too_large")
                    return json.loads(raw) if raw else {}
            except HTTPError as error:
                retryable = error.code == 429 or error.code >= 500
                if method not in ("GET", "PATCH") or not retryable or attempt == 2:
                    raise ValueError(f"vercel_api_http_{error.code}") from None
            except (URLError, TimeoutError):
                if method not in ("GET", "PATCH") or attempt == 2:
                    raise ValueError("vercel_api_transport_failed") from None
            time.sleep(2 ** attempt)


def guard_project(project):
    assert project.get("id") == PROJECT and project.get("accountId") == TEAM, "wrong_vercel_project"
    link = project.get("link", {})
    assert (link.get("org"), link.get("repo"), link.get("productionBranch")) == ("Garrincha077", "StockScout-Desktop-Lab", "mobile-live"), "wrong_production_branch"


def deployment_origin(deployment, commit):
    assert deployment.get("projectId") == PROJECT, "wrong_deployment_project"
    assert deployment.get("target") == "production", "production_build_required"
    assert deployment.get("meta", {}).get("githubCommitSha") == commit, "wrong_deployment_commit"
    origin = "https://" + str(deployment.get("url", ""))
    parsed = urlparse(origin)
    assert parsed.scheme == "https" and parsed.hostname and parsed.hostname.endswith(".vercel.app")
    assert not parsed.username and not parsed.password and not parsed.port and parsed.path == "" and not parsed.query and not parsed.fragment
    return origin


def await_verified(url, manifest, commit, headers=None, timeout=240, verifier=verify):
    deadline = time.monotonic() + timeout
    while True:
        try:
            result = verifier(url, manifest, commit, get=partial(fetch_json, headers=headers), page_get=partial(fetch_page, headers=headers))
            if verifier is verify:
                result["pwa"] = verify_pwa(url, headers=headers)
            return result
        except Exception:
            if time.monotonic() >= deadline:
                raise ValueError("exact_build_verification_failed") from None
            time.sleep(min(10, max(0, deadline - time.monotonic())))


def release(snapshot: Path, source_commit: str, status_path: Path, api=None, publish=None, check=await_verified):
    assert re.fullmatch(r"[0-9a-f]{40}", source_commit), "full_source_sha_required"
    verify_checkpoint(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text())
    api = api or Vercel(os.environ.get("VERCEL_TOKEN", ""))
    bypass = os.environ.get("VERCEL_AUTOMATION_BYPASS_SECRET", "")
    if not bypass:
        raise ValueError("VERCEL_AUTOMATION_BYPASS_SECRET_missing")
    project = api("GET", "/v9/projects/" + PROJECT)
    guard_project(project)
    old = fetch_json(PUBLIC + "/api/health")
    assert old.get("ok") is True and old.get("releaseEligible") is True, "last_public_release_unhealthy"
    assert old.get("sourceSession", "") <= manifest["marketDataDate"], "refusing_session_regression"
    previous_deployment = api("GET", "/v13/deployments/" + urlparse(PUBLIC).hostname)
    assert previous_deployment.get("projectId") == PROJECT, "wrong_previous_deployment_project"
    assert previous_deployment.get("meta", {}).get("githubCommitSha") == old.get("buildCommit"), "last_public_build_unverified"
    previous = previous_deployment["id"]
    # A failed staged build must never replace the healthy public deployment.
    api("PATCH", "/v9/projects/" + PROJECT, {"autoAssignCustomDomains": False})
    assert api("GET", "/v9/projects/" + PROJECT).get("autoAssignCustomDomains") is False
    if publish is None:
        subprocess.run(["bash", "scripts/publish_mobile_snapshot.sh", str(snapshot), source_commit, manifest["latestRun"]], check=True, timeout=300)
        commit = Path("work/mobile-publication-commit.txt").read_text().strip()
    else:
        commit = publish()
    deadline = time.monotonic() + 900
    while True:
        candidates = api("GET", "/v6/deployments", projectId=PROJECT, sha=commit, target="production", limit=5).get("deployments", [])
        deployment = next((row for row in candidates if row.get("meta", {}).get("githubCommitSha") == commit), None)
        if deployment and deployment.get("readyState", deployment.get("state")) in ("ERROR", "CANCELED", "BLOCKED"):
            raise ValueError("staged_production_build_failed")
        if deployment and deployment.get("readyState", deployment.get("state")) == "READY":
            deployment = api("GET", "/v13/deployments/" + deployment["uid"])
            origin = deployment_origin(deployment, commit)
            break
        if time.monotonic() >= deadline:
            raise ValueError("staged_production_build_timeout")
        time.sleep(15)
    check(origin, manifest, commit, headers={"x-vercel-protection-bypass": bypass})
    deployment_id = deployment["id"]
    state = {"status": "staged_verified", "buildCommit": commit, "snapshotId": manifest["snapshotId"],
             "session": manifest["marketDataDate"], "deploymentId": deployment_id, "previousDeploymentId": previous}
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(json.dumps(state))
    current = fetch_json(PUBLIC + "/api/health")
    assert all(current.get(key) == old.get(key) for key in ("buildCommit", "snapshotId", "sourceSession")), "public_release_changed_during_build"
    if deployment_id == previous:
        # Vercel rejects promoting/rolling back to the current deployment.
        # A replayed checkpoint still passes both origin and public checks.
        state.update(check(PUBLIC, manifest, commit), alreadyPublished=True)
        status_path.write_text(json.dumps(state))
        return state
    try:
        api("POST", f"/v10/projects/{PROJECT}/promote/{deployment_id}", {})
        api("PATCH", "/v9/projects/" + PROJECT, {"autoAssignCustomDomains": False})
        state.update(check(PUBLIC, manifest, commit), deploymentId=deployment_id, previousDeploymentId=previous)
    except Exception:
        try:
            observed = fetch_json(PUBLIC + "/api/health")
        except Exception:
            observed = {}
        if all(observed.get(key) == old.get(key) for key in ("buildCommit", "snapshotId", "sourceSession")):
            state.update(status="failed_public_preserved", reason="release_failed_before_public_change")
            status_path.write_text(json.dumps(state))
            raise ValueError("failed_public_preserved") from None
        try:
            api("POST", f"/v1/projects/{PROJECT}/rollback/{previous}", {})
            api("PATCH", "/v9/projects/" + PROJECT, {"autoAssignCustomDomains": False})
        except Exception:
            state.update(status="rollback_failed", reason="vercel_rollback_request_failed")
            status_path.write_text(json.dumps(state))
            raise ValueError("rollback_failed") from None
        restored = False
        for _ in range(12):
            health = fetch_json(PUBLIC + "/api/health")
            if all(health.get(key) == old.get(key) for key in ("buildCommit", "snapshotId", "sourceSession")):
                restored = True
                break
            time.sleep(5)
        state.update(status="rolled_back" if restored else "rollback_unverified")
        status_path.write_text(json.dumps(state))
        raise ValueError(state["status"]) from None
    status_path.write_text(json.dumps(state))
    return state


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--source-commit", required=True)
    p.add_argument("--status-file", type=Path, default=Path("work/mobile-publication-status.json"))
    args = p.parse_args()
    try:
        result = release(args.root.resolve(), args.source_commit, args.status_file)
    except Exception as error:
        reason = str(error) if isinstance(error, (ValueError, AssertionError)) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,95}", str(error)) else type(error).__name__
        result = {"status": "failed", "reason": reason}
        if not args.status_file.exists():
            args.status_file.parent.mkdir(parents=True, exist_ok=True)
            args.status_file.write_text(json.dumps(result))
        print(json.dumps(result), flush=True)
        raise SystemExit(1) from None
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
