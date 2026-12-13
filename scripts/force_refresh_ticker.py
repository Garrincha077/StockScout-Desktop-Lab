"""Force-refresh cache for a single ticker (e.g. after a split or data correction)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_scout.cli import app  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/force_refresh_ticker.py TICKER [PROVIDER]")
        raise SystemExit(2)
    ticker = sys.argv[1]
    provider = sys.argv[2] if len(sys.argv) > 2 else None
    new_argv = [sys.argv[0], "cache", "refresh", "--ticker", ticker]
    if provider:
        new_argv += ["--provider", provider]
    sys.argv = new_argv
    app()
