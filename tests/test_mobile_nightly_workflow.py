"""Check the publication and private-cache contract of the actual Actions YAML."""
from pathlib import Path

import yaml


def workflow():
    path = Path(__file__).resolve().parents[1] / ".github/workflows/mobile-nightly.yml"
    # BaseLoader preserves GitHub's `on` key instead of interpreting YAML 1.1 booleans.
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_one_new_york_schedule_retains_serial_publication():
    data = workflow()
    assert data["on"]["schedule"] == [
        {"cron": "15 20 * * *", "timezone": "America/New_York"},
    ]
    assert data["concurrency"]["cancel-in-progress"] == "false"
    steps = data["jobs"]["scan"]["steps"]
    prepare = next(s for s in steps if s.get("id") == "scanner")
    assert "--recover-if-available" in prepare["run"]
    assert '"$NIGHTLY_EVENT" = "schedule"' in prepare["run"] and "--scheduled" in prepare["run"]
    assert "'15 7 * * 1-5'" in prepare["run"] and "--recovery-only" in prepare["run"]
    assert '--schedule-cron "$SCHEDULE_CRON"' in prepare["run"]
    assert "push" not in data["on"]
    assert prepare["env"]["SCHEDULE_CRON"] == "${{ github.event.schedule || '' }}"
    assert data["permissions"]["issues"] == "write"
    alert = next(step for step in steps if step.get("name") == "Alert on blocked mobile publication")
    assert alert["if"] == "${{ failure() }}"
    assert alert["env"]["TELEGRAM_BOT_TOKEN"] == "${{ secrets.TELEGRAM_BOT_TOKEN }}"
    assert "gh issue create" in alert["run"]
    assert "--public-url https://stockscout-desktop-mobile-lab.vercel.app" in prepare["run"]
    audit = next(s for s in steps if s.get("name") == "Verify candidate session-bar freshness before expensive enrichments")
    assert "--status-file work/mobile-scan-status.json" in audit["run"]


def test_new_private_cache_does_not_invalidate_old_market_state_or_ledger():
    steps = workflow()["jobs"]["scan"]["steps"]
    paths = [s["with"]["path"] for s in steps if "actions/cache/" in s.get("uses", "")]
    assert paths.count("data/mobile-fundamentals.json") == 2
    assert paths.count("data/mobile-fmp.json") == 2
    market = "data/cache\ndata/market\ndata/universe\n"
    state = "reports\ndata/group_history.parquet\ndata/sector_cache.parquet\ndata/ipo_cache.parquet\ndata/fundamentals_cache.parquet\ndata/earnings_cache.parquet\ndata/etf_stages.json\ndata/yield_curve.json\n"
    assert paths.count(market) == paths.count(state) == 2


def test_core_checkpoint_and_verified_publication_precede_bounded_optional_sources():
    data = workflow()
    steps = data["jobs"]["scan"]["steps"]
    names = [s.get("name", "") for s in steps]
    checkpoint = names.index("Preserve validated core publication checkpoint")
    core_publication = names.index("Test staged core build and promote exact deployment")
    first_optional = names.index("Refresh ETF and Treasury sources in isolated workspace")
    assert checkpoint < core_publication < first_optional
    assert steps[checkpoint]["continue-on-error"] == "${{ !inputs.prepare_only }}"
    assert steps[core_publication]["if"] == "steps.scanner.outputs.publish == 'true' && !inputs.prepare_only"
    refresh = next(s for s in steps if s.get("id") == "fundamentals")
    assert refresh["continue-on-error"] == "true" and refresh["timeout-minutes"] == "22"
    assert "--module fundamentals" in refresh["run"]
    for step in steps:
        if "--module " in step.get("run", ""):
            assert step["continue-on-error"] == "true" and int(step["timeout-minutes"]) <= 22
        if "actions/upload-artifact@" in step.get("uses", ""):
            assert "fundamentals-private.json" not in step["with"]["path"]
        if "VERCEL_TOKEN" in step.get("env", {}):
            assert "scripts.publish_mobile_release" in step["run"] or "scripts.recover_mobile_checkpoint" in step["run"]
    for job in data["jobs"].values():
        checkout = next(s for s in job["steps"] if "actions/checkout@" in s.get("uses", ""))
        assert checkout["with"]["ref"] == "${{ github.sha }}"
    assert "checkpoint_run_id" in data["on"]["workflow_dispatch"]["inputs"]
