"""Confirm the stable public URL serves the exact new code and completed scan."""
from __future__ import annotations

import argparse
import gzip
import io
import json
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_request(request, headers=None):
    if headers:
        return build_opener(NoRedirect).open(request, timeout=25)
    return urlopen(request, timeout=25)


def fetch_json(url: str, headers=None):
    request = Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache", "User-Agent": "StockScout-public-verification/1", **(headers or {})})
    with open_request(request, headers) as response:
        if "application/json" not in response.headers.get("Content-Type", ""):
            raise ValueError("Public API returned a non-JSON page")
        payload = response.read(12 * 1024 * 1024 + 1)
        if len(payload) > 12 * 1024 * 1024:
            raise ValueError("Public API response exceeds size bound")
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
                payload = compressed.read(12 * 1024 * 1024 + 1)
            if len(payload) > 12 * 1024 * 1024:
                raise ValueError("Expanded public API response exceeds size bound")
        return json.loads(payload)


def fetch_page(url: str, headers=None) -> None:
    """Follow the actual run URL: a healthy API cannot prove routing works."""
    request = Request(url, headers={"Accept": "text/html", "Cache-Control": "no-cache", "User-Agent": "StockScout-public-verification/1", **(headers or {})})
    with open_request(request, headers) as response:
        assert response.status == 200 and "text/html" in response.headers.get("Content-Type", ""), "Published screen did not return HTML"
        payload = response.read(2 * 1024 * 1024 + 1)
        assert len(payload) <= 2 * 1024 * 1024, "Published screen exceeds size bound"
        assert b"Application error:" not in payload and b"<html" in payload.lower(), "Published screen returned an application error"


def verify(url: str, manifest: dict, build_commit: str, get=fetch_json, page_get=None) -> dict:
    url = url.rstrip("/")
    health = get(f"{url}/api/health")
    expected_date = manifest["marketDataDate"]
    assert health.get("ok") is True and health.get("readOnly") is True
    assert health.get("sourcePartial") is False and health.get("releaseEligible") is True
    assert health.get("sourceSession") == expected_date, "Stable URL still serves an older market session"
    assert health.get("buildCommit") == build_commit, "Stable URL has not switched to the new application build"
    assert health.get("snapshotId") == manifest["snapshotId"], "Stable URL serves a different snapshot"
    if manifest.get("releasePolicy"):
        assert health.get("releasePolicy") == manifest["releasePolicy"], "Release policy is missing or different"
    if manifest.get("workflowStatus"):
        assert health.get("workflowStatus") == manifest["workflowStatus"], "Module statuses differ from the validated package"
    run = quote(manifest["latestRun"], safe="")
    if page_get:
        page_get(f"{url}/runs/{run}")
        page_get(f"{url}/runs/{run}/swing-trade")
    stats = get(f"{url}/api/runs/{run}/stats")
    if manifest.get("stageBreadthVersion") == 1:
        if page_get:
            page_get(f"{url}/runs/{run}/stages")
        breadth = get(f"{url}/api/runs/{run}/stage-breadth")
        assert breadth.get("available") is True, "Published stage overview is missing"
        market = breadth["market"]
        assert market["runId"] == manifest["latestRun"] and market["date"] == expected_date
        assert breadth["history"][-1] == market
        for stage in ("1", "2", "3", "4"):
            count = market["counts"][stage]
            assert count == stats["stage_counts"].get(f"stage_{stage}", 0)
            assert count == sum(row["counts"][stage] for row in breadth["sectors"])
    if manifest.get("stageMethodsVersion") == 1:
        paired = get(f"{url}/api/runs/{run}/stage-comparison")
        assert paired.get("available") is True
        rows = paired["rows"]
        for method in ("ma1040", "blend"):
            alternate = get(f"{url}/api/runs/{run}/stage-breadth?method={method}")
            assert alternate["available"] and alternate["market"]["total"] == len(rows)
            assert alternate["history"][-1] == alternate["market"]
            for stage in range(1, 5):
                simple = sum(row["stage"] == stage for row in rows)
                original = sum(row["stockScoutStage"] == stage for row in rows)
                expected = simple if method == "ma1040" else (simple + original) / 2
                assert alternate["market"]["counts"][str(stage)] == expected
                assert sum(s["counts"][str(stage)] for s in alternate["sectors"]) == expected
    stress = stats.get("regime", {}).get("stress", {})
    assert stress.get("hy_spread") is None, "Raw private HY entered public stats"
    assert stress.get("components", {}).get("hy_spread", {}).get("value") is None
    candidates = get(f"{url}/api/runs/{run}/candidates")
    assert candidates and len(candidates) == manifest["runs"][0]["candidates_count"]
    ticker = quote(candidates[0]["ticker"], safe="")
    detail = get(f"{url}/api/runs/{run}/candidate/{ticker}")
    assert detail["row"]["ticker"] == candidates[0]["ticker"]
    bars = get(f"{url}/api/runs/{run}/ohlcv/SPY?interval=w&days=0")
    assert bars and bars[-1]["time"] == expected_date, "SPY chart did not reach the completed session"
    assert all(row["time"] <= expected_date for row in bars)
    swing_fresh = None
    if manifest.get("swingSchemaVersion"):
        swing = get(f"{url}/api/runs/{run}/swing")
        assert swing["schemaVersion"] == manifest["swingSchemaVersion"] and swing["sessionDate"] == expected_date
        fresh = [row for row in swing["rows"] if row.get("quality", {}).get("status") == "fresh"]
        assert all(row["asOf"] == expected_date for row in fresh), "Swing freshness does not match the published session"
        swing_fresh = len(fresh)
        assert swing["coverage"]["fresh"] == swing_fresh == manifest["swingFreshCount"]
        candidate_names = {row["ticker"] for row in candidates}
        research = next((row for row in fresh if row["ticker"] not in candidate_names), fresh[0] if fresh else None)
        if research:
            research_ticker = quote(research["ticker"], safe="")
            research_detail = get(f"{url}/api/runs/{run}/candidate/{research_ticker}")
            assert research_detail["row"]["ticker"] == research["ticker"] and research_detail.get("swing_context") == research
            if research_detail["row"]["actionability"] == "swing_only":
                assert research_detail["row"]["score"] is None and research_detail["row"].get("trade_plan") is None
                research_bars = get(f"{url}/api/runs/{run}/ohlcv/{research_ticker}?interval=d&days=0")
                assert research_bars and research_bars[-1]["time"] == expected_date
                assert all(row["time"] <= expected_date for row in research_bars)
    return {"status": "verified", "session": expected_date, "buildCommit": build_commit,
            "snapshotId": manifest["snapshotId"], "candidates": len(candidates), "swingFresh": swing_fresh, "url": url}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--build-commit", required=True)
    parser.add_argument("--timeout", type=float, default=900)
    parser.add_argument("--poll", type=float, default=20)
    parser.add_argument("--status-file", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    deadline = time.monotonic() + args.timeout
    last_error = None
    while True:
        try:
            result = verify(args.url, manifest, args.build_commit, page_get=fetch_page)
            print(json.dumps(result), flush=True)
            if args.status_file:
                args.status_file.parent.mkdir(parents=True, exist_ok=True)
                args.status_file.write_text(json.dumps(result), encoding="utf-8")
            return
        except Exception as error:
            last_error = str(error) if isinstance(error, (AssertionError, ValueError)) else type(error).__name__
        if time.monotonic() >= deadline:
            result = {"status": "failed", "reason": last_error, "session": manifest["marketDataDate"]}
            if args.status_file:
                args.status_file.parent.mkdir(parents=True, exist_ok=True)
                args.status_file.write_text(json.dumps(result), encoding="utf-8")
            raise SystemExit(f"Public publication verification failed: {last_error}")
        print(f"Waiting for verified public deployment: {last_error}", flush=True)
        time.sleep(min(max(1, args.poll), 30, max(0, deadline - time.monotonic())))


if __name__ == "__main__":
    main()
