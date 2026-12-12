"""Part F (fix/media-previous): `oculiz media previous|prev|back` in both shells, and the instant phrases "play the
previous song", "previous track", "go back a song" (Files, the rules fast path, no model call). Windows sends
WM_APPCOMMAND 12 (APPCOMMAND_MEDIA_PREVIOUSTRACK) to the front window; macOS tells the first running player, Spotify
then Music, through platform/proc.py. The OS is faked here: nothing real is told anything."""

from __future__ import annotations

import pytest

from backend.companion import router
from backend.companion.platform import media
from backend.companion.terminal import rules as files_rules
from backend.companion.terminal.parse import parse

def _real_media():
    """A fresh copy of platform/media.py: tests/conftest.py replaces media._media in every test so nothing real is told
    anything; here the real function runs, with only the OS layer (ctypes, osascript through recipes._osa) faked."""
    import importlib.util

    spec = importlib.util.find_spec("backend.companion.platform.media")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PHRASES = ["play the previous song", "previous track", "go back a song", "previous song please", "play the last song again"]


@pytest.mark.parametrize("dialect", ["bash", "powershell"])
@pytest.mark.parametrize("word", ["previous", "prev", "back"])
def test_the_verb_in_both_shells(dialect, word):
    rnd = parse(f"```{dialect}\noculiz media {word}\n```", home="/Users/demo", win=dialect == "powershell", log=False)
    assert [c.verb for c in rnd.commands] == ["media_previous"]


@pytest.mark.parametrize("text", PHRASES)
def test_the_phrases_go_to_files_and_the_rules_answer_them(text):
    assert router.route(router.Request(text=text)).profile == "files"
    for win, tag in ((False, "bash"), (True, "powershell")):
        r = files_rules.answer(text, "/Users/demo", win)
        assert r is not None and r.lines == [f"```{tag}\noculiz media previous\n```"], (text, win)


def test_windows_sends_app_command_12_to_the_front_window(monkeypatch):
    sent = []

    class U32:
        def GetForegroundWindow(self):
            return 4242

        def SendMessageTimeoutW(self, hwnd, msg, wparam, lparam, flags, timeout, result):
            sent.append((hwnd, msg, lparam >> 16))
            return 1

    import ctypes

    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": U32()})(), raising=False)
    assert _real_media().media("previous", "win") == {"op": "none", "told": True}
    assert sent == [(4242, 0x0319, 12)]


@pytest.mark.parametrize("running, told", [("Spotify", True), ("Music", True), ("", False)])
def test_macos_tells_spotify_then_music(monkeypatch, running, told):
    from backend.companion.platform import recipes

    scripts = []

    def osa(script):
        scripts.append(script)
        return "ok" if running else "closed"

    monkeypatch.setattr(recipes, "_osa", osa)
    assert _real_media().media("previous", "mac")["told"] is told
    s = scripts[0]
    assert s.index('application "Spotify"') < s.index('application "Music"') and s.count("previous track") == 2


def test_the_fact_line():
    from backend.companion.terminal.pack import verb

    v = verb("media_previous")
    assert v.fact[""] == "Back to the previous track." and "closed" in v.fact
