"""Check installability assets on the exact staged build before promotion."""
from __future__ import annotations

import json
import struct
from urllib.request import Request

from scripts.verify_mobile_publication import open_request, fetch_page


def read_asset(url, content_type, headers=None):
    request = Request(url, headers={"Cache-Control": "no-cache", **(headers or {})})
    with open_request(request, headers) as response:
        assert response.status == 200 and content_type in response.headers.get("Content-Type", ""), "Invalid PWA asset response"
        payload = response.read(1024 * 1024 + 1)
        assert len(payload) <= 1024 * 1024, "PWA asset exceeds size limit"
        return payload


def verify_pwa(url, headers=None, read=read_asset, page=fetch_page):
    url = url.rstrip("/")
    manifest = json.loads(read(url + "/manifest.webmanifest", "application/manifest+json", headers))
    assert manifest.get("name") == "StockScout" and manifest.get("short_name") == "StockScout"
    assert manifest.get("id") == manifest.get("start_url") == manifest.get("scope") == "/", "PWA launch identity changed"
    assert manifest.get("display") == "standalone" and manifest.get("prefer_related_applications") is False
    for purpose in ("any", "maskable"):
        for pixels in (192, 512):
            icon = next((row for row in manifest.get("icons", []) if row.get("purpose") == purpose and row.get("sizes") == f"{pixels}x{pixels}"), None)
            assert icon and icon.get("type") == "image/png", "Required Android icon missing"
            # A protected preview's bypass header must never be sent off origin.
            path = icon["src"]
            assert path.startswith("/icons/") and ".." not in path and "?" not in path and "#" not in path, "Invalid icon path"
            png = read(url + path, "image/png", headers)
            assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) >= 24, "Invalid icon PNG"
            assert struct.unpack(">II", png[16:24]) == (pixels, pixels), "Android icon dimensions differ"
    page(url + "/install", headers)
    return {"status": "verified", "icons": 4, "startUrl": "/", "display": "standalone"}
