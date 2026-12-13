"""Release failures must preserve the current app and the finished ranking."""
import json
import os
import sys
from pathlib import Path

import pytest

from scripts.mobile_checkpoint import seal, verify_checkpoint
from scripts import publish_mobile_release as pub
from scripts import run_mobile_optional as optional
from scripts.validate_mobile_snapshot import validate_snapshot
from scripts import recover_mobile_checkpoint as recovery

SOURCE = "a" * 40
BUILD = "b" * 40


@pytest.fixture
def snapshot(tmp_path):
    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "manifest.json").write_text(json.dumps({"sourceCommit": SOURCE, "snapshotId": "new", "latestRun": "2026-10-14 (1)", "marketDataDate": "2026-10-14"}))
    (root / "data/runs/2026-10-14 (1)").mkdir(parents=True)
    (root / "data/runs/2026-10-14 (1)/candidates.json").write_text('[{"ticker":"A"}]')
    seal(root)
    return root


@pytest.mark.parametrize("mutation", ["edit", "extra_db", "plaintext", "deleted"])
def test_checkpoint_rejects_changes_and_forbidden_payloads(snapshot, mutation):
    assert verify_checkpoint(snapshot)["snapshotId"] == "new"
    file = snapshot / "data/runs/2026-10-14 (1)/candidates.json"
    if mutation == "edit":
        file.write_text('[{"ticker":"B"}]')
    elif mutation == "deleted":
        file.unlink()
    elif mutation == "extra_db":
        (snapshot / "market.duckdb").touch()
    else:
        (snapshot / "private").mkdir()
        (snapshot / "private/fundamentals-private.json").write_text("{}")
    with pytest.raises(ValueError):
        verify_checkpoint(snapshot)


def test_encrypted_financial_checkpoint_is_supported(snapshot):
    (snapshot / "private").mkdir()
    (snapshot / "private/fundamentals.enc.json").write_text('{"ciphertext":"opaque"}')
    seal(snapshot)
    assert "private/fundamentals.enc.json" in verify_checkpoint(snapshot)["files"]


@pytest.mark.parametrize("missing,stale,coverage,passes", [(5, 0, 95, True), (6, 0, 100, False), (0, 5, 100, True), (0, 6, 100, False), (0, 0, 94.999, False)])
def test_export_validation_enforces_the_same_inclusive_95_percent_policy(snapshot, missing, stale, coverage, passes):
    manifest = json.loads((snapshot / "manifest.json").read_text())
    manifest.update(schemaVersion="stockscout-desktop-mobile/v1", readOnly=True, liveProviderCalls=False,
                    personalStateIncluded=False, sourceReleaseEligible=True, sourcePartial=False)
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    run = snapshot / "data/runs/2026-10-14 (1)"
    names = [f"T{i}" for i in range(100)]
    (run / "candidates.json").write_text(json.dumps([{"ticker": name} for name in names]))
    (run / "stats.json").write_text(json.dumps({"release_eligible": True, "partial": False, "coverage_pct": coverage}))
    (run / "chart-coverage.json").write_text(json.dumps({"availableCharts": 100 - missing, "chartAsOf": "2026-10-14", "missingCharts": names[:missing], "staleCharts": names[-stale:] if stale else []}))
    if passes:
        result = validate_snapshot(snapshot)
        assert result["candidateMissingCharts"] == missing and result["candidateStaleCharts"] == stale
    else:
        with pytest.raises(AssertionError, match="below 95%"):
            validate_snapshot(snapshot)


class FakeVercel:
    def __init__(self, stage_state="READY", wrong_commit=False):
        self.calls = []
        self.auto = True
        self.stage_state = stage_state
        self.wrong_commit = wrong_commit

    def __call__(self, method, path, body=None, **query):
        self.calls.append((method, path, body))
        if path == "/v9/projects/" + pub.PROJECT:
            if method == "PATCH":
                self.auto = body["autoAssignCustomDomains"]
            return {"id": pub.PROJECT, "accountId": pub.TEAM, "autoAssignCustomDomains": self.auto,
                    "link": {"org": "Garrincha077", "repo": "StockScout-Desktop-Lab", "productionBranch": "mobile-live"},
                    "targets": {"production": {"id": "dpl_old"}}}
        if path == "/v6/deployments":
            assert query["sha"] == BUILD and query["projectId"] == pub.PROJECT
            return {"deployments": [{"uid": "dpl_new", "state": self.stage_state, "meta": {"githubCommitSha": BUILD}}]}
        if path == "/v13/deployments/stockscout-desktop-mobile-lab.vercel.app":
            return {"id": "dpl_old", "projectId": pub.PROJECT, "meta": {"githubCommitSha": "old"}}
        if path == "/v13/deployments/dpl_new":
            return {"id": "dpl_new", "projectId": pub.PROJECT, "target": "production", "url": "stockscout-tested.vercel.app",
                    "meta": {"githubCommitSha": SOURCE if self.wrong_commit else BUILD}}
        return {}


OLD = {"ok": True, "releaseEligible": True, "sourceSession": "2026-10-14", "buildCommit": "old", "snapshotId": "old"}


def setup_release(monkeypatch):
    monkeypatch.setenv("VERCEL_AUTOMATION_BYPASS_SECRET", "test-only-bypass")
    monkeypatch.setattr(pub, "fetch_json", lambda *_: OLD)


def test_staged_verification_precedes_promotion_and_public_check(snapshot, tmp_path, monkeypatch):
    setup_release(monkeypatch)
    api = FakeVercel()
    checks = []

    def check(url, *args, **kwargs):
        if not checks:
            assert not any("/promote/" in call[1] for call in api.calls)
            assert kwargs["headers"]["x-vercel-protection-bypass"] == "test-only-bypass"
        else:
            assert "headers" not in kwargs and url == pub.PUBLIC
            assert any("/promote/dpl_new" in call[1] for call in api.calls)
        checks.append(url)
        return {"status": "verified"}

    def publish():
        assert api.auto is False
        return BUILD

    result = pub.release(snapshot, SOURCE, tmp_path / "status.json", api=api, publish=publish, check=check)
    assert result["status"] == "verified" and len(checks) == 2 and api.auto is False


@pytest.mark.parametrize("problem", ["build", "staged_test", "wrong_commit"])
def test_unhealthy_staged_release_never_moves_public_domain(snapshot, tmp_path, monkeypatch, problem):
    setup_release(monkeypatch)
    api = FakeVercel(stage_state="ERROR" if problem == "build" else "READY", wrong_commit=problem == "wrong_commit")

    def check(*args, **kwargs):
        raise ValueError("broken API")

    with pytest.raises((ValueError, AssertionError)):
        pub.release(snapshot, SOURCE, tmp_path / "status.json", api=api, publish=lambda: BUILD, check=check)
    assert not any("/promote/" in call[1] or "/rollback/" in call[1] for call in api.calls)


def test_bad_public_release_restores_original_identity(snapshot, tmp_path, monkeypatch):
    setup_release(monkeypatch)
    api = FakeVercel()
    def observed(_):
        if any("/promote/" in call[1] for call in api.calls) and not any("/rollback/" in call[1] for call in api.calls):
            return {**OLD, "buildCommit": BUILD, "snapshotId": "new"}
        return OLD
    monkeypatch.setattr(pub, "fetch_json", observed)

    def check(url, *args, **kwargs):
        if url == pub.PUBLIC:
            raise ValueError("public API failed")
        return {"status": "verified"}

    status = tmp_path / "status.json"
    with pytest.raises(ValueError, match="rolled_back"):
        pub.release(snapshot, SOURCE, status, api=api, publish=lambda: BUILD, check=check)
    assert any("/rollback/dpl_old" in call[1] for call in api.calls)
    assert json.loads(status.read_text())["status"] == "rolled_back"


def test_missing_deployment_token_does_not_mutate_or_publish(snapshot, tmp_path, monkeypatch):
    monkeypatch.delenv("VERCEL_TOKEN", raising=False)
    with pytest.raises(ValueError, match="VERCEL_TOKEN_missing"):
        pub.release(snapshot, SOURCE, tmp_path / "status.json", publish=lambda: pytest.fail("must not push"))


def test_rollback_api_failure_is_reported_without_claiming_restoration(snapshot, tmp_path, monkeypatch):
    setup_release(monkeypatch)
    fake = FakeVercel()
    monkeypatch.setattr(pub, "fetch_json", lambda _: {**OLD, "buildCommit": BUILD, "snapshotId": "new"}
                        if any("/promote/" in call[1] for call in fake.calls) else OLD)

    def api(method, path, body=None, **query):
        if "/rollback/" in path:
            raise ValueError("vercel_unavailable")
        return fake(method, path, body, **query)

    def check(url, *args, **kwargs):
        if url == pub.PUBLIC:
            raise ValueError("public_failed")
        return {"status": "verified"}

    status = tmp_path / "status.json"
    with pytest.raises(ValueError, match="rollback_failed"):
        pub.release(snapshot, SOURCE, status, api=api, publish=lambda: BUILD, check=check)
    assert json.loads(status.read_text())["status"] == "rollback_failed"


def test_replaying_current_checkpoint_verifies_without_promoting_or_rolling_back(snapshot, tmp_path, monkeypatch):
    setup_release(monkeypatch)
    fake = FakeVercel()
    monkeypatch.setattr(pub, "fetch_json", lambda _: {**OLD, "buildCommit": BUILD, "snapshotId": "new"})

    def api(method, path, body=None, **query):
        if path == "/v13/deployments/stockscout-desktop-mobile-lab.vercel.app":
            return {"id": "dpl_new", "projectId": pub.PROJECT, "meta": {"githubCommitSha": BUILD}}
        return fake(method, path, body, **query)

    checks = []
    def check(url, *args, **kwargs):
        checks.append(url)
        return {"status": "verified"}

    result = pub.release(snapshot, SOURCE, tmp_path / "status.json", api=api, publish=lambda: BUILD, check=check)
    assert result["alreadyPublished"] is True and result["status"] == "verified"
    assert checks == ["https://stockscout-tested.vercel.app", pub.PUBLIC]
    assert not any(method == "POST" for method, *_ in fake.calls)


def test_promotion_denied_with_old_public_healthy_does_not_request_redundant_rollback(snapshot, tmp_path, monkeypatch):
    setup_release(monkeypatch)
    fake = FakeVercel()
    def api(method, path, body=None, **query):
        if "/promote/" in path:
            raise ValueError("vercel_api_http_403")
        return fake(method, path, body, **query)

    status = tmp_path / "status.json"
    with pytest.raises(ValueError, match="failed_public_preserved"):
        pub.release(snapshot, SOURCE, status, api=api, publish=lambda: BUILD, check=lambda *args, **kwargs: {"status": "verified"})
    assert json.loads(status.read_text())["status"] == "failed_public_preserved"
    assert not any("/rollback/" in call[1] for call in fake.calls)


@pytest.mark.parametrize("url", ["evil.test", "user:pass@safe.vercel.app", "safe.vercel.app/path", "safe.vercel.app?token=x"])
def test_bypass_destination_is_strictly_validated(url):
    with pytest.raises(AssertionError):
        pub.deployment_origin({"projectId": pub.PROJECT, "target": "production", "url": url, "meta": {"githubCommitSha": BUILD}}, BUILD)


def test_invalid_credential_header_is_rejected_without_echoing_its_value():
    with pytest.raises(ValueError, match="^invalid_vercel_token$"):
        pub.Vercel("private-example\nheader-injection")


def optional_root(tmp_path):
    for name in ("src", "scripts", "config", "data", "reports/2026-10-14"):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    for name in ("AGENTS.md", "pyproject.toml"):
        (tmp_path / name).write_text("Lab")
    (tmp_path / "reports/2026-10-14/candidates.json").write_text("ranking")
    return tmp_path


def test_optional_retry_retains_progress_and_cannot_replace_rankings(tmp_path, monkeypatch):
    root = optional_root(tmp_path)
    attempts = []
    monkeypatch.setattr(optional.time, "sleep", lambda _: None)
    monkeypatch.setattr(optional, "result_status", lambda *args: {"status": "partial", "fresh": 95, "total": 100})

    def runner(command, cwd, timeout):
        attempts.append(cwd)
        marker = cwd / "work/progress.json"
        if len(attempts) == 1:
            marker.write_text("progress")
            return 1
        assert marker.read_text() == "progress"
        (cwd / "reports/2026-10-14/candidates.json").write_text("changed ranking")
        (cwd / "data/yield_curve.json").write_text('{"updated":true}')
        return 0

    result = optional.enrich("etfs", root, "2026-10-14", "2026-10-14", runner=runner)
    assert result["status"] == "partial" and result["attempts"] == 2 and attempts[0] == attempts[1]
    assert (root / "reports/2026-10-14/candidates.json").read_text() == "ranking"
    assert json.loads((root / "data/yield_curve.json").read_text())["updated"]


def test_failed_fundamentals_preserves_consumed_daily_budget_and_uses_only_cached_fallback(tmp_path):
    root = optional_root(tmp_path)
    calls = []

    def runner(command, cwd, timeout):
        calls.append(command)
        (cwd / "data/mobile-fmp.json").write_text('{"calls":100}')
        return 1

    result = optional.enrich("fundamentals", root, "2026-10-14", "2026-10-14", runner=runner)
    assert result["status"] == "failed" and result["attempts"] == 1
    assert len(calls) == 2 and "--no-refresh" in calls[-1]
    assert json.loads((root / "data/mobile-fmp.json").read_text())["calls"] == 100


def test_optional_process_is_actually_terminated_at_deadline(tmp_path):
    assert optional.bounded([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, .1) == 124


def test_scheduled_recovery_prefers_finished_enriched_package(snapshot, monkeypatch):
    import shutil
    monkeypatch.setattr(recovery, "validate_snapshot", lambda root: {"valid": True})
    events = []

    def get(path):
        if "workflows/" in path:
            return {"workflow_runs": [{"id": 123}]}
        return {"artifacts": [{"name": f"mobile-checkpoint-{stage}-123", "expired": False, "size_in_bytes": 1} for stage in ("core", "enriched")]}

    def download(run, name, root):
        events.append(name)
        shutil.copytree(snapshot, root, dirs_exist_ok=True)

    def publish(root, source, status):
        assert verify_checkpoint(root)["snapshotId"] == "new" and source == SOURCE
        events.append("publish")

    result = recovery.recover("2026-10-14", SOURCE, get=get, downloader=download, publisher=publish,
                              public_get=lambda _: {**OLD, "sourceSession": "2026-10-13"})
    assert result["recovered"] and result["stage"] == "enriched"
    assert events == ["mobile-checkpoint-enriched-123", "publish"]


def test_failed_checkpoint_publication_does_not_fall_through_to_a_new_scan(snapshot, monkeypatch):
    import shutil
    monkeypatch.setattr(recovery, "validate_snapshot", lambda root: {})

    def get(path):
        return {"workflow_runs": [{"id": 123}]} if "workflows/" in path else {"artifacts": [{"name": "mobile-checkpoint-core-123"}]}

    def publish(*args):
        raise ValueError("publication_failed")

    with pytest.raises(ValueError, match="publication_failed"):
        recovery.recover("2026-10-14", SOURCE, get=get,
                         downloader=lambda run, name, root: shutil.copytree(snapshot, root, dirs_exist_ok=True),
                         publisher=publish, public_get=lambda _: {**OLD, "sourceSession": "2026-10-13"})


def test_healthy_public_core_satisfies_evening_retry_despite_a_newer_unpromoted_branch():
    # No branch snapshot UUID is required here: a failed enriched deployment
    # must not cause a duplicate core scan after today's core already passed.
    result = recovery.recover("2026-10-14", SOURCE, public_get=lambda _: {**OLD, "readOnly": True, "sourcePartial": False},
                              get=lambda _: pytest.fail("no checkpoint download or scan is needed"))
    assert result["satisfied"] is True and result["recovered"] is False
