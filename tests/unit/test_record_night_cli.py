"""`record-night` must survive the failure it exists to record.

On 2026-07-30 a killed `marketdata refresh` left an unreplayable WAL. The
nightly script did the right thing at every step - it caught the failure, sent
the Telegram alert, and called `record-night` from its `finally` block - and the
record still never got written, because `--as-of-from-store` opened the very
store that was broken and let the error escape.

The ledger's own module docstring says a JSON-lines file was chosen precisely so
that "the most interesting night to record is the one where the store could not
be opened". These tests hold the CLI to that.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from stock_scout import cli
from stock_scout.reporting.nightly_log import log_path, read_nights


@pytest.fixture()
def fake_settings(tmp_path, monkeypatch):
    settings = SimpleNamespace(project_root=tmp_path)
    monkeypatch.setattr(cli, "_bootstrap", lambda config_path=None: settings)
    return settings


def _record(**kw):
    defaults = dict(
        status="failed",
        duration_seconds=1158.7,
        as_of=None,
        started_at="2026-07-30T20:27:14Z",
        failing_step="marketdata verify",
        verify_ok=None,
        promoted_run_id="latest",
        manual_intervention=False,
        rehearsal=False,
        as_of_from_store=True,
        note=None,
        config=None,
    )
    defaults.update(kw)
    return cli.report_record_night(**defaults)


def _break_the_store(monkeypatch, message="IO Error: Failure while replaying WAL file"):
    import stock_scout.data.market_store as ms

    def _boom(*_a, **_kw):
        raise RuntimeError(message)

    monkeypatch.setattr(ms.MarketDataStore, "from_settings", staticmethod(_boom))


def test_a_broken_store_still_leaves_a_record(fake_settings, monkeypatch):
    _break_the_store(monkeypatch)

    _record()

    nights = read_nights(fake_settings.project_root)
    assert len(nights) == 1
    assert nights[0]["status"] == "failed"
    assert nights[0]["failing_step"] == "marketdata verify"


def test_the_calendar_fallback_says_so_in_the_record(fake_settings, monkeypatch):
    _break_the_store(monkeypatch)

    _record()

    note = read_nights(fake_settings.project_root)[0]["note"]
    assert "as_of from calendar" in note
    assert "store unreadable" in note


def test_the_caller_s_note_is_kept_alongside_the_fallback(fake_settings, monkeypatch):
    _break_the_store(monkeypatch)

    _record(note="attended: scheduled=True")

    note = read_nights(fake_settings.project_root)[0]["note"]
    assert "attended: scheduled=True" in note
    assert "store unreadable" in note


def test_the_store_error_stays_on_one_line(fake_settings, monkeypatch):
    # DuckDB's WAL errors embed newlines and two absolute Windows paths. This
    # file is read one JSON object per line, and a torn line is skipped.
    _break_the_store(
        monkeypatch,
        message='IO Error: Failure while replaying WAL file\r\n"C:\\x\\market.duckdb.wal":\n'
        + "Could not write file " * 40,
    )

    _record()

    raw = log_path(fake_settings.project_root).read_text(encoding="utf-8").strip()
    assert len(raw.splitlines()) == 1
    assert json.loads(raw)["note"].endswith("…")


def test_a_readable_store_still_decides_the_session(fake_settings, monkeypatch):
    # The fallback must not quietly become the normal path: when the store can
    # answer, its answer is the one that counts, and no note is added.
    import datetime as _dt

    import stock_scout.data.market_store as ms

    class _Store:
        def latest_bar_date_overall(self):
            return _dt.date(2026, 7, 29)

        def close(self):
            pass

    monkeypatch.setattr(ms.MarketDataStore, "from_settings", staticmethod(lambda *a, **k: _Store()))

    _record(status="ok")

    night = read_nights(fake_settings.project_root)[0]
    assert night["as_of"] == "2026-07-29"
    assert night["note"] is None
