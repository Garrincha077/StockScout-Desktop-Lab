"""What a killed refresh leaves behind, and how the store gets over it.

On 2026-07-30 `marketdata refresh` hit its 1080s timeout and the nightly script
killed the process tree. Two seconds later `marketdata verify` opened the store
and got:

    IO Error: Failure while replaying WAL file "...market.duckdb.wal":
    Could not write file "...market.duckdb" (error in WriteFile): Access is
    denied.

The open had a 30-second budget and spent none of it. `_connect_with_retry`
only treated two substrings as worth waiting out, and that message matched
neither, so a transient contention error was classified as a broken store and
raised on the first attempt. The traceback recorded it exactly: deadline
1419.45, locked False.

That failure took `verify` down, and then `record-night` - which reads the store
too - so the night left no trace at all.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import types

import pytest

from stock_scout.data.market_store import MarketDataStore

REAL_ERROR = (
    'IO Error: Failure while replaying WAL file "C:\\x\\market.duckdb.wal": '
    'Could not write file "C:\\x\\market.duckdb" (error in WriteFile): '
    "Access is denied."
)


class _FakeDuck:
    """Fails the first `fail_for` connects, then succeeds."""

    def __init__(self, fail_for: int, message: str):
        self.attempts = 0
        self._fail_for = fail_for
        self._message = message

    def connect(self, path, read_only=False):
        self.attempts += 1
        if self.attempts <= self._fail_for:
            raise OSError(self._message)
        return "CONN"


def _store_with(duck: _FakeDuck) -> MarketDataStore:
    store = MarketDataStore.__new__(MarketDataStore)
    store.path = types.SimpleNamespace()
    store.read_only = True
    store._duckdb = duck
    return store


def test_the_wal_replay_failure_is_waited_out_not_raised():
    duck = _FakeDuck(fail_for=2, message=REAL_ERROR)
    store = _store_with(duck)

    assert store._connect_with_retry(lock_timeout_seconds=10.0) == "CONN"
    assert duck.attempts == 3


def test_a_lock_held_by_another_process_is_still_waited_out():
    duck = _FakeDuck(fail_for=1, message="Cannot open file: being used by another process")
    store = _store_with(duck)

    assert store._connect_with_retry(lock_timeout_seconds=10.0) == "CONN"


def test_a_genuinely_broken_store_still_fails_immediately():
    # The point of widening the classifier is to wait out contention, not to
    # sit on a real defect for the whole budget and then report it late.
    duck = _FakeDuck(fail_for=99, message="Catalog Error: table 'ohlcv' does not exist")
    store = _store_with(duck)

    with pytest.raises(RuntimeError, match="Could not open market-data store"):
        store._connect_with_retry(lock_timeout_seconds=10.0)
    assert duck.attempts == 1


def test_contention_that_never_clears_still_gives_up():
    duck = _FakeDuck(fail_for=99, message=REAL_ERROR)
    store = _store_with(duck)

    with pytest.raises(RuntimeError, match="read-only"):
        store._connect_with_retry(lock_timeout_seconds=2.0)
    assert duck.attempts >= 2


# --- the real thing, on a real file ------------------------------------------


def _kill_mid_write(path) -> None:
    """Leave a WAL behind the way a killed refresh does: die without closing."""
    script = textwrap.dedent(
        """
        import duckdb, os, sys
        con = duckdb.connect(sys.argv[1])
        con.execute("CREATE TABLE t AS SELECT range AS i FROM range(50000)")
        con.execute("CHECKPOINT")
        con.execute("INSERT INTO t SELECT range FROM range(100000)")
        os.kill(os.getpid(), 9)
        """
    )
    subprocess.run([sys.executable, "-c", script, str(path)], check=False, capture_output=True)


def test_checkpoint_folds_in_a_wal_left_by_a_killed_process(tmp_path):
    db = tmp_path / "market.duckdb"
    _kill_mid_write(db)
    wal = tmp_path / "market.duckdb.wal"
    if not wal.exists():  # pragma: no cover - platform-dependent
        pytest.skip("the killed writer left no WAL on this platform")

    store = MarketDataStore(db, read_only=False, lock_timeout_seconds=30.0)
    try:
        assert store._conn.execute("SELECT count(*) FROM t").fetchone()[0] == 150000
        store.checkpoint()
    finally:
        store.close()

    assert not wal.exists() or wal.stat().st_size == 0


def test_checkpoint_refuses_on_a_read_only_store(tmp_path):
    db = tmp_path / "market.duckdb"
    MarketDataStore(db, read_only=False).close()

    store = MarketDataStore(db, read_only=True)
    try:
        with pytest.raises(RuntimeError, match="read-write"):
            store.checkpoint()
    finally:
        store.close()


@pytest.mark.skipif(os.name != "nt", reason="the incident is Windows handle behaviour")
def test_a_reader_can_still_open_a_store_that_has_a_wal(tmp_path):
    # Worth pinning down, because it was my first theory and it was wrong: a
    # read-only open replays a WAL perfectly well. The 2026-07-30 failure was
    # contention over the file, not an inability to replay - which is why the
    # fix is to wait, not to avoid read-only opens.
    db = tmp_path / "market.duckdb"
    _kill_mid_write(db)
    if not (tmp_path / "market.duckdb.wal").exists():  # pragma: no cover
        pytest.skip("the killed writer left no WAL on this platform")

    store = MarketDataStore(db, read_only=True, lock_timeout_seconds=30.0)
    try:
        assert store._conn.execute("SELECT count(*) FROM t").fetchone()[0] == 150000
    finally:
        store.close()
