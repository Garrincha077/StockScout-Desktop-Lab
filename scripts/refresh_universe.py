"""Rebuild the universe from NASDAQ Trader files and write it to data/universe/latest.txt."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_scout.cli import app  # noqa: E402

if __name__ == "__main__":
    sys.argv = [sys.argv[0], "universe", "build", "--write"]
    app()
