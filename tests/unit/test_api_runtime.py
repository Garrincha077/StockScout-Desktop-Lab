from __future__ import annotations

import json
import os

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import main
from stock_scout.config.schema import Settings


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(main, "DRAWINGS_PATH", tmp_path / "drawings.json")
    monkeypatch.setattr(main, "ALERTS_PATH", tmp_path / "alerts.json")
    monkeypatch.setattr(main, "ALERT_EVENTS_PATH", tmp_path / "alert_events.json")
    monkeypatch.setattr(main, "WATCHLISTS_PATH", tmp_path / "watchlists.json")
    # The scan lock is a real file under logs/. Left pointing there, any test
    # that starts a scan fails whenever a scan actually happens to be running
    # on the machine - which cost real time to diagnose, because the failure
    # looks exactly like a regression in the code under test.
    monkeypatch.setattr(main, "_SCAN_PROCESS_LOCK_PATH", tmp_path / "ui_scan.pid.json")
    return TestClient(main.app)


def _candidate(score: float = 10.0) -> dict:
    return {
        "ticker": "AAA",
        "as_of": "2026-05-29",
        "score": score,
        "score_breakdown": {
            "liquidity": 100.0,
            "trend": 0.0,
            "relative_strength": 0.0,
            "setup_quality": 0.0,
            "tightness": 0.0,
            "volume_confirmation": 0.0,
        },
        "reasons": [
            {"text": "liquidity_score=100.0 (weight 0.10, contrib 10.0)", "weight": 0.1, "category": "liquidity"}
        ],
        "actionability": "watch",
    }


def _write_report(root, run_id: str, *, created_at: str, score: float = 10.0) -> None:
    d = root / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "candidates.json").write_text(json.dumps([_candidate(score)]), encoding="utf-8")
    (d / "excluded.json").write_text("[]", encoding="utf-8")
    (d / "run_metadata.json").write_text(
        json.dumps({"created_at": created_at, "base_date": run_id[:10]}),
        encoding="utf-8",
    )


def test_scout_cli_cmd_uses_python_module_not_path_exe() -> None:
    cmd = main._scout_cli_cmd(["smoke", "--no-ai"])

    assert cmd[1:3] == ["-m", "stock_scout.cli"]
    assert cmd[-2:] == ["smoke", "--no-ai"]
    assert "scout.exe" not in cmd[0].lower()


def test_scan_start_preflight_payload_and_retry(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    started: list[tuple[list[str], str, dict]] = []
    monkeypatch.setattr(main, "_last_scan_request", None)
    with main._scan_lock:
        main._scan_state["running"] = False

    monkeypatch.setattr(main, "_preflight_scan", lambda *args, **kwargs: None)

    def fake_start(args: list[str], mode: str, request_payload: dict) -> dict:
        main._last_scan_request = request_payload
        started.append((args, mode, request_payload))
        return {"started": True, "status": "running", "mode": mode, "command": " ".join(args)}

    monkeypatch.setattr(main, "_start_scan_job", fake_start)

    response = client.post("/api/scan/start", json={"mode": "smoke", "no_ai": True})
    assert response.status_code == 200
    assert response.json()["command"] == "smoke --no-ai"
    assert started[-1][0] == ["smoke", "--no-ai"]

    response = client.post("/api/scan/retry")
    assert response.status_code == 200
    assert started[-1][0] == ["smoke", "--no-ai"]


def test_start_scan_job_reserves_slot_before_background_thread_starts(monkeypatch) -> None:
    started = []

    class DeferredThread:
        def __init__(self, *args, **kwargs):
            started.append((args, kwargs))

        def start(self):
            return None

    monkeypatch.setattr(main.threading, "Thread", DeferredThread)
    monkeypatch.setattr(main.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(main, "_reserve_scan_process_lock", lambda *_args: {})
    with main._scan_lock:
        main._scan_state["running"] = False
        main._scan_state["status"] = "idle"

    try:
        result = main._start_scan_job(["smoke", "--no-ai"], "smoke", {"type": "scan"})

        assert result["ok"] is True
        assert main._scan_state["status"] == "starting"
        assert len(started) == 1
        with pytest.raises(main.HTTPException) as exc:
            main._start_scan_job(["smoke", "--no-ai"], "smoke", {"type": "scan"})
        assert exc.value.status_code == 409
    finally:
        with main._scan_lock:
            main._scan_state["running"] = False
            main._scan_state["status"] = "idle"


def test_stale_scan_process_lock_is_removed(tmp_path, monkeypatch) -> None:
    lock_path = tmp_path / "ui_scan.pid.json"
    lock_path.write_text(
        json.dumps({"pid": 1234, "process_start_token": "old-token", "kind": "scan"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "_SCAN_PROCESS_LOCK_PATH", lock_path)
    monkeypatch.setattr(main, "_process_start_token", lambda _pid: None)

    assert main._active_scan_process_lock() is None
    assert not lock_path.exists()


def test_process_start_token_identifies_current_process() -> None:
    assert main._process_start_token(os.getpid())


def test_active_persistent_scan_lock_blocks_new_start(tmp_path, monkeypatch) -> None:
    lock_path = tmp_path / "ui_scan.pid.json"
    monkeypatch.setattr(main, "_SCAN_PROCESS_LOCK_PATH", lock_path)
    monkeypatch.setattr(main, "_process_start_token", lambda _pid: "same-process")
    lock_path.write_text(
        json.dumps({"pid": 4321, "process_start_token": "same-process", "kind": "scan"}),
        encoding="utf-8",
    )

    with pytest.raises(main.HTTPException) as exc:
        main._reserve_scan_process_lock(["run", "--no-ai"], "run")

    assert exc.value.status_code == 409
    assert "4321" in str(exc.value.detail)


def test_scan_status_recovers_running_process_after_api_restart(monkeypatch) -> None:
    active = {
        "kind": "scan",
        "pid": 9876,
        "mode": "run",
        "command": "run --no-ai",
        "started_at": "2026-07-22T22:00:00",
    }
    monkeypatch.setattr(main, "_active_scan_process_lock", lambda: active)
    monkeypatch.setattr(main, "_latest_run_date", lambda: None)
    with main._scan_lock:
        main._scan_state["running"] = False
        main._scan_state["status"] = "idle"

    state = main.scan_status()

    assert state["running"] is True
    assert state["pid"] == 9876
    assert state["inherited"] is True


def test_scan_retry_is_blocked_by_inherited_process(monkeypatch) -> None:
    monkeypatch.setattr(main, "_active_scan_process_lock", lambda: {"pid": 9876, "kind": "scan"})
    with main._scan_lock:
        main._scan_state["running"] = False

    with pytest.raises(main.HTTPException) as exc:
        main.scan_retry()

    assert exc.value.status_code == 409
    assert "9876" in str(exc.value.detail)


def test_scan_cancel_terminates_inherited_scan(monkeypatch) -> None:
    active = {
        "kind": "scan",
        "pid": 9876,
        "process_start_token": "token",
    }
    terminated = []
    monkeypatch.setattr(main, "_active_scan_process_lock", lambda: active)
    monkeypatch.setattr(main, "_terminate_scan_pid", lambda pid, token: terminated.append((pid, token)))
    monkeypatch.setattr(main, "_scan_process", None)
    with main._scan_lock:
        main._scan_state["running"] = False

    result = main.scan_cancel()

    assert result == {"ok": True, "pid": 9876, "inherited": True}
    assert terminated == [(9876, "token")]


def test_scan_background_transfers_and_cleans_persistent_lock(tmp_path, monkeypatch) -> None:
    lock_path = tmp_path / "logs" / "ui_scan.pid.json"
    monkeypatch.setattr(main, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main, "_SCAN_PROCESS_LOCK_PATH", lock_path)
    monkeypatch.setattr(main, "_scout_cli_cmd", lambda args: ["python", *args])
    monkeypatch.setattr(main, "_latest_run_date", lambda: None)
    monkeypatch.setattr(main, "_clear_api_data_caches", lambda: None)
    main._write_scan_process_lock(
        {
            "kind": "launcher",
            "pid": os.getpid(),
            "process_start_token": main._process_start_token(os.getpid()),
        }
    )

    class FinishedProcess:
        pid = os.getpid()

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return None

        def terminate(self):
            raise AssertionError("successful process must not be terminated")

    monkeypatch.setattr(main.subprocess, "Popen", lambda *_args, **_kwargs: FinishedProcess())

    main._run_scan_background(["smoke", "--no-ai"], "smoke")

    assert not lock_path.exists()
    assert main._scan_state["running"] is False
    assert main._scan_state["status"] == "completed"


def test_runs_latest_uses_created_at_and_delete_version_only(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    _write_report(reports, "2026-05-29", created_at="2026-05-29T10:00:00+00:00")
    _write_report(reports, "2026-05-29 (1)", created_at="2026-05-29T11:00:00+00:00")
    monkeypatch.setattr(main, "REPORTS_DIR", reports)
    main._clear_api_data_caches()
    client = _client(tmp_path, monkeypatch)

    latest = client.get("/api/runs/latest")
    assert latest.status_code == 200
    assert latest.json()["date"] == "2026-05-29 (1)"

    original_delete = client.delete("/api/runs/2026-05-29")
    assert original_delete.status_code == 400

    invalid_delete = client.delete("/api/runs/not-a-run")
    assert invalid_delete.status_code in {400, 404}

    version_delete = client.delete("/api/runs/2026-05-29%20%281%29")
    assert version_delete.status_code == 200
    assert not (reports / "2026-05-29 (1)").exists()


def test_rescore_is_disabled_while_ranking_is_frozen(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    _write_report(reports, "2026-05-29", created_at="2026-05-29T10:00:00+00:00", score=10.0)
    monkeypatch.setattr(main, "REPORTS_DIR", reports)
    main._clear_api_data_caches()
    client = _client(tmp_path, monkeypatch)

    response = client.post("/api/runs/2026-05-29/rescore")

    assert response.status_code == 409
    assert "ranking changes are frozen" in response.json()["detail"]
    assert not (reports / "2026-05-29 (1)").exists()


def test_api_market_store_opens_read_only(tmp_path, monkeypatch) -> None:
    from stock_scout.data.market_store import MarketDataStore

    seen: dict[str, object] = {}
    sentinel = object()

    def fake_from_settings(settings, **kwargs):
        seen["settings"] = settings
        seen.update(kwargs)
        return sentinel

    monkeypatch.setattr(main, "_api_settings", lambda: Settings(project_root=tmp_path))
    monkeypatch.setattr(MarketDataStore, "from_settings", staticmethod(fake_from_settings))

    assert main._api_market_store() is sentinel
    assert seen["read_only"] is True
    assert seen["lock_timeout_seconds"] == 5.0


def test_run_endpoints_accept_encoded_version_ids(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    _write_report(reports, "2026-05-29 (1)", created_at="2026-05-29T11:00:00+00:00")
    monkeypatch.setattr(main, "REPORTS_DIR", reports)
    main._clear_api_data_caches()
    client = _client(tmp_path, monkeypatch)

    response = client.get("/api/runs/2026-05-29%2520%25281%2529/candidates")

    assert response.status_code == 200
    assert response.json()[0]["ticker"] == "AAA"


def test_ohlcv_endpoint_prefers_market_store(tmp_path, monkeypatch) -> None:
    idx = pd.to_datetime(["2026-05-28", "2026-05-29"])
    bars = pd.DataFrame(
        {
            "open": [10.0, 11.0],
            "high": [12.0, 13.0],
            "low": [9.0, 10.0],
            "close": [11.0, 12.0],
            "volume": [1000, 2000],
        },
        index=idx,
    )

    class FakeStore:
        def read_ohlcv_resampled(self, ticker: str, interval: str, *, limit: int):
            assert ticker == "AAA"
            assert interval == "d"
            assert limit == 300
            return bars

    monkeypatch.setattr(main, "_api_settings", lambda: Settings(project_root=tmp_path))
    monkeypatch.setattr(main, "_api_market_store", lambda: FakeStore())
    monkeypatch.setattr(main, "_resolve_ohlcv_path", lambda *_args, **_kwargs: None)
    client = _client(tmp_path, monkeypatch)

    response = client.get("/api/runs/2026-05-29/ohlcv/AAA")

    assert response.status_code == 200
    assert response.json()[-1]["time"] == "2026-05-29"
    assert response.json()[-1]["close"] == 12.0


def test_ohlcv_endpoint_passes_interval_and_caps_bar_count(tmp_path, monkeypatch) -> None:
    """A 20Y/Max range must aggregate server-side, and never exceed the cap."""
    seen: list[tuple[str, int]] = []

    class FakeStore:
        def read_ohlcv_resampled(self, ticker: str, interval: str, *, limit: int):
            seen.append((interval, limit))
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    monkeypatch.setattr(main, "_api_settings", lambda: Settings(project_root=tmp_path))
    monkeypatch.setattr(main, "_api_market_store", lambda: FakeStore())
    monkeypatch.setattr(main, "_resolve_ohlcv_path", lambda *_args, **_kwargs: None)
    client = _client(tmp_path, monkeypatch)

    # 20Y weekly: the limit counts aggregated bars, so 5040 trading days / 5.
    client.get("/api/runs/2026-05-29/ohlcv/AAA?days=5040&interval=w")
    assert seen[-1] == ("w", 1008)

    # Max (days=0) monthly must not truncate to nothing; it takes the cap.
    client.get("/api/runs/2026-05-29/ohlcv/AAA?days=0&interval=m")
    assert seen[-1] == ("m", main._MAX_CHART_BARS)

    # An absurd daily request is clamped rather than served whole.
    client.get("/api/runs/2026-05-29/ohlcv/AAA?days=99999&interval=d")
    assert seen[-1] == ("d", main._MAX_CHART_BARS)

    assert client.get("/api/runs/2026-05-29/ohlcv/AAA?interval=q").status_code == 400


def test_watchlist_add_deduplicates_and_normalizes_tickers(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)

    created = client.post("/api/watchlists", json={"name": "Main"}).json()
    response = client.post(
        f"/api/watchlists/{created['id']}/tickers",
        json={"tickers": [" aapl ", "AAPL", "msft", "", "bad symbol"]},
    )

    assert response.status_code == 200
    assert response.json()["tickers"] == ["AAPL", "MSFT"]


def test_drawing_validation_and_cascade_alert_delete(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)

    invalid = client.post(
        "/api/drawings",
        json={"ticker": "bad symbol", "type": "trendline", "points": []},
    )
    assert invalid.status_code == 400

    drawing = client.post(
        "/api/drawings",
        json={
            "ticker": "aapl",
            "type": "trendline",
            "points": [{"time": "2026-05-01", "price": 100}, {"time": "2026-05-02", "price": 101}],
        },
    ).json()
    alert = client.post(
        "/api/alerts/drawing",
        json={"ticker": "AAPL", "drawing_id": drawing["id"], "operator": "crossing_up", "enabled": True},
    )
    assert alert.status_code == 200

    deleted = client.delete(f"/api/drawings/{drawing['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/alerts").json()["drawing"] == []


def test_etf_detail_falls_back_to_the_cohort(tmp_path, monkeypatch) -> None:
    """Every row in the ETFs tab used to link to a 404.

    ETFs are deliberately kept out of the scan universe, so they are in neither
    candidates nor stages.json — the two places the detail endpoint looked. The
    cohort artifact carries the same stage fields, so it is the third place to
    look rather than a reason the page cannot exist.
    """
    import json as _json
    from types import SimpleNamespace

    cohort = tmp_path / "data" / "etf_stages.json"
    cohort.parent.mkdir(parents=True, exist_ok=True)
    cohort.write_text(
        _json.dumps(
            {
                "rows": [
                    {
                        "ticker": "FLKR",
                        "name": "Franklin FTSE South Korea ETF",
                        "last_close": 56.92,
                        "rs_rating": 99.5,
                        "avg_dollar_volume_50d": 52_213_061.5,
                        "stage": 2,
                        "substage": "2C_extended_advance",
                        "stage_quality_score": 62.0,
                        "mansfield_rs": 1.4,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        main, "_api_settings", lambda: SimpleNamespace(project_root=tmp_path)
    )

    row = main._etf_detail_row("FLKR")
    assert row is not None
    assert row["price"] == 56.92
    assert row["weinstein_stage"] == 2
    assert row["weinstein_substage"] == "2C_extended_advance"
    assert row["sector"] == "ETF"
    # The rating is a percentile among ETFs; the reason has to say so, or a 99
    # here reads as if it meant the same thing as a 99 on the screener.
    assert "ETF" in row["actionability_reason"]

    # A leveraged ETF is not in the cohort by design, and must stay a 404
    # rather than be invented from somewhere else.
    assert main._etf_detail_row("TQQQ") is None


def test_etf_detail_survives_a_missing_cohort(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        main, "_api_settings", lambda: SimpleNamespace(project_root=tmp_path)
    )
    assert main._etf_detail_row("FLKR") is None
