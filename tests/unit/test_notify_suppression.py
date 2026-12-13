from __future__ import annotations

import pytest

from stock_scout.notifications import telegram as tg


@pytest.fixture(autouse=True)
def _reset_suppression(monkeypatch):
    monkeypatch.delenv(tg.NO_NOTIFY_ENV, raising=False)
    tg.suppress_sends(False)
    yield
    tg.suppress_sends(False)


def _cfg() -> tg.TelegramConfig:
    return tg.TelegramConfig(bot_token="token", chat_id="chat")


def test_suppressed_send_makes_no_http_call(monkeypatch):
    """The guard has to sit below the call sites, not at them: a send path added
    later must be suppressed without anyone remembering to wire it up."""
    def _boom(*a, **k):  # pragma: no cover - reaching this is the failure
        raise AssertionError("send_message reached the network while suppressed")

    monkeypatch.setattr(tg.requests, "post", _boom)
    tg.suppress_sends(True)
    assert tg.send_message(_cfg(), "hello") is False


def test_suppression_returns_false_so_ledgers_do_not_record_delivery():
    """False, not True — the callers' dedupe ledgers key off this return value,
    and a measurement run must not make the real run skip the message."""
    tg.suppress_sends(True)
    assert tg.send_message(_cfg(), "hello") is False
    assert tg.LAST_SEND_ERROR == "Suppressed by --no-notify"


def test_env_var_suppresses_without_the_module_flag(monkeypatch):
    """The API runs the CLI as a subprocess, where a module flag does not
    survive the process boundary but an inherited env var does."""
    monkeypatch.setenv(tg.NO_NOTIFY_ENV, "1")
    assert tg.sends_suppressed() is True

    def _boom(*a, **k):  # pragma: no cover
        raise AssertionError("send_message reached the network while suppressed")

    monkeypatch.setattr(tg.requests, "post", _boom)
    assert tg.send_message(_cfg(), "hello") is False


def test_suppress_sends_sets_and_clears_the_env_var_for_children():
    tg.suppress_sends(True)
    import os

    assert os.environ.get(tg.NO_NOTIFY_ENV) == "1"
    tg.suppress_sends(False)
    assert tg.NO_NOTIFY_ENV not in os.environ
    assert tg.sends_suppressed() is False


def test_not_suppressed_by_default(monkeypatch):
    """The nightly must keep sending — the switch is opt-in only."""
    calls: list[str] = []

    class _Resp:
        status_code = 200
        text = "ok"

    monkeypatch.setattr(tg.requests, "post", lambda *a, **k: (calls.append("sent"), _Resp())[1])
    assert tg.send_message(_cfg(), "hello") is True
    assert calls == ["sent"]
