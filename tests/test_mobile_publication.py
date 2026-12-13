import pytest
import gzip
import json
import threading
from urllib.error import HTTPError
from http.server import BaseHTTPRequestHandler, HTTPServer

from scripts.verify_mobile_publication import fetch_json, fetch_page, verify


def responses(commit="new", session="2026-10-09", hy=None):
    values = {
        "health": {"ok": True, "readOnly": True, "sourcePartial": False, "releaseEligible": True,
                   "sourceSession": session, "buildCommit": commit, "snapshotId": "unique"},
        "stats": {"regime": {"stress": {"hy_spread": hy}}},
        "candidates": [{"ticker": "ABC"}], "candidate/ABC": {"row": {"ticker": "ABC"}},
        "ohlcv/SPY?interval=w&days=0": [{"time": "2026-10-09"}],
    }
    return lambda url: next(value for key, value in values.items() if url.endswith("/" + key))


MANIFEST = {"marketDataDate": "2026-10-09", "latestRun": "2026-10-09", "snapshotId": "unique",
            "runs": [{"candidates_count": 1}]}


def test_verifies_exact_code_snapshot_session_and_readable_chart():
    assert verify("https://example.test", MANIFEST, "new", responses())["status"] == "verified"


def test_versioned_publication_verifies_the_real_encoded_screens():
    paths = []
    manifest = {**MANIFEST, "latestRun": "2026-10-09 (1)"}
    verify("https://example.test", manifest, "new", responses(), page_get=paths.append)
    assert paths == ["https://example.test/runs/2026-10-09%20%281%29",
                     "https://example.test/runs/2026-10-09%20%281%29/swing-trade"]


def test_page_verification_rejects_a_redirect_loop_even_when_api_is_healthy():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(307)
            self.send_header("Location", "/runs/2026-10-09%20%281%29")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with pytest.raises(Exception):
            fetch_page(f"http://127.0.0.1:{server.server_port}/runs/2026-10-09%20%281%29")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


@pytest.mark.parametrize("overrides", [{"commit": "old"}, {"session": "2026-10-08"}, {"hy": 3.45}])
def test_rejects_old_code_old_data_and_public_private_observation(overrides):
    with pytest.raises(AssertionError):
        verify("https://example.test", MANIFEST, "new", responses(**overrides))


def test_public_transport_decodes_the_hosted_api_gzip_response():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(gzip.compress(json.dumps({"rows": ["ABC"] * 1000}).encode()))

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        assert len(fetch_json(f"http://127.0.0.1:{server.server_port}/api/candidates")["rows"]) == 1000
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_automation_bypass_cannot_follow_a_redirect_to_another_origin():
    forwarded = []

    class Destination(BaseHTTPRequestHandler):
        def do_GET(self):
            forwarded.append(self.headers.get("x-vercel-protection-bypass"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    destination = HTTPServer(("127.0.0.1", 0), Destination)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{destination.server_port}/foreign")
            self.end_headers()

        def log_message(self, *_args):
            pass

    origin = HTTPServer(("127.0.0.1", 0), Redirect)
    workers = [threading.Thread(target=server.serve_forever, daemon=True) for server in (origin, destination)]
    for worker in workers:
        worker.start()
    try:
        with pytest.raises(HTTPError) as error:
            fetch_json(f"http://127.0.0.1:{origin.server_port}/api/health", headers={"x-vercel-protection-bypass": "test-only-value"})
        assert error.value.code == 302 and forwarded == []
    finally:
        for server, worker in zip((origin, destination), workers):
            server.shutdown()
            server.server_close()
            worker.join()


def test_public_verification_reads_swing_only_detail_and_its_fresh_chart():
    row = {"ticker": "SWING", "asOf": "2026-10-09", "quality": {"status": "fresh"}}
    swing = {"schemaVersion": "stockscout-swing/v1", "sessionDate": "2026-10-09",
             "coverage": {"fresh": 1}, "rows": [row]}
    manifest = {**MANIFEST, "swingSchemaVersion": "stockscout-swing/v1", "swingFreshCount": 1}
    base = responses()
    values = {"swing": swing, "candidate/SWING": {"row": {"ticker": "SWING", "actionability": "swing_only",
              "score": None, "trade_plan": None}, "swing_context": row},
              "ohlcv/SWING?interval=d&days=0": [{"time": "2026-10-09"}]}

    def get(url):
        for key, value in values.items():
            if url.endswith("/" + key):
                return value
        return base(url)

    assert verify("https://example.test", manifest, "new", get)["swingFresh"] == 1
    values["candidate/SWING"]["row"]["score"] = 0
    with pytest.raises(AssertionError):
        verify("https://example.test", manifest, "new", get)


def test_stage_breadth_must_match_published_scan_before_promotion():
    manifest = {**MANIFEST, "stageBreadthVersion": 1}
    market = {"date": manifest["marketDataDate"], "runId": manifest["latestRun"],
              "counts": {"1": 0, "2": 1, "3": 0, "4": 0}}
    sector = {"counts": dict(market["counts"])}
    breadth = {"available": True, "market": market, "history": [market], "sectors": [sector]}
    original = responses()

    def get(url):
        if url.endswith("/stage-breadth"):
            return breadth
        if url.endswith("/stats"):
            return {"stage_counts": {"stage_2": 1}}
        return original(url)

    paths = []
    verify("https://example.test", manifest, "new", get, page_get=paths.append)
    assert paths[-1].endswith("/stages")
    sector["counts"]["2"] = 0
    with pytest.raises(AssertionError):
        verify("https://example.test", manifest, "new", get)
