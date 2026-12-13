import json
import struct
from pathlib import Path

import pytest

from scripts.verify_mobile_pwa import verify_pwa


def fixture():
    icons = [{"src": f"/icons/test-{purpose}-{size}.png", "purpose": purpose, "sizes": f"{size}x{size}", "type": "image/png"}
             for purpose in ("any", "maskable") for size in (192, 512)]
    manifest = {"name": "StockScout", "short_name": "StockScout", "id": "/", "start_url": "/", "scope": "/",
                "display": "standalone", "prefer_related_applications": False, "icons": icons}
    calls = []

    def read(url, content_type, headers):
        calls.append((url, headers))
        if url.endswith("manifest.webmanifest"):
            return json.dumps(manifest).encode()
        size = int(url.rsplit("-", 1)[1].split(".")[0])
        return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", size, size)

    return manifest, calls, read


def test_protected_build_checks_real_manifest_and_all_android_icons():
    manifest, calls, read = fixture()
    pages = []
    headers = {"x-vercel-protection-bypass": "test"}
    assert verify_pwa("https://preview.vercel.app", headers, read, lambda *args: pages.append(args))["icons"] == 4
    assert len(calls) == 5 and all(call[1] == headers for call in calls)
    assert pages == [("https://preview.vercel.app/install", headers)]


@pytest.mark.parametrize("field,value", [("start_url", "/runs/old"), ("display", "browser"), ("icons", [])])
def test_rejects_broken_install_identity_or_missing_android_icons(field, value):
    manifest, calls, read = fixture()
    manifest[field] = value
    with pytest.raises(AssertionError):
        verify_pwa("https://preview.vercel.app", read=read)


def test_bypass_is_never_sent_to_an_external_icon():
    manifest, calls, read = fixture()
    manifest["icons"][0]["src"] = "https://other.example/icon.png"
    with pytest.raises(AssertionError):
        verify_pwa("https://preview.vercel.app", read=read)
    assert len(calls) == 1


def test_real_maskable_icon_files_have_expected_size():
    # Asset dimensions are checked without adding an image library to recovery jobs.
    root = Path(__file__).resolve().parents[1] / "web/public/icons"
    for size in (192, 512):
        png = (root / f"stockscout-v2-maskable-{size}.png").read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", png[16:24]) == (size, size)
