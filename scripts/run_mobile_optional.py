"""Bound optional enrichment in disposable copies, retaining the frozen core."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

MODULES = {
    "etfs": ("enrich_mobile_data.py", ["data/market/market.duckdb", "data/etf_stages.json", "data/yield_curve.json", "reports/{run}/mobile_data_quality.json"]),
    "swing": ("enrich_mobile_swing.py", ["data/market/swing.duckdb", "reports/{run}/swing.json"]),
    "fundamentals": ("enrich_mobile_fundamentals.py", ["data/mobile-fundamentals.json", "data/mobile-fmp.json", "work/fundamentals-private.json"]),
    "ipo": ("enrich_mobile_fmp.py", ["data/mobile-fmp.json", "reports/{run}/fmp-status.json"]),
}


def bounded(command: list[str], cwd: Path, timeout: float) -> int:
    env = dict(os.environ, PYTHONPATH=str(cwd / "src"), STOCK_SCOUT_NO_NOTIFY="1")
    # The final release decryptor and deployment credentials do not belong in providers.
    for name in ("VERCEL_TOKEN", "VERCEL_AUTOMATION_BYPASS_SECRET", "FUNDAMENTALS_DATA_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
        env.pop(name, None)
    proc = subprocess.Popen(command, cwd=cwd, env=env, start_new_session=os.name != "nt")
    try:
        return proc.wait(timeout=max(1, timeout))
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
        proc.wait()
        return 124


def result_status(module: str, workspace: Path, run_id: str, session: str) -> dict:
    report = workspace / "reports" / run_id
    if module == "etfs":
        data = json.loads((report / "mobile_data_quality.json").read_text())
        source = data["sources"]["etfs"]
        if source.get("status") == "error":
            raise ValueError("optional_source_unavailable")
        if data.get("session_date") != session:
            raise ValueError("optional_session_mismatch")
        rows = json.loads((workspace / "data/etf_stages.json").read_text()).get("rows", [])
        fresh = sum(row.get("last_bar") == session and row.get("data_status") == "fresh" for row in rows)
        return {"status": "complete" if rows and fresh == len(rows) else "partial", "fresh": fresh, "total": len(rows)}
    if module == "swing":
        data = json.loads((report / "swing.json").read_text())
        if data.get("sessionDate") != session or data["coverage"]["status"] == "unavailable":
            raise ValueError("optional_source_unavailable")
        return {"status": data["coverage"]["status"], "fresh": data["coverage"]["fresh"], "total": data["coverage"]["requested"]}
    if module == "fundamentals":
        data = json.loads((workspace / "work/fundamentals-private.json").read_text())
        if data.get("sessionDate") != session:
            raise ValueError("optional_session_mismatch")
        counts = data["coverage"]
        return {"status": "complete" if counts["observed"] == counts["universe"] else "partial",
                "observed": counts["observed"], "total": counts["universe"], "stopReason": data.get("stopReason")}
    data = json.loads((report / "fmp-status.json").read_text())
    if data.get("sessionDate") != session:
        raise ValueError("optional_session_mismatch")
    return {"status": "complete" if data.get("status") == "complete" else "partial", "stopReason": data.get("status")}


def merge_outputs(module: str, workspace: Path, root: Path, run_id: str):
    # Only module-owned paths can flow back. Candidate JSON/CSV and ranking
    # metadata are never merged, even if a provider accidentally writes them.
    for pattern in MODULES[module][1]:
        relative = pattern.format(run=run_id)
        source, target = workspace / relative, root / relative
        if not source.is_file():
            continue
        if source.is_symlink():
            raise ValueError("optional_symlink")
        if source.suffix == ".json":
            json.loads(source.read_text(encoding="utf-8"))
        if source.suffix == ".duckdb":
            import duckdb
            with duckdb.connect(str(source)) as connection:
                connection.execute("CHECKPOINT")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".merge")
        shutil.copy2(source, temporary)
        temporary.replace(target)


def enrich(module: str, root: Path, run_id: str, session: str, budget=1260, runner=bounded) -> dict:
    started = time.monotonic()
    outcome = {"status": "failed", "attempts": 0}
    with tempfile.TemporaryDirectory(prefix=f"stockscout-{module}-") as temporary:
        workspace = Path(temporary)
        for name in ("src", "scripts", "config"):
            shutil.copytree(root / name, workspace / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for name in ("AGENTS.md", "pyproject.toml"):
            shutil.copy2(root / name, workspace / name)
        shutil.copytree(root / "reports" / run_id, workspace / "reports" / run_id)
        if module in ("etfs", "swing"):
            for name in ("market", "cache", "universe"):
                if (root / "data" / name).exists():
                    shutil.copytree(root / "data" / name, workspace / "data" / name)
        (workspace / "data").mkdir(exist_ok=True)
        allowed = {"mobile-fundamentals.json", "mobile-fmp.json", "etf_stages.json", "yield_curve.json", "group_history.parquet",
                   "sector_cache.parquet", "ipo_cache.parquet", "fundamentals_cache.parquet", "earnings_cache.parquet"}
        for file in (root / "data").glob("*"):
            if file.is_file() and file.name in allowed:
                shutil.copy2(file, workspace / "data" / file.name)
        (workspace / "work").mkdir(exist_ok=True)
        max_attempts = 1 if module == "fundamentals" else 2
        for attempt in range(1, max_attempts + 1):
            remaining = budget - (time.monotonic() - started)
            if remaining < 15:
                break
            soft_budget = max(1, int(min(1000, remaining - 10)))
            command = [sys.executable, "scripts/" + MODULES[module][0], "--session", session, "--report-dir", "reports/" + run_id]
            if module == "etfs":
                command += ["--config", "config/mobile-cloud.yaml", "--refresh-etfs", "--etf-time-budget", str(soft_budget)]
            elif module == "swing":
                command += ["--config", "config/mobile-cloud.yaml", "--refresh", "--time-budget", str(soft_budget)]
            elif module == "fundamentals":
                command += ["--limit", "600", "--time-budget", str(soft_budget), "--output", "work/fundamentals-private.json"]
            else:
                command += ["--config", "config/mobile-cloud.yaml", "--refresh", "--daily-calls", "100", "--private-export", "work/fmp-private.json"]
            outcome["attempts"] = attempt
            code = runner(command, workspace, min(remaining, soft_budget + 10))
            if code == 0:
                try:
                    state = result_status(module, workspace, run_id, session)
                    merge_outputs(module, workspace, root, run_id)
                    outcome.update(state)
                    break
                except (ValueError, KeyError, OSError):
                    outcome["errorCode"] = "invalid_optional_result"
            else:
                outcome["errorCode"] = "time_budget" if code == 124 else "provider_process_failed"
            if attempt < max_attempts:
                time.sleep(min(5, max(0, budget - (time.monotonic() - started))))
        if module in ("fundamentals", "ipo"):
            # Even a failed provider process may have consumed its daily quota.
            # Preserve its atomic ledger so the next module cannot spend it twice.
            ledger = workspace / "data/mobile-fmp.json"
            if ledger.exists():
                json.loads(ledger.read_text(encoding="utf-8"))
                shutil.copy2(ledger, root / "data/mobile-fmp.json")
        if module == "fundamentals" and outcome["status"] == "failed":
            fallback = [sys.executable, "scripts/enrich_mobile_fundamentals.py", "--session", session,
                        "--report-dir", "reports/" + run_id, "--no-refresh", "--output", "work/fundamentals-private.json"]
            if runner(fallback, workspace, 45) == 0:
                merge_outputs(module, workspace, root, run_id)
                outcome["cachedReferenceAvailable"] = True
    outcome.update(durationSeconds=round(time.monotonic() - started, 2), checkedAt=datetime.now(timezone.utc).isoformat())
    return outcome


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module", choices=MODULES, required=True)
    p.add_argument("--run", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--budget", type=int, default=1260)
    args = p.parse_args()
    root = Path.cwd().resolve()
    report = (root / "reports" / args.run).resolve()
    assert report.parent == root / "reports" and report.is_dir()
    status_path = report / "mobile_workflow_status.json"
    state = json.loads(status_path.read_text())
    assert state["sessionDate"] == args.session
    try:
        result = enrich(args.module, root, args.run, args.session, budget=args.budget)
    except Exception as error:
        result = {"status": "failed", "errorCode": type(error).__name__}
    state["modules"][args.module] = result
    state["updatedAt"] = datetime.now(timezone.utc).isoformat()
    status_path.write_text(json.dumps(state), encoding="utf-8")
    print(json.dumps({"module": args.module, **result}), flush=True)
    # Optional failure is visible metadata; the published core stays healthy.


if __name__ == "__main__":
    main()
