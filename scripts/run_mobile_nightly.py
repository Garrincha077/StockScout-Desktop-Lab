"""Run the isolated, keyless scanner for one completed NYSE session."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

from stock_scout.mobile_policy import MIN_COVERAGE_PCT, MIN_CANDIDATE_FRESH_RATIO


def completed_session(now: datetime, grace_minutes: int = 45):
    now = now.astimezone(timezone.utc)
    schedule = mcal.get_calendar("NYSE").schedule(
        start_date=now.date() - timedelta(days=14), end_date=now.date()
    )
    ready = schedule[schedule["market_close"] <= now - timedelta(minutes=grace_minutes)]
    if ready.empty:
        raise RuntimeError("no_completed_session")
    return ready.index[-1].date()


def scheduled_session_ready(now: datetime, session) -> bool:
    """Evening schedules scan only sessions completed on their New York date."""
    return now.astimezone(ZoneInfo("America/New_York")).date() == session


def morning_recovery_ready(now: datetime, session) -> bool:
    """Weekday mornings may recover the last completed session, never rerank it."""
    local = now.astimezone(ZoneInfo("America/New_York"))
    return local.weekday() < 5 and session < local.date()


def delayed_evening_ready(now: datetime, session, cron: str) -> bool:
    """An evening retry delayed past NY midnight still owes the prior EOD."""
    local = now.astimezone(ZoneInfo("America/New_York"))
    return (cron in {"15 17 * * *", "15 20 * * *"}
            and local.hour < 11 and session < local.date())


def audit_candidates(report: Path, market: Path, session: str) -> dict:
    try:
        from audit_mobile_candidate_freshness import candidate_freshness
    except ModuleNotFoundError:
        from scripts.audit_mobile_candidate_freshness import candidate_freshness
    return candidate_freshness(report, market, session)


def release_failures(metadata: dict, session: str, limit: int) -> list[str]:
    # _persist_and_rank writes these report fields, rather than the internal
    # RunStats.as_of_date attribute. Require scan AND data dates to be current.
    checks = {
        "limited_verification": not limit,
        "wrong_scan_date": metadata.get("scan_date") == session,
        "wrong_market_data_date": metadata.get("market_data_date") == session,
        "wrong_report_date": metadata.get("base_date") == session,
        "data_status_not_ok": metadata.get("data_status") == "OK",
        "partial_report": metadata.get("partial") is False,
        "source_not_release_eligible": metadata.get("release_eligible") is True,
        "coverage_below_95": float(metadata.get("coverage_pct") or 0) >= MIN_COVERAGE_PCT,
        "no_candidates": int(metadata.get("candidate_count") or 0) > 0,
    }
    return [reason for reason, passed in checks.items() if not passed]


def release_gate(metadata: dict, session: str, limit: int) -> bool:
    return not release_failures(metadata, session, limit)


def public_snapshot_matches(published: dict, health: dict) -> bool:
    """A deployment-branch commit is published only after the public URL switches."""
    snapshot = published.get("snapshotId")
    return bool(snapshot and health.get("snapshotId") == snapshot
                and health.get("sourceSession") == published.get("marketDataDate")
                and health.get("ok") is True and health.get("readOnly") is True
                and health.get("releaseEligible") is True and health.get("sourcePartial") is False)


def completed_report(run_id: str, report_root: Path, session: str, limit: int = 0,
                     *, require_freshness_proof: bool = False) -> tuple[str, dict]:
    """Validate an explicitly selected finished report without touching ranking."""
    if limit:
        raise ValueError("completed_report_cannot_be_limited")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\))?", run_id):
        raise ValueError("invalid_completed_run")
    if run_id[:10] != session:
        raise ValueError("completed_run_wrong_session")
    root = report_root.resolve()
    report = root / run_id
    if report.is_symlink() or report.resolve().parent != root:
        raise ValueError("invalid_cached_report_path")
    metadata_path = report / "run_metadata.json"
    candidates_path = report / "candidates.csv"
    if (metadata_path.is_symlink() or metadata_path.resolve().parent != report.resolve()
            or not metadata_path.is_file()):
        raise ValueError("cached_metadata_missing")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not release_gate(metadata, session, limit):
        raise ValueError("cached_report_not_release_eligible")
    if (candidates_path.is_symlink() or candidates_path.resolve().parent != report.resolve()
            or not candidates_path.is_file()):
        raise ValueError("cached_candidates_missing")
    if require_freshness_proof:
        try:
            from audit_mobile_candidate_freshness import verified_freshness
        except ModuleNotFoundError:
            from scripts.audit_mobile_candidate_freshness import verified_freshness
        if not verified_freshness(report, session, metadata["candidate_count"]):
            raise ValueError("cached_report_freshness_not_verified")
    return run_id, metadata


def reusable_report(published: dict, report_root: Path, session: str) -> tuple[str, dict]:
    """Reuse only the exact, healthy completed report already published."""
    if (published.get("marketDataDate") != session
            or published.get("sourceReleaseEligible") is not True
            or published.get("sourcePartial") is not False):
        raise ValueError("published_session_not_reusable")
    return completed_report(str(published.get("latestRun") or ""), report_root, session)


def recoverable_completed_report(settings, session) -> tuple[str, dict] | None:
    """Find the newest healthy cached result without running or ranking stocks.

    A report alone is insufficient: independent cache restore can miss the
    corresponding prices or original scanner universe. Export validation still
    supplies the final per-ticker price and publication gates.
    """
    import duckdb
    from stock_scout.pipeline.mobile_swing import _load_universe

    root = settings.project_root / settings.reports.output_dir
    source = settings.project_root / "data" / "universe" / "latest.txt"
    market = settings.project_root / "data" / "market" / "market.duckdb"
    if (not root.is_dir() or root.is_symlink() or not source.is_file()
            or source.is_symlink() or not market.is_file() or market.is_symlink()):
        return None
    tickers = source.read_text(encoding="utf-8").splitlines()
    if (not tickers or len(tickers) != len(set(tickers)) or any(
            not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}|nan", ticker) for ticker in tickers)):
        return None
    try:
        with duckdb.connect(str(market), read_only=True) as connection:
            # A restored database must actually contain the target session.
            if not connection.execute("SELECT count(*) FROM ohlcv_daily WHERE date = ?", [session]).fetchone()[0]:
                return None
    except Exception:
        return None

    def version(path: Path) -> int:
        match = re.fullmatch(re.escape(session.isoformat()) + r"(?: \(([1-9]\d{0,5})\))?", path.name)
        return int(match.group(1) or 0) if match else -1

    for report in sorted(root.iterdir(), key=version, reverse=True):
        if version(report) < 0:
            continue
        try:
            run_id, metadata = completed_report(report.name, root, session.isoformat(), require_freshness_proof=True)
            # A nominally healthy report may have been blocked by the actual
            # session-bar gate. Never recover that ranking after a failed fetch.
            freshness = audit_candidates(report, market, session.isoformat())
            if freshness["fresh"] / freshness["candidates"] < MIN_CANDIDATE_FRESH_RATIO:
                continue
            count = metadata.get("universe_pre_negcache")
            if not isinstance(count, int) or isinstance(count, bool) or count != len(tickers):
                continue
            registry = report / "swing-universe.json"
            if registry.is_symlink():
                continue
            if not registry.is_file():
                capture_completed_swing_registry(settings, run_id, metadata, session)
            payload = _load_universe(report, session)
            if (payload.get("scannerTickers", payload.get("tickers")) != tickers
                    or payload.get("invalidSymbols")):
                continue
            return run_id, metadata
        except Exception:
            # Corrupt, partial or outdated cache cannot prevent a fresh scan.
            continue
    return None


def capture_completed_swing_registry(settings, run_id: str, metadata: dict, session) -> None:
    """Recover Swing scope only when the cached and fresh scanner lists agree.

    Read the previous list before the registry builder refreshes latest.txt.
    Its legacy lowercase ``nan`` entry is left literal here: Swing capture can
    resolve it only with independently verified source identity, never by
    uppercasing it into the real ticker NAN.
    """
    from stock_scout.data.universe import build_universe_registry
    from stock_scout.pipeline.mobile_swing import capture_swing_universe

    source_path = settings.project_root / "data" / "universe" / "latest.txt"
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError("cached_scanner_universe_missing")
    source_bytes = source_path.read_bytes()
    tickers = source_bytes.decode("utf-8").splitlines()
    if (not tickers or len(set(tickers)) != len(tickers)
            or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}|nan", ticker) for ticker in tickers)):
        raise ValueError("invalid_cached_scanner_universe")
    count = metadata.get("universe_pre_negcache")
    if not isinstance(count, int) or isinstance(count, bool) or count != len(tickers):
        raise ValueError("cached_scanner_universe_count_mismatch")
    try:
        registry = build_universe_registry(settings.universe, settings.project_root)
    finally:
        # A rejected recovery must keep the original source-scope evidence.
        if not source_path.exists() or source_path.read_bytes() != source_bytes:
            source_path.write_bytes(source_bytes)
    if list(registry.tickers) != tickers:
        raise ValueError("cached_scanner_universe_changed")
    payload = capture_swing_universe(
        settings.project_root / settings.reports.output_dir / run_id, registry, session,
        prior_store=settings.project_root / "data" / "market" / "swing.duckdb")
    if payload.get("scannerTickers", payload.get("tickers")) != tickers:
        raise ValueError("captured_scanner_universe_changed")
    if payload.get("invalidSymbols"):
        raise ValueError("cached_scanner_identity_unverified")


def require_cloud_runtime(settings) -> None:
    if (settings.ai_ranker.enabled or settings.alerts.enabled
            or settings.reports.send_telegram or settings.reports.send_email
            or settings.providers.broker_provider is not None):
        raise ValueError("cloud_runtime_must_be_keyless_and_no_notify")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/mobile-cloud.yaml")
    parser.add_argument("--manifest", type=Path, default=Path("web/snapshot-data/manifest.json"))
    parser.add_argument("--status-file", type=Path, default=Path("work/mobile-scan-status.json"))
    parser.add_argument("--grace-minutes", type=int, default=45)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--scheduled", action="store_true",
                        help="Skip calendar days without a newly completed New York market session")
    parser.add_argument("--schedule-cron", default="", help="Original schedule, before GitHub queue delays")
    parser.add_argument("--recover-if-available", action="store_true",
                        help="Reuse a healthy cached target-session report before considering a new scan")
    parser.add_argument("--recovery-only", action="store_true",
                        help="Morning fallback: publish a healthy cached completed report or fail; never run the scanner")
    parser.add_argument("--public-url", help="Check that the stable public URL serves the snapshot before skipping a scan")
    parser.add_argument("--refresh-sources-only", action="store_true",
                        help="Refresh sources using the exact published completed report; never rescan stocks")
    parser.add_argument("--reuse-completed-run", default="",
                        help="Recovery only: exact cached completed run ID; capture Swing without reranking")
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
        if args.recovery_only and (not args.recover_if_available or args.force or args.limit
                                   or args.reuse_completed_run or args.refresh_sources_only):
            raise ValueError("invalid_recovery_only_options")
        now = datetime.now(timezone.utc)
        session = completed_session(now, args.grace_minutes)
        state["sessionDate"] = session.isoformat()
        if args.scheduled and not (scheduled_session_ready(now, session)
                                   or args.recovery_only and morning_recovery_ready(now, session)
                                   or delayed_evening_ready(now, session, args.schedule_cron)):
            state.update(status="skipped", reason="no_market_session_today")
            save()
            return 0
        if args.reuse_completed_run:
            if args.refresh_sources_only or args.force or args.limit:
                raise ValueError("completed_reuse_cannot_refresh_rescan_or_limit")
            from stock_scout.notifications.telegram import suppress_sends
            from stock_scout.config.loader import load_config
            suppress_sends(True)
            settings = load_config(args.config)
            require_cloud_runtime(settings)
            run_id, metadata = completed_report(
                args.reuse_completed_run, settings.project_root / settings.reports.output_dir,
                session.isoformat(), args.limit, require_freshness_proof=True)
            capture_completed_swing_registry(settings, run_id, metadata, session)
            state.update(status="healthy", runId=run_id, releaseEligible=True,
                         coverage=metadata.get("coverage_pct"), releaseFailures=[],
                         reason="reused_unpublished_completed_report")
            save()
            return 0
        if args.refresh_sources_only:
            if args.force or args.limit:
                raise ValueError("source_refresh_cannot_rescan_or_limit")
            from stock_scout.config.loader import load_config
            settings = load_config(args.config)
            published = json.loads(args.manifest.read_text(encoding="utf-8"))
            run_id, metadata = reusable_report(published, settings.project_root / settings.reports.output_dir,
                                               session.isoformat())
            state.update(status="healthy", runId=run_id, releaseEligible=True,
                         coverage=metadata.get("coverage_pct"), reason="reused_completed_report")
            save()
            return 0
        if args.manifest.exists() and not args.force and not args.limit:
            published = json.loads(args.manifest.read_text(encoding="utf-8"))
            if (published.get("marketDataDate") == session.isoformat()
                    and published.get("sourceReleaseEligible") is True):
                verified = True
                if args.public_url:
                    try:
                        from verify_mobile_publication import fetch_json  # Direct scripts/ execution.
                    except ModuleNotFoundError:
                        from scripts.verify_mobile_publication import fetch_json  # Package execution.
                    try:
                        verified = public_snapshot_matches(published, fetch_json(args.public_url.rstrip("/") + "/api/health"))
                    except Exception:
                        verified = False
                    state["publishedSessionVerified"] = verified
                if verified:
                    state.update(status="skipped", reason="already_published")
                    save()
                    return 0
        if args.recover_if_available and not args.force and not args.limit:
            from stock_scout.config.loader import load_config
            from stock_scout.notifications.telegram import suppress_sends
            suppress_sends(True)
            settings = load_config(args.config)
            require_cloud_runtime(settings)
            recovered = recoverable_completed_report(settings, session)
            if recovered:
                run_id, metadata = recovered
                state.update(status="healthy", runId=run_id, releaseEligible=True,
                             coverage=metadata.get("coverage_pct"), releaseFailures=[],
                             reason="automatically_recovered_completed_report")
                save()
                return 0
        if args.recovery_only:
            state.update(status="failed", reason="no_recoverable_completed_report")
            save()
            return 1
        from stock_scout.notifications.telegram import suppress_sends
        suppress_sends(True)
        from stock_scout.cli import _bootstrap, _persist_and_rank
        from stock_scout.data.universe import build_universe_registry
        from stock_scout.pipeline.mobile_swing import capture_swing_universe
        from stock_scout.pipeline.orchestrator import PipelineRunner
        from stock_scout.pipeline.mobile_session import prepare_session_prices, bound_cloud_fallbacks
        settings = _bootstrap(args.config)
        require_cloud_runtime(settings)
        registry = build_universe_registry(settings.universe, settings.project_root)
        tickers = registry.tickers
        if args.limit:
            tickers = tickers[:args.limit]
        state.update(status="running", phase="price_refresh", reason="preparing_completed_session")
        save()
        state["pricePreparation"] = prepare_session_prices(settings, tickers, session)
        state["phase"] = "ranking"
        save()
        runner = PipelineRunner(settings)
        bound_cloud_fallbacks(runner)
        try:
            result = runner.run(tickers, as_of=session)
        finally:
            if runner.market_store is not None:
                runner.market_store.close()
                runner.market_store = None
        _persist_and_rank(settings, result, ai_enabled=False, min_release_coverage_pct=MIN_COVERAGE_PCT)
        from stock_scout.reporting.runs import list_report_runs
        report_root = settings.project_root / settings.reports.output_dir
        matching = [r for r in list_report_runs(report_root) if r.get("base_date") == session.isoformat()]
        if not matching:
            raise RuntimeError("finished_report_not_found")
        report = max(matching, key=lambda r: (r.get("version", 0), str(r.get("created_at", ""))))
        run_id = str(report["run_id"])
        capture_swing_universe(report_root / run_id, registry, session,
                               prior_store=settings.project_root / "data" / "market" / "swing.duckdb")
        metadata_path = report_root / run_id / "run_metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if args.limit:
            metadata.update(partial=True, partial_reason="limited_verification_run", release_eligible=False)
            metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        failures = release_failures(metadata, session.isoformat(), args.limit)
        eligible = not failures
        state.update(runId=run_id, releaseEligible=eligible, coverage=metadata.get("coverage_pct"),
                     releaseFailures=failures,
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
