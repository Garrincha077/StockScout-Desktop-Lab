"""Thin entry point to the smoke command.

Usage:
    python scripts/smoke_test.py
    python scripts/smoke_test.py --no-ai
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_scout.cli import app  # noqa: E402

if __name__ == "__main__":
    # Run as `scout smoke ...`
    sys.argv.insert(1, "smoke")
    app()
