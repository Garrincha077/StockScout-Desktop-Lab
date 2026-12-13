"""Run the isolated, keyless scanner for one completed NYSE session."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas_market_calendars as mcal


def completed_session(now: datetime, grace_minutes: int = 45):
    now = now.astimezone(timezone.utc)
    schedule = mcal.get_calendar("NYSE").schedule(
        start_date=now.date() - timedelta(days=14), end_date=now.date()
    )
    ready = schedule[schedule["market_close"] <= now - timedelta(minutes=grace_minutes)]
    if ready.empty:
        raise RuntimeError("no_completed_session")
    return ready.index[-1].date()


def release_gate(metadata: dict, session: str, limit: int) -> bool:
    return bool(
        not limit and metadata.get("as_of_date") == session
        and metadata.get("data_status") == "OK"
        and metadata.get("partial") is False
        and metadata.get("release_eligible") is True
        and float(metadata.get("coverage_pct") or 0) >= 99
        and int(metadata.get("candidate_count") or 0) > 0
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    parser.add_argument("--manifest", type=Path, default=Path("web/snapshot-data/manifest.json"))
    parser.add_argument("--status-file", type=Path, default=Path("work/mobile-scan-status.json"))
    parser.add_argument("--grace-minutes", type=int, default=45)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    state = {"status": "failed", "sessionDate": None, "runId": None,
             "releaseEligible": False, "limit": args.limit, "coverage": None, "reason": "scan_failed"}

    def save() -> None:
        args.status_file.parent.mkdir(parents=True, exist_ok=True)
        args.status_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
        print(json.dumps(state), flush=True)

    try:
        if args.limit < 0 or args.grace_minutes < 0:
            raise ValueError("invalid_scan_options")
        session = completed_session(datetime.now(timezone.utc), args.grace_minutes)
        state["sessionDate"] = session.isoformat()
        if args.manifest.exists() and not args.force:
            published = json.loads(args.manifest.read_text(encoding="utf-8"))
            if (published.get("marketDataDate") == session.isoformat()
                    and published.get("sourceReleaseEligible") is True):
                state.update(status="skipped", reason="already_published")
                save()
                return 0
        from stock_scout.notifications.telegram import suppress_sends
        suppress_sends(True)
        from stock_scout.cli import _bootstrap, _persist_and_rank
        from stock_scout.data.universe import build_universe
        from stock_scout.pipeline.orchestrator import PipelineRunner
        settings = _bootstrap(args.config)
        if (settings.ai_ranker.enabled or settings.alerts.enabled
                or settings.reports.send_telegram or settings.reports.send_email
                or settings.providers.broker_provider is not None):
            raise ValueError("cloud_runtime_must_be_keyless_and_no_notify")
        tickers, _ = build_universe(settings.universe, settings.project_root)
        if args.limit:
            tickers = tickers[:args.limit]
        runner = PipelineRunner(settings)
        try:
            result = runner.run(tickers, as_of=session)
        finally:
            if runner.market_store is not None:
                runner.market_store.close()
                runner.market_store = None
        _persist_and_rank(settings, result, ai_enabled=False)
        from stock_scout.reporting.runs import list_report_runs
        report_root = settings.project_root / settings.reports.output_dir
        matching = [r for r in list_report_runs(report_root) if r.get("base_date") == session.isoformat()]
        if not matching:
            raise RuntimeError("finished_report_not_found")
        report = max(matching, key=lambda r: (r.get("version", 0), str(r.get("created_at", ""))))
        run_id = str(report["run_id"])
        metadata_path = report_root / run_id / "run_metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if args.limit:
            metadata.update(partial=True, partial_reason="limited_verification_run", release_eligible=False)
            metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        eligible = release_gate(metadata, session.isoformat(), args.limit)
        state.update(runId=run_id, releaseEligible=eligible, coverage=metadata.get("coverage_pct"),
                     status="verification" if args.limit else "healthy" if eligible else "failed",
                     reason="limited_verification" if args.limit else "verified" if eligible else "release_gate_failed")
        save()
        return 0 if args.limit or eligible else 1
    except Exception as error:
        # Log the exception type only: provider exceptions can contain paths or
        # credentials. The scan's own keyless diagnostics remain in logs/.
        state.update(status="failed", reason=type(error).__name__)
        save()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
