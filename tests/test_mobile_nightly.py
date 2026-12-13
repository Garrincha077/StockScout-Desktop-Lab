from datetime import date, datetime, timezone
import json
import sys
from types import SimpleNamespace

import pytest

from scripts.run_mobile_nightly import completed_session, release_failures, release_gate
from scripts import run_mobile_nightly


@pytest.mark.parametrize("stamp,expected", [
    ("2026-10-08T18:00:00", "2026-10-07"),
    ("2026-10-08T20:44:59", "2026-10-07"),
    ("2026-10-08T20:45:00", "2026-10-08"),
    ("2026-10-09T01:15:00", "2026-10-08"),
    ("2026-10-11T12:00:00", "2026-10-09"),
    ("2026-04-03T23:00:00", "2026-04-02"),
    ("2026-07-02T20:44:59", "2026-07-01"),
    ("2026-07-02T20:45:00", "2026-07-02"),
    ("2026-11-27T18:44:59", "2026-11-25"),
    ("2026-11-27T18:45:00", "2026-11-27"),
])
def test_only_completed_market_sessions(stamp, expected):
    assert completed_session(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)).isoformat() == expected


def test_partial_limited_and_wrong_session_never_release():
    # Contract from the failed full run's actual run_metadata.json. The
    # producer deliberately does not persist an as_of_date field.
    good = {"scan_date": "2026-10-08", "market_data_date": "2026-10-08",
            "base_date": "2026-10-08", "data_status": "OK", "partial": False,
            "release_eligible": True, "coverage_pct": 100, "candidate_count": 2000}
    assert release_gate(good, "2026-10-08", 0)
    assert release_gate({**good, "coverage_pct": 95}, "2026-10-08", 0)
    assert not release_gate({**good, "coverage_pct": 94.999}, "2026-10-08", 0)
    assert not release_gate(good, "2026-10-08", 20)
    assert not release_gate(good, "2026-10-09", 0)
    for changes, reason in (
        ({"partial": True}, "partial_report"),
        ({"coverage_pct": 94.9}, "coverage_below_95"),
        ({"candidate_count": 0}, "no_candidates"),
        ({"release_eligible": False}, "source_not_release_eligible"),
        ({"scan_date": "2026-10-07"}, "wrong_scan_date"),
        ({"market_data_date": "2026-10-07"}, "wrong_market_data_date"),
        ({"base_date": None}, "wrong_report_date"),
        ({"data_status": "PARTIAL"}, "data_status_not_ok"),
    ):
        assert release_failures({**good, **changes}, "2026-10-08", 0) == [reason]


def test_published_completed_session_skips_before_loading_the_scanner(tmp_path, monkeypatch):
    manifest = tmp_path / "published.json"
    status = tmp_path / "status.json"
    manifest.write_text(json.dumps({"marketDataDate": "2026-10-08", "sourceReleaseEligible": True}))
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *args: date(2026, 10, 8))
    monkeypatch.setattr(sys, "argv", ["nightly", "--manifest", str(manifest), "--status-file", str(status),
                                   "--config", str(tmp_path / "does-not-exist.yaml")])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["status"] == "skipped"
    assert saved["reason"] == "already_published"


def test_failed_deployment_branch_snapshot_cannot_be_treated_as_public():
    published = {"snapshotId": "new-snapshot", "marketDataDate": "2026-10-09"}
    health = {"snapshotId": "new-snapshot", "sourceSession": "2026-10-09", "ok": True,
              "readOnly": True, "releaseEligible": True, "sourcePartial": False}
    assert run_mobile_nightly.public_snapshot_matches(published, health)
    for change in [{"snapshotId": "last-good-snapshot"}, {"sourceSession": "2026-10-08"},
                   {"sourcePartial": True}, {"releaseEligible": False}, {"ok": False}, {"readOnly": False}]:
        assert not run_mobile_nightly.public_snapshot_matches(published, {**health, **change})
    assert not run_mobile_nightly.public_snapshot_matches({}, {})


def test_cloud_skip_verifies_the_public_snapshot_before_loading_scanner(tmp_path, monkeypatch):
    published = {"snapshotId": "public-snapshot", "marketDataDate": "2026-10-09", "sourceReleaseEligible": True}
    manifest = tmp_path / "manifest.json"
    status = tmp_path / "status.json"
    manifest.write_text(json.dumps(published))
    health = {"snapshotId": "public-snapshot", "sourceSession": "2026-10-09", "ok": True,
              "readOnly": True, "releaseEligible": True, "sourcePartial": False}
    monkeypatch.setattr("scripts.verify_mobile_publication.fetch_json", lambda *_: health)
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *args: date(2026, 10, 9))
    monkeypatch.setattr(sys, "argv", ["nightly", "--manifest", str(manifest), "--status-file", str(status),
                                   "--public-url", "https://unused.invalid", "--config", str(tmp_path / "missing.yaml")])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["status"] == "skipped" and saved["publishedSessionVerified"] is True


def _completed_report(tmp_path):
    report_root = tmp_path / "reports"
    report = report_root / "2026-10-08"
    report.mkdir(parents=True)
    metadata = {"scan_date": "2026-10-08", "market_data_date": "2026-10-08",
                "base_date": "2026-10-08", "data_status": "OK", "partial": False,
                "release_eligible": True, "coverage_pct": 100, "candidate_count": 1}
    (report / "run_metadata.json").write_text(json.dumps(metadata))
    (report / "candidates.csv").write_text("ticker\nAAA\n")
    (report / "candidates.json").write_text(json.dumps([{"ticker": "AAA"}]))
    from scripts.audit_mobile_candidate_freshness import record_freshness
    record_freshness(report, {"session": "2026-10-08", "candidates": 1, "fresh": 1})
    manifest = {"marketDataDate": "2026-10-08", "latestRun": report.name,
                "sourceReleaseEligible": True, "sourcePartial": False}
    return report_root, metadata, manifest


def test_source_refresh_reuses_exact_published_report_without_running_scanner(tmp_path, monkeypatch):
    from stock_scout.config.schema import Settings
    root, metadata, published = _completed_report(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(published))
    status = tmp_path / "status.json"
    settings = Settings(project_root=tmp_path)
    monkeypatch.setattr("stock_scout.config.loader.load_config", lambda *_: settings)
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *args: date(2026, 10, 8))
    monkeypatch.setattr(sys, "argv", ["nightly", "--refresh-sources-only", "--manifest", str(manifest),
                                   "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["status"] == "healthy" and saved["reason"] == "reused_completed_report"
    assert saved["runId"] == published["latestRun"] and saved["releaseEligible"] is True
    assert json.loads((root / published["latestRun"] / "run_metadata.json").read_text()) == metadata
    assert (root / published["latestRun"] / "candidates.csv").read_text() == "ticker\nAAA\n"


@pytest.mark.parametrize("problem", ["old_session", "partial_publication", "partial_report", "missing_candidates", "path_escape"])
def test_source_refresh_rejects_unusable_cached_report(tmp_path, problem):
    root, metadata, published = _completed_report(tmp_path)
    report = root / published["latestRun"]
    if problem == "old_session":
        published["marketDataDate"] = "2026-10-07"
    elif problem == "partial_publication":
        published["sourcePartial"] = True
    elif problem == "partial_report":
        metadata["partial"] = True
        (report / "run_metadata.json").write_text(json.dumps(metadata))
    elif problem == "missing_candidates":
        (report / "candidates.csv").unlink()
    else:
        published["latestRun"] = "../2026-10-08"
    with pytest.raises(ValueError):
        run_mobile_nightly.reusable_report(published, root, "2026-10-08")


def _unpublished_recovery(tmp_path, monkeypatch):
    from stock_scout.config.schema import Settings

    root, metadata, _ = _completed_report(tmp_path)
    run_id = "2026-10-08 (1)"
    report = root / "2026-10-08"
    report.rename(root / run_id)
    report = root / run_id
    # Keep the old source identifiers literal, including the NA parsing alias.
    tickers = ["AAA", "NAN", "ZZZ", "nan"]
    metadata["universe_pre_negcache"] = len(tickers)
    (report / "run_metadata.json").write_text(json.dumps(metadata))
    source = tmp_path / "data" / "universe" / "latest.txt"
    source.parent.mkdir(parents=True)
    source.write_text("\n".join(tickers) + "\n")
    settings = Settings(project_root=tmp_path)
    settings.ai_ranker.enabled = False
    settings.alerts.enabled = False
    settings.reports.send_telegram = False
    settings.reports.send_email = False
    settings.providers.broker_provider = None
    calls = {"registry": 0, "capture": 0, "ranking": 0, "scanner": 0}
    registry = SimpleNamespace(tickers=tickers.copy(), records=[])

    def universe(*_):
        calls["registry"] += 1
        source.write_text("\n".join(registry.tickers) + "\n")
        return registry

    def capture(received_report, received_registry, session, *, prior_store):
        calls["capture"] += 1
        assert received_report == report
        assert received_registry is registry
        assert session == date(2026, 10, 8)
        assert prior_store == tmp_path / "data" / "market" / "swing.duckdb"
        # The capture module independently verifies NA; it retains exact scope.
        payload = {"scannerTickers": tickers, "tickers": ["AAA", "NAN", "ZZZ", "NA"],
                   "invalidSymbols": []}
        (report / "swing-universe.json").write_text(json.dumps(payload))
        return payload

    def forbidden_rank(*_, **__):
        calls["ranking"] += 1
        raise AssertionError("completed recovery must never rerank")

    def forbidden_scan(*_, **__):
        calls["scanner"] += 1
        raise AssertionError("completed recovery must never run or bootstrap scanner")

    monkeypatch.setattr("stock_scout.config.loader.load_config", lambda *_: settings)
    monkeypatch.setattr("stock_scout.notifications.telegram.suppress_sends", lambda *_: None)
    monkeypatch.setattr("stock_scout.data.universe.build_universe_registry", universe)
    monkeypatch.setattr("stock_scout.pipeline.mobile_swing.capture_swing_universe", capture)
    monkeypatch.setattr("stock_scout.cli._persist_and_rank", forbidden_rank)
    monkeypatch.setattr("stock_scout.cli._bootstrap", forbidden_scan)
    monkeypatch.setattr("stock_scout.pipeline.orchestrator.PipelineRunner", forbidden_scan)
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: date(2026, 10, 8))
    return settings, report, metadata, source, registry, calls


def test_explicit_unpublished_recovery_keeps_exact_report_and_never_reranks(tmp_path, monkeypatch):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    candidates_before = (report / "candidates.csv").read_bytes()
    metadata_before = (report / "run_metadata.json").read_bytes()
    source_before = source.read_bytes()
    status = tmp_path / "status.json"
    # An unpublished completed report needs no manifest and cannot auto-skip.
    monkeypatch.setattr(sys, "argv", ["nightly", "--reuse-completed-run", report.name,
                                    "--manifest", str(tmp_path / "absent.json"),
                                    "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["status"] == "healthy" and saved["releaseEligible"] is True
    assert saved["runId"] == report.name
    assert saved["reason"] == "reused_unpublished_completed_report"
    assert calls == {"registry": 1, "capture": 1, "ranking": 0, "scanner": 0}
    assert registry.tickers == ["AAA", "NAN", "ZZZ", "nan"]
    assert (report / "candidates.csv").read_bytes() == candidates_before
    assert (report / "run_metadata.json").read_bytes() == metadata_before
    assert source.read_bytes() == source_before


@pytest.mark.parametrize("options", [
    ["--limit", "1"], ["--force"], ["--refresh-sources-only"],
])
def test_completed_recovery_rejects_conflicting_modes_before_loading_config(tmp_path, monkeypatch, options):
    status = tmp_path / "status.json"
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: date(2026, 10, 8))
    monkeypatch.setattr("stock_scout.config.loader.load_config", lambda *_: pytest.fail("must reject options first"))
    monkeypatch.setattr(sys, "argv", ["nightly", "--reuse-completed-run", "2026-10-08 (1)",
                                    "--status-file", str(status), *options])
    assert run_mobile_nightly.main() == 1
    assert json.loads(status.read_text())["releaseEligible"] is False


@pytest.mark.parametrize("problem", [
    "old_session", "wrong_scan_date", "wrong_market_date", "partial", "not_release_eligible",
    "low_coverage", "empty_candidates", "missing_candidates", "path_escape", "wrong_folder_date",
])
def test_completed_recovery_requires_exact_current_full_report(tmp_path, monkeypatch, problem):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    run_id = report.name
    changes = {
        "wrong_scan_date": {"scan_date": "2026-10-07"},
        "wrong_market_date": {"market_data_date": "2026-10-07"},
        "partial": {"partial": True},
        "not_release_eligible": {"release_eligible": False},
        "low_coverage": {"coverage_pct": 94.9},
        "empty_candidates": {"candidate_count": 0},
    }
    metadata.update(changes.get(problem, {}))
    (report / "run_metadata.json").write_text(json.dumps(metadata))
    if problem == "old_session":
        monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: date(2026, 10, 9))
    elif problem == "missing_candidates":
        (report / "candidates.csv").unlink()
    elif problem == "path_escape":
        run_id = "../" + report.name
    elif problem == "wrong_folder_date":
        report.rename(report.parent / "2026-10-09")
        run_id = "2026-10-09"
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", ["nightly", "--reuse-completed-run", run_id,
                                    "--status-file", str(status)])
    assert run_mobile_nightly.main() == 1
    assert json.loads(status.read_text())["releaseEligible"] is False
    assert calls == {"registry": 0, "capture": 0, "ranking": 0, "scanner": 0}


@pytest.mark.parametrize("problem", ["missing", "empty", "duplicate", "invalid_symbol", "count_mismatch", "missing_count"])
def test_completed_recovery_rejects_missing_or_invalid_original_universe(tmp_path, monkeypatch, problem):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    if problem == "missing":
        source.unlink()
    elif problem == "empty":
        source.write_text("")
    elif problem == "duplicate":
        source.write_text("AAA\nAAA\nZZZ\nnan\n")
    elif problem == "invalid_symbol":
        source.write_text("AAA\n../NAN\nZZZ\nnan\n")
    elif problem == "count_mismatch":
        metadata["universe_pre_negcache"] -= 1
    else:
        metadata.pop("universe_pre_negcache")
    with pytest.raises(ValueError):
        run_mobile_nightly.capture_completed_swing_registry(settings, report.name, metadata, date(2026, 10, 8))
    assert calls == {"registry": 0, "capture": 0, "ranking": 0, "scanner": 0}


@pytest.mark.parametrize("changed", [["AAA", "ZZZ", "NAN", "nan"], ["AAA", "NAN", "ZZZ", "NA"], ["AAA", "NAN", "ZZZ"]])
def test_completed_recovery_requires_exact_order_and_restores_original_cache(tmp_path, monkeypatch, changed):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    original = source.read_bytes()
    registry.tickers = changed
    with pytest.raises(ValueError, match="cached_scanner_universe_changed"):
        run_mobile_nightly.capture_completed_swing_registry(settings, report.name, metadata, date(2026, 10, 8))
    assert source.read_bytes() == original
    assert calls == {"registry": 1, "capture": 0, "ranking": 0, "scanner": 0}
    assert not (report / "swing-universe.json").exists()


def test_completed_recovery_rejects_unverified_legacy_identity(tmp_path, monkeypatch):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    monkeypatch.setattr("stock_scout.pipeline.mobile_swing.capture_swing_universe", lambda *_args, **_kwargs: {
        "scannerTickers": registry.tickers, "invalidSymbols": [{"scannerTicker": "nan", "reason": "unverified"}]})
    with pytest.raises(ValueError, match="cached_scanner_identity_unverified"):
        run_mobile_nightly.capture_completed_swing_registry(settings, report.name, metadata, date(2026, 10, 8))
    assert calls["ranking"] == 0 and calls["scanner"] == 0


@pytest.mark.parametrize("stamp,session,ready", [
    ("2026-03-06T22:15:00", "2026-03-06", True),  # EST before DST.
    ("2026-03-09T21:15:00", "2026-03-09", True),  # EDT after DST.
    ("2026-11-02T22:15:00", "2026-11-02", True),  # EST after DST.
    ("2026-11-27T22:15:00", "2026-11-27", True),  # Early-close session.
    ("2026-03-29T21:15:00", "2026-03-27", False), # Sunday.
    ("2026-07-03T21:15:00", "2026-07-02", False), # Independence Day observed.
])
def test_daily_schedule_uses_new_york_session_not_host_date(stamp, session, ready):
    now = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
    assert run_mobile_nightly.scheduled_session_ready(now, date.fromisoformat(session)) is ready


@pytest.mark.parametrize("stamp,session,ready", [
    ("2026-10-14T11:15:00", "2026-10-13", True),  # 07:15 EDT Wednesday.
    ("2026-10-19T11:15:00", "2026-10-16", True),  # Monday catches Friday.
    ("2026-11-02T12:15:00", "2026-10-30", True),  # 07:15 EST after DST.
    ("2026-10-18T11:15:00", "2026-10-16", False), # Sunday cannot recover.
    ("2026-10-14T16:15:00", "2026-10-13", True),  # Delayed recovery may publish, never rerank.
    ("2026-10-14T11:15:00", "2026-10-14", False), # No premature same-day recovery.
])
def test_morning_recovery_only_uses_last_completed_market_session(stamp, session, ready):
    now = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
    assert run_mobile_nightly.morning_recovery_ready(now, date.fromisoformat(session)) is ready


def test_morning_recovery_missing_cache_fails_without_starting_scanner(tmp_path, monkeypatch):
    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    monkeypatch.setattr(run_mobile_nightly, "recoverable_completed_report", lambda *_: None)
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", [
        "nightly", "--recovery-only", "--recover-if-available",
        "--manifest", str(tmp_path / "no-manifest.json"),
        "--status-file", str(status),
    ])
    assert run_mobile_nightly.main() == 1
    saved = json.loads(status.read_text())
    assert saved["status"] == "failed" and saved["reason"] == "no_recoverable_completed_report"
    assert calls["ranking"] == 0 and calls["scanner"] == 0


def test_scheduled_non_trading_day_skips_without_loading_scanner(tmp_path, monkeypatch):
    status = tmp_path / "status.json"
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: date(2026, 10, 9))
    monkeypatch.setattr(run_mobile_nightly, "scheduled_session_ready", lambda *_: False)
    monkeypatch.setattr("stock_scout.config.loader.load_config", lambda *_: pytest.fail("calendar skip must precede config"))
    monkeypatch.setattr(sys, "argv", ["nightly", "--scheduled", "--recover-if-available", "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    assert json.loads(status.read_text())["reason"] == "no_market_session_today"


def _automatic_recovery(tmp_path, monkeypatch):
    import duckdb

    settings, report, metadata, source, registry, calls = _unpublished_recovery(tmp_path, monkeypatch)
    payload = {
        "schemaVersion": "stockscout-swing-universe/v1", "sessionDate": "2026-10-08",
        "scannerTickers": registry.tickers, "sourceCount": 4,
        "tickers": ["AAA", "NAN", "ZZZ", "NA"], "count": 4,
        "rows": [{"ticker": ticker} for ticker in ["AAA", "NAN", "ZZZ", "NA"]],
        "symbolCorrections": [{"scannerIndex": 3, "scannerTicker": "nan", "ticker": "NA"}],
        "correctionCount": 1, "invalidSymbols": [], "invalidCount": 0,
    }
    (report / "swing-universe.json").write_text(json.dumps(payload))
    (report / "candidates.json").write_text(json.dumps([{"ticker": "AAA"}]))
    market = tmp_path / "data" / "market" / "market.duckdb"
    market.parent.mkdir()
    with duckdb.connect(str(market)) as connection:
        connection.execute("CREATE TABLE ohlcv_daily (ticker VARCHAR, date DATE)")
        connection.execute("INSERT INTO ohlcv_daily VALUES ('AAA', '2026-10-08')")
    return settings, report, metadata, source, registry, calls


@pytest.mark.parametrize("stamp,session,cron,ready", [
    ("2026-10-15T04:44:07", "2026-10-14", "15 20 * * *", True),
    ("2026-10-17T04:44:07", "2026-10-16", "15 20 * * *", True),
    ("2026-11-03T05:44:07", "2026-11-02", "15 17 * * *", True),
    ("2026-10-18T21:15:00", "2026-10-16", "15 17 * * *", False),
    ("2026-10-15T04:44:07", "2026-10-14", "", False),
])
def test_delayed_evening_retries_survive_new_york_midnight(stamp, session, cron, ready):
    now = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
    assert run_mobile_nightly.delayed_evening_ready(now, date.fromisoformat(session), cron) is ready


def test_recovery_rejects_nominal_healthy_report_with_stale_candidate_bars(tmp_path, monkeypatch):
    settings, report, *_ = _automatic_recovery(tmp_path, monkeypatch)
    (report / "candidates.json").write_text('[{"ticker":"AAA"},{"ticker":"NAN"}]')
    assert run_mobile_nightly.recoverable_completed_report(settings, date(2026, 10, 8)) is None


def test_later_price_repairs_cannot_validate_a_previously_failed_ranking(tmp_path, monkeypatch):
    from scripts.audit_mobile_candidate_freshness import record_freshness
    settings, report, *_ = _automatic_recovery(tmp_path, monkeypatch)
    record_freshness(report, {"session": "2026-10-08", "candidates": 1, "fresh": 0})
    # The store is now fresh, but the ranked artifact was rejected at creation.
    assert run_mobile_nightly.audit_candidates(report, tmp_path / "data/market/market.duckdb", "2026-10-08")["fresh"] == 1
    assert run_mobile_nightly.recoverable_completed_report(settings, date(2026, 10, 8)) is None
    with pytest.raises(ValueError, match="cached_report_freshness_not_verified"):
        run_mobile_nightly.completed_report(report.name, report.parent, "2026-10-08", require_freshness_proof=True)


def test_actual_delayed_evening_schedule_recovers_instead_of_green_calendar_skip(tmp_path, monkeypatch):
    *_, calls = _automatic_recovery(tmp_path, monkeypatch)

    class DelayedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 9, 4, 44, tzinfo=timezone.utc)

    monkeypatch.setattr(run_mobile_nightly, "datetime", DelayedClock)
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", ["nightly", "--scheduled", "--schedule-cron", "15 20 * * *",
                                    "--recover-if-available", "--manifest", str(tmp_path / "absent.json"),
                                    "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    assert json.loads(status.read_text())["reason"] == "automatically_recovered_completed_report"
    assert calls["scanner"] == calls["ranking"] == 0


def test_automatic_recovery_keeps_healthy_ranking_without_network_or_rescan(tmp_path, monkeypatch):
    settings, report, metadata, source, registry, calls = _automatic_recovery(tmp_path, monkeypatch)
    before = {path.name: path.read_bytes() for path in report.iterdir()}
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", ["nightly", "--recover-if-available", "--manifest", str(tmp_path / "absent.json"),
                                    "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["status"] == "healthy" and saved["releaseEligible"] is True
    assert saved["runId"] == report.name and saved["reason"] == "automatically_recovered_completed_report"
    assert calls == {"registry": 0, "capture": 0, "ranking": 0, "scanner": 0}
    assert {path.name: path.read_bytes() for path in report.iterdir()} == before


def test_recovery_after_failed_deployment_verifies_public_url_then_reuses_report(tmp_path, monkeypatch):
    settings, report, metadata, source, registry, calls = _automatic_recovery(tmp_path, monkeypatch)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"snapshotId": "not-yet-live", "marketDataDate": "2026-10-08", "sourceReleaseEligible": True}))
    monkeypatch.setattr("scripts.verify_mobile_publication.fetch_json", lambda *_: {
        "snapshotId": "last-good", "sourceSession": "2026-10-07", "ok": True, "readOnly": True,
        "sourcePartial": False, "releaseEligible": True})
    status = tmp_path / "status.json"
    monkeypatch.setattr(sys, "argv", ["nightly", "--recover-if-available", "--public-url", "https://unused.invalid",
                                    "--manifest", str(manifest), "--status-file", str(status)])
    assert run_mobile_nightly.main() == 0
    saved = json.loads(status.read_text())
    assert saved["publishedSessionVerified"] is False
    assert saved["reason"] == "automatically_recovered_completed_report"
    assert calls["ranking"] == calls["scanner"] == 0


@pytest.mark.parametrize("problem", ["missing_market", "wrong_market_session", "wrong_scope", "partial", "invalid_registry"])
def test_automatic_recovery_rejects_incomplete_cache(tmp_path, monkeypatch, problem):
    import duckdb

    settings, report, metadata, source, registry, calls = _automatic_recovery(tmp_path, monkeypatch)
    market = tmp_path / "data" / "market" / "market.duckdb"
    if problem == "missing_market":
        market.unlink()
    elif problem == "wrong_market_session":
        with duckdb.connect(str(market)) as connection:
            connection.execute("UPDATE ohlcv_daily SET date = '2026-10-07'")
    elif problem == "wrong_scope":
        source.write_text("AAA\nNAN\nZZZ\nNA\n")
    elif problem == "partial":
        (report / "run_metadata.json").write_text(json.dumps({**metadata, "partial": True}))
    else:
        (report / "swing-universe.json").write_text("{}")
    assert run_mobile_nightly.recoverable_completed_report(settings, date(2026, 10, 8)) is None
    assert calls["ranking"] == calls["scanner"] == 0


def test_automatic_recovery_prefers_newest_healthy_version(tmp_path, monkeypatch):
    import shutil

    settings, report, metadata, source, registry, calls = _automatic_recovery(tmp_path, monkeypatch)
    newest = report.parent / "2026-10-08 (3)"
    invalid = report.parent / "2026-10-08 (4)"
    shutil.copytree(report, newest)
    shutil.copytree(report, invalid)
    (invalid / "run_metadata.json").write_text(json.dumps({**metadata, "partial": True}))
    recovered = run_mobile_nightly.recoverable_completed_report(settings, date(2026, 10, 8))
    assert recovered[0] == newest.name


@pytest.mark.parametrize("options", [["--force"], ["--limit", "5"]])
def test_explicit_rescan_and_verification_bypass_automatic_reuse(tmp_path, monkeypatch, options):
    calls = []
    monkeypatch.setattr(run_mobile_nightly, "completed_session", lambda *_: date(2026, 10, 8))
    monkeypatch.setattr(run_mobile_nightly, "recoverable_completed_report", lambda *_: pytest.fail("explicit rescan cannot reuse cache"))

    def bootstrap(*_):
        calls.append("scanner_bootstrap")
        raise RuntimeError("test stops before network")

    monkeypatch.setattr("stock_scout.cli._bootstrap", bootstrap)
    monkeypatch.setattr(sys, "argv", ["nightly", "--recover-if-available", "--manifest", str(tmp_path / "missing.json"),
                                    "--status-file", str(tmp_path / "status.json"), *options])
    assert run_mobile_nightly.main() == 1
    assert calls == ["scanner_bootstrap"]
