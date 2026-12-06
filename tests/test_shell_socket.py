"""T2: the Rust shell's socket from the backend side (platform/shell.py).

A fake shell speaks the same protocol as src-tauri/src/shell_socket.rs (its
own Rust tests cover the real one: a wrong token refused, the socket 0600,
key events without a key). Here: the client sends the token and refuses to
go on without the shell's ok, "Do it for me" clicks through the socket and
the trace says so, without the socket the overlay carries it, and watch
events carry nothing typed, whatever the shell sends.

Offline; never touches the real app's socket (conftest points
OCULIZ_SHELL_SOCKET at a file that doesn't exist)."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from backend.companion import act, session
from backend.companion.platform import shell as shell_mod
from backend.companion.platform.base import NoShell
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.recorded import RecordedMacSource
from companion_replay import Replay

TOKEN = "shell-test-token"
unix_only = pytest.mark.skipif(not hasattr(socket, "AF_UNIX") or sys.platform == "win32",
                               reason="Unix socket (macOS shell); Windows uses the pipe test below")


class FakeShell:
    """The shell's side of the protocol, on a Unix socket in a temp folder."""

    def __init__(self, token: str = TOKEN, events: list[dict] | None = None, click_ok: bool = True) -> None:
        self.dir = tempfile.mkdtemp(prefix="oc-")  # short: Unix socket paths are limited to ~104 bytes
        self.path = os.path.join(self.dir, "s.sock")
        self.token, self.events, self.click_ok = token, events or [], click_ok
        self.clicks: list[tuple[float, float]] = []
        self.hellos: list[str] = []
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(self.path)
        os.chmod(self.path, 0o600)
        self.srv.listen(8)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c: socket.socket) -> None:
        f = c.makefile("rwb", buffering=0)

        def send(obj):
            f.write((json.dumps(obj) + "\n").encode())

        try:
            hello = json.loads(f.readline() or b"{}")
            self.hellos.append(hello.get("token", ""))
            if hello.get("token") != self.token:
                send({"ok": False, "error": "token"})
                return
            send({"ok": True})
            for raw in f:
                req = json.loads(raw)
                if req["op"] == "ping":
                    send({"id": req["id"], "ok": True})
                elif req["op"] == "click":
                    self.clicks.append((req["x"], req["y"]))
                    send({"id": req["id"], "ok": self.click_ok})
                elif req["op"] == "watch":
                    send({"id": req["id"], "ok": True})
                    for ev in self.events:
                        send(ev)
                    time.sleep(0.5)
                    return
        except (OSError, ValueError):
            pass
        finally:
            c.close()

    def close(self) -> None:
        self.srv.close()
        Path(self.path).unlink(missing_ok=True)


@pytest.fixture
def fake_shell():
    shells = []

    def make(**kw):
        s = FakeShell(**kw)
        shells.append(s)
        return s

    yield make
    for s in shells:
        s.close()


@unix_only
def test_the_client_sends_the_token_and_the_shell_clicks(fake_shell):
    sh = fake_shell()
    c = shell_mod.ShellClient(sh.path, TOKEN)
    assert c.available()
    assert c.input("click", x=10.4, y=20) is True
    assert sh.clicks == [(10.4, 20.0)] and set(sh.hellos) == {TOKEN}


@unix_only
def test_a_refused_token_sends_nothing(fake_shell):
    sh = fake_shell()
    c = shell_mod.ShellClient(sh.path, "wrong")
    assert not c.available()
    with pytest.raises(NoShell):
        c.input("click", x=1, y=2)
    assert sh.clicks == []  # the shell never got the click


def test_no_socket_is_no_shell(tmp_path):
    with pytest.raises(NoShell):
        shell_mod.ShellClient(str(tmp_path / "missing.sock"), TOKEN).input("click", x=1, y=2)


def test_watch_events_carry_nothing_typed():
    typed = {"event": "key_pressed", "key": "a", "char": "a", "chars": "secret", "code": 0, "text": "hunter2",
             "mods": ["cmd", "bogus", "shift"]}
    assert shell_mod.clean_event(typed) == {"kind": "key_pressed", "mods": ["shift", "cmd"]}
    click = {"event": "click", "x": 5, "y": 6, "button": 2, "mods": [], "title": "Inbox — secret"}
    assert shell_mod.clean_event(click) == {"kind": "click", "x": 5, "y": 6, "button": 2, "mods": []}
    assert shell_mod.clean_event({"event": "focus_changed", "pid": 42, "app": "x"}) == {"kind": "focus_changed", "pid": 42}
    assert shell_mod.clean_event({"event": "text_typed", "text": "hi"}) is None
    assert shell_mod.clean_event("a") is None


@unix_only
def test_platform_watch_takes_input_and_focus_from_the_shell(fake_shell, monkeypatch, tmp_path):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)
    sh = fake_shell(events=[{"event": "key_pressed", "char": "p", "mods": []},
                            {"event": "click", "x": 3, "y": 4, "button": 0, "mods": ["alt"]},
                            {"event": "focus_changed", "pid": 7}])
    plat = MacPlatform(RecordedMacSource(Replay.fixture("finder")))
    plat.shell = shell_mod.ShellClient(sh.path, TOKEN)
    got: list[dict] = []
    stop = plat.watch(["key_pressed", "click", "focus_changed"], got.append)
    for _ in range(50):
        if len(got) >= 3:
            break
        time.sleep(0.02)
    stop()
    assert got == [{"kind": "key_pressed", "mods": []}, {"kind": "click", "x": 3, "y": 4, "button": 0, "mods": ["alt"]},
                   {"kind": "focus_changed", "pid": 7}]
    assert not any({"char", "key", "chars", "code", "text"} & set(e) for e in got)


def test_platform_input_without_a_shell_raises_no_shell():
    plat = MacPlatform(RecordedMacSource({"monitor": {"x": 0, "y": 0, "w": 100, "h": 100}, "windows": []}))
    assert plat.shell is None  # a recorded source never reaches a real socket
    with pytest.raises(NoShell):
        plat.input("click", x=1, y=2)


# -- "Do it for me" through the socket, and the overlay fallback ----------------------------
@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _walk(replay, snap):
    from test_companion_act import NEXT, _start_walkthrough

    _start_walkthrough(replay, snap)
    return NEXT


@unix_only
def test_do_it_for_me_clicks_through_the_shell_socket(replay, monkeypatch, fake_shell):
    snap = replay.fixture("browser-form")
    nxt = _walk(replay, snap)
    sh = fake_shell()
    client = shell_mod.ShellClient(sh.path, TOKEN)
    monkeypatch.setattr(session.CompanionHost, "input", lambda self, kind, **a: client.input(kind, **a))
    asked = []
    monkeypatch.setattr(act.INPUTS, "open", lambda: asked.append(1) or (_ for _ in ()).throw(AssertionError("overlay")))
    r = replay.run(snap, None, nxt, continue_guide=True, do_it=True)
    click = next(x for x in r.trace["steps"] if x["cmd"] == "click")
    assert click["result"] == "ok" and click["path"] == "socket"
    assert len(sh.clicks) == 1 and asked == []  # the shell clicked once; the overlay was never asked
    assert not any(e.get("type") == "input" for e in r.events)


@unix_only
def test_a_click_the_shell_failed_is_not_retried_by_the_overlay(replay, monkeypatch, fake_shell):
    snap = replay.fixture("browser-form")
    nxt = _walk(replay, snap)
    sh = fake_shell(click_ok=False)
    client = shell_mod.ShellClient(sh.path, TOKEN)
    monkeypatch.setattr(session.CompanionHost, "input", lambda self, kind, **a: client.input(kind, **a))
    r = replay.run(snap, None, nxt, continue_guide=True, do_it=True)
    click = next(x for x in r.trace["steps"] if x["cmd"] == "click")
    assert click["result"] == "failed" and click["path"] == "socket"
    assert len(sh.clicks) == 1 and not any(e.get("type") == "input" for e in r.events)


def test_without_the_socket_the_overlay_carries_the_click(replay, monkeypatch):
    from test_companion_act import Overlay

    snap = replay.fixture("browser-form")
    nxt = _walk(replay, snap)
    overlay = Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, nxt, continue_guide=True, do_it=True)
    click = next(x for x in r.trace["steps"] if x["cmd"] == "click")
    assert click["result"] == "ok" and click["path"] == "overlay" and len(overlay.asked) == 1


# -- Windows: the client on a named pipe -----------------------------------------------------
@pytest.mark.skipif(sys.platform != "win32", reason="named pipes are Windows")
def test_the_client_talks_to_a_named_pipe():
    import _winapi

    name = rf"\\.\pipe\oculiz-test-{os.getpid()}"
    h = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, getattr(_winapi, "PIPE_TYPE_BYTE", 0) | _winapi.PIPE_WAIT,
                                1, 4096, 4096, 0, _winapi.NULL)
    clicks = []

    def serve():
        _winapi.ConnectNamedPipe(h, False)
        buf = b""

        def line():
            nonlocal buf
            while b"\n" not in buf:
                data, _ = _winapi.ReadFile(h, 4096)
                if not data:
                    return None
                buf += data
            out, buf = buf.split(b"\n", 1)
            return json.loads(out)

        hello = line()
        ok = hello and hello.get("token") == TOKEN
        _winapi.WriteFile(h, (json.dumps({"ok": bool(ok)}) + "\n").encode())
        if ok:
            req = line()
            clicks.append((req["x"], req["y"]))
            _winapi.WriteFile(h, (json.dumps({"id": req["id"], "ok": True}) + "\n").encode())

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    time.sleep(0.1)
    try:
        assert shell_mod.ShellClient(name, TOKEN).input("click", x=4, y=5) is True
        t.join(5)
        assert clicks == [(4.0, 5.0)]
    finally:
        _winapi.CloseHandle(h)


def test_the_endpoint_comes_from_the_shell_or_is_derived(monkeypatch):
    monkeypatch.setenv("OCULIZ_SHELL_SOCKET", "/x/shell.sock")
    assert shell_mod.endpoint() == "/x/shell.sock"
    monkeypatch.delenv("OCULIZ_SHELL_SOCKET")
    e = shell_mod.endpoint()
    if sys.platform == "win32":
        assert e.startswith("\\\\.\\pipe\\oculiz-shell-")
    else:
        assert e.endswith(os.path.join("com.oculiz.app", "shell.sock"))
