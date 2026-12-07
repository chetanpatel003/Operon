"""PortAudio must never restart under an open stream (the 5 December crash)."""

import sys
import types

import pytest

from backend.voice import pa


class FakeStream:
    def __init__(self, fail_start=False):
        self.fail_start = fail_start
        self.closed = False

    def start(self):
        if self.fail_start:
            raise RuntimeError("device unavailable")

    def stop(self):
        pass

    abort = stop

    def close(self):
        self.closed = True


@pytest.fixture
def restarts(monkeypatch):
    calls = []
    fake = types.SimpleNamespace(_terminate=lambda: calls.append("terminate"),
                                 _initialize=lambda: calls.append("initialize"))
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(pa, "_open", 0)
    return calls


def test_no_restart_while_speech_is_playing(restarts):
    speaker = pa.open_stream(FakeStream)
    assert pa.restart() is False
    assert restarts == []
    pa.close_stream(speaker)
    assert pa.restart() is True
    assert restarts == ["terminate", "initialize"]


def test_a_stream_that_fails_to_start_does_not_block_later_restarts(restarts):
    bad = FakeStream(fail_start=True)
    with pytest.raises(RuntimeError):
        pa.open_stream(lambda: bad)
    assert bad.closed
    assert pa.restart() is True


def test_every_open_stream_counts(restarts):
    with pa.stream(FakeStream):
        with pa.held():
            assert pa.restart() is False
        assert pa.restart() is False
    assert pa.restart() is True


def test_nothing_else_restarts_the_library():
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1] / "backend"
    offenders = [p.name for p in backend.rglob("*.py")
                 if p.name != "pa.py" and "sd._terminate(" in p.read_text(encoding="utf-8")]
    assert offenders == []
