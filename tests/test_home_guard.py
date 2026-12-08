"""The home guard (tests/home_guard.py). Each of the four incidents from phase 8's test runs now fails loudly
instead of happening:

1. browser tabs opened (the real opener ran),
2. the real Desktop, Documents and Downloads were listed (Files' rules search used the real home),
3. a keychain dialog appeared (the real keychain was reached),
4. an eval run spoke aloud (`say` / sound output).

Every probe is harmless even if the guard were broken: process starts are backstopped (nothing launches),
and paths under the real home are made-up ones that don't exist."""

from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

import home_guard as hg
from backend.companion.platform import opener

REAL_RUN = opener._run  # the real launcher (conftest swaps it for a recorder in every test)
REAL_HOME = Path(hg.S.homes[0])
PROBE = f"oculiz-guard-probe-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def nothing_starts(monkeypatch):
    """Backstop: even if the guard failed, no process is started."""
    def stop(*_a, **_k):
        raise AssertionError("backstop: a process would have started (the guard let it through)")

    monkeypatch.setattr(subprocess, "_fork_exec", stop, raising=False)
    monkeypatch.setattr(os, "posix_spawn", stop, raising=False)
    if sys.platform == "win32":
        import _winapi

        monkeypatch.setattr(_winapi, "CreateProcess", stop)


@pytest.fixture
def nothing_listed(monkeypatch):
    """Backstop for listings: the call is shown to the guard exactly as the code made it (the same audit
    event the real os.scandir/os.listdir raise), and never reaches the disk."""
    def fake(event):
        def call(path="."):
            sys.audit(event, path)
            raise AssertionError(f"backstop: {path} would have been listed (the guard let it through)")
        return call

    monkeypatch.setattr(os, "scandir", fake("os.scandir"))
    monkeypatch.setattr(os, "listdir", fake("os.listdir"))


# -- the guard is on ---------------------------------------------------------------------------------------------

def test_home_is_a_temp_folder_for_the_whole_run():
    assert os.environ["HOME"] == hg.S.temp_home == os.environ["USERPROFILE"]
    assert Path.home() == Path(hg.S.temp_home)
    assert Path(os.path.expanduser("~")) == Path(hg.S.temp_home)
    assert not hg.blocked_path(Path.home() / "Desktop")
    assert hg.S.on and hg.S.homes


def test_only_the_repo_the_python_install_and_the_temp_folder_are_allowed_under_the_home():
    assert hg.blocked_path(REAL_HOME / "Desktop")
    assert hg.blocked_path(REAL_HOME / "Desktop" / "Some Other Folder" / "x.txt")
    assert hg.blocked_path(REAL_HOME / "Documents" / "a.pdf")
    assert hg.blocked_path(REAL_HOME / "Downloads")
    # A sibling folder whose name starts like an allowed one is not allowed. The repo may be outside the home
    # (D:\ on a Windows PC), where its siblings aren't the guard's business; %TEMP% is under the home there.
    sibling = str(hg.REPO) + "-copy/notes.txt"
    assert hg.blocked_path(sibling) == any(hg._under(hg._norm(hg.REPO), h) for h in hg.S.homes)
    temp = tempfile.gettempdir()
    if any(hg._under(hg._norm(temp), h) for h in hg.S.homes):
        assert hg.blocked_path(temp + "-copy" + os.sep + "notes.txt")
    assert hg.blocked_path(REAL_HOME / "Library" / "Keychains")
    assert not hg.blocked_path(hg.REPO / "tests" / "conftest.py")
    assert not hg.blocked_path(hg.REPO)
    assert not hg.blocked_path(Path(tempfile.gettempdir()) / "x")
    assert not hg.blocked_path(Path(sys.base_prefix) / "lib")
    if sys.platform == "win32":  # %TEMP% only, not the rest of the profile
        assert hg.blocked_path(REAL_HOME / "AppData" / "Local" / "Other")
        assert hg.blocked_path(REAL_HOME / "AppData" / "Roaming")


def test_a_path_elsewhere_on_the_desktop_is_blocked_for_real():
    for attempt in (lambda: open(REAL_HOME / "Desktop" / PROBE / "x.txt"),
                    lambda: os.listdir(REAL_HOME / "Desktop" / PROBE),
                    lambda: list(os.scandir(REAL_HOME / "Desktop" / PROBE)),
                    lambda: os.mkdir(REAL_HOME / "Desktop" / PROBE),
                    lambda: glob.glob(str(REAL_HOME / "Desktop" / PROBE / "*"))):
        with hg.expect_block() as got:
            attempt()
        assert got and PROBE.lower() in got[0].lower(), got


def test_the_repo_and_temp_still_work():
    assert os.listdir(hg.REPO / "tests")
    with tempfile.TemporaryDirectory() as d:
        Path(d, "a.txt").write_text("x")
        assert os.listdir(d) == ["a.txt"]
    assert hg.take() == []


def test_a_block_the_code_catches_and_ignores_still_fails_the_test():
    try:
        os.listdir(REAL_HOME / "Documents" / PROBE)
    except Exception:  # noqa: BLE001 - what careless code would do
        pass
    blocked = hg.take()  # conftest's check sees exactly this, after the test, and fails it
    assert len(blocked) == 1 and "os.listdir" in blocked[0]


# -- incident 1: browser tabs ------------------------------------------------------------------------------------

def test_incident_tabs_the_real_opener_fails_loudly(monkeypatch, nothing_starts):
    monkeypatch.setattr(opener, "_run", REAL_RUN)
    with hg.expect_block() as got:
        opener.open_url("https://example.com/" + PROBE, os_name="mac")
    assert got and "program blocked: open" in got[0]
    with hg.expect_block() as got:
        opener.open_path(str(hg.REPO / "README.md"), os_name="mac")
    assert got and "program blocked: open" in got[0]
    with hg.expect_block() as got:
        sys.audit("webbrowser.open", "https://example.com/" + PROBE)  # what webbrowser.open raises first
    assert got and "web page" in got[0]


@pytest.mark.parametrize("argv", [["xdg-open", "https://example.com"], ["cmd", "/c", "start", "https://example.com"],
                                  ["osascript", "-e", "open location \"https://example.com\""],
                                  ["/usr/bin/open", "-a", "Safari"], ["explorer.exe", "/select,C:\\x"]])
def test_incident_tabs_every_way_to_open_is_blocked(nothing_starts, argv):
    with hg.expect_block() as got:
        subprocess.Popen(argv)
    assert got


# -- incident 2: the real Desktop, Documents and Downloads listed ---------------------------------------------

def test_incident_real_folders_files_search_of_the_real_home_fails_loudly(monkeypatch, nothing_listed):
    from backend.companion import terminal
    from backend.companion.terminal import rules

    monkeypatch.setattr(terminal, "HOME", str(REAL_HOME))  # what happened: Files' home was the real one
    # The search only lists a Desktop that exists. OneDrive moves it on many Windows PCs (C:\Users\me\Desktop
    # isn't there), so the existence check (a stat, which the guard lets through) says yes for the real home.
    real_isdir = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: hg._under(hg._norm(p), hg._norm(REAL_HOME)) or real_isdir(p))
    with hg.expect_block() as got:
        try:
            rules.answer("open reports file on desktop", str(REAL_HOME))
        except Exception:  # noqa: BLE001 - however the search reports it, the block is recorded
            pass
    assert got and "real home" in got[0] and "desktop" in got[0].lower()


# -- incident 3: a keychain dialog ------------------------------------------------------------------------------

def test_incident_keychain_the_real_keychain_fails_loudly():
    import keyring

    from backend import keychain_vault as kv

    assert isinstance(keyring.get_keyring(), kv.MemoryKeyring)  # what every test gets
    for modname, cls in (("keyring.backends.macOS", "Keyring"), ("keyring.backends.Windows", "WinVaultKeyring")):
        try:
            klass = getattr(__import__(modname, fromlist=[cls]), cls)
        except Exception:  # noqa: BLE001 - this OS's keyring can't even be imported
            continue
        ring = klass.__new__(klass)  # not constructed: nothing at all reaches the OS
        with hg.expect_block() as got:
            ring.get_password("oculiz-guard-probe", "nobody")
        assert got and "keychain" in got[0]
        with hg.expect_block() as got:  # the app's own path: the vault around the real keychain
            kv.VaultKeyring(ring).get_password("oculiz", "token")
        assert got and "keychain" in got[0]


def test_incident_keychain_the_security_tool_is_blocked(nothing_starts):
    with hg.expect_block() as got:
        subprocess.run(["/usr/bin/security", "find-generic-password", "-s", "oculiz-guard-probe"])
    assert got and "security" in got[0]


# -- incident 4: speech -----------------------------------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("OCULIZ_AUDIBLE_TESTS") == "1", reason="sound is allowed when audible tests are on")
def test_incident_speech_say_and_sound_output_fail_loudly(nothing_starts):
    from backend.voice import tts

    with hg.expect_block() as got:
        subprocess.Popen(tts._say_command("Samantha", 180), stdin=subprocess.PIPE)
    assert got and "say" in got[0]
    with hg.expect_block() as got:
        subprocess.Popen(["afplay", "/System/Library/Sounds/Ping.aiff"])
    assert got
    try:
        import sounddevice
    except Exception:  # noqa: BLE001 - no PortAudio here
        sounddevice = None
    if sounddevice is not None:
        with hg.expect_block() as got:
            sounddevice.RawOutputStream(samplerate=24000, channels=1, dtype="int16")
        assert got and "sound" in got[0]
    try:
        import pyttsx3
    except Exception:  # noqa: BLE001
        pyttsx3 = None
    if pyttsx3 is not None:
        from pyttsx3 import engine

        for name in ("say", "runAndWait", "startLoop", "save_to_file"):  # unbound: no engine is even made
            with hg.expect_block() as got:
                getattr(engine.Engine, name)(None, "oculiz guard probe")
            assert got and "speech" in got[0], name


@pytest.mark.skipif(sys.platform != "win32", reason="Windows lists voices through pyttsx3 (macOS: `say -v ?`)")
@pytest.mark.skipif(os.environ.get("OCULIZ_AUDIBLE_TESTS") == "1", reason="sound is allowed when audible tests are on")
def test_listing_windows_voices_is_allowed_and_silent(nothing_starts):
    """GET /api/voice/voices makes a SAPI engine and reads its voices: nothing is spoken, so the guard lets it
    through (it used to block pyttsx3.init itself, which failed the route test on Windows)."""
    from backend.voice import tts

    voices = tts.list_voices()
    assert isinstance(voices, list)
    assert hg.take() == []
    import pyttsx3

    eng = pyttsx3.init()
    with hg.expect_block() as got:
        eng.say("oculiz guard probe")
    assert got and "speech" in got[0]


# -- the eval runners use the same guard -------------------------------------------------------------------------

@pytest.mark.parametrize("runner", ["files_terminal_eval.py", "files_eval.py"])
def test_the_eval_runners_install_the_guard(runner):
    src = (hg.REPO / "tests" / runner).read_text(encoding="utf-8")
    assert "home_guard.install(" in src and "home_guard.take()" in src


def _careless_listing(*_a, **_k):
    try:
        os.listdir(REAL_HOME / "Downloads" / PROBE)
    except Exception:  # noqa: BLE001 - the run swallows it; the runner must still fail
        pass
    return []


def test_the_terminal_eval_runner_exits_non_zero_on_a_block(monkeypatch, capsys):
    import files_terminal_eval as fte

    monkeypatch.setattr(fte.harness, "run_all", _careless_listing)
    monkeypatch.setattr(fte.harness, "summary", lambda results: {"passed": 0, "prompts": 0})
    assert fte.main(["--mode", "replay", "--ids", "a11", "--dialect", "bash"]) == 3
    assert "home guard" in capsys.readouterr().err


def test_the_files_eval_runner_exits_non_zero_on_a_block(monkeypatch, capsys, tmp_path):
    import files_eval as fe

    monkeypatch.setattr(fe, "run_tasks", _careless_listing)
    monkeypatch.setattr(fe, "write", lambda *a, **k: tmp_path / "x.json")
    monkeypatch.setattr(fe, "summary", lambda runs: {})
    monkeypatch.setattr(fe, "by_task", lambda runs: {})
    assert fe.main(["--mode", "replay", "--out", str(tmp_path)]) == 3
    assert "home guard" in capsys.readouterr().err


# -- F103: no network but this computer --------------------------------------------------------------------------

def test_the_guard_sets_the_model_hubs_offline():
    assert os.environ.get("HF_HUB_OFFLINE") == "1" and os.environ.get("TRANSFORMERS_OFFLINE") == "1"


def test_opening_huggingface_fails_naming_the_host():
    import socket

    with hg.expect_block() as got:
        socket.create_connection(("huggingface.co", 443), timeout=2)
    assert got and "network" in got[0] and "huggingface.co" in got[0], got


def test_urllib_to_an_outside_host_fails_naming_the_host():
    import urllib.request

    with hg.expect_block() as got:
        try:
            urllib.request.urlopen("https://huggingface.co/api/models/Systran/faster-whisper-base", timeout=2)
        except hg.HomeGuardError:
            raise
        except Exception:  # noqa: BLE001 - urllib wraps errors; the block is recorded either way
            pass
    assert got and "huggingface.co" in got[0], got


def test_an_outside_address_fails_naming_it():
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with hg.expect_block() as got:
            s.settimeout(1)
            s.connect(("192.0.2.1", 443))  # TEST-NET-1: never routed, harmless even if the guard broke
    finally:
        s.close()
    assert got and "192.0.2.1" in got[0], got


def test_this_computer_is_still_reachable():
    import socket
    import threading

    srv = socket.create_server(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
    for host in ("127.0.0.1", "localhost"):
        try:
            c = socket.create_connection((host, port), timeout=2)
            c.close()
            break
        except OSError:
            continue
    srv.close()
    assert hg.take() == []


def test_a_live_run_may_reach_only_the_host_it_names():
    import socket

    hg.allow_hosts(["oculiz-ai.example"])
    try:
        assert hg._net_blocked("oculiz-ai.example") is None
        with hg.expect_block() as got:
            socket.getaddrinfo("huggingface.co", 443)
        assert got and "huggingface.co" in got[0]
    finally:
        hg.allow_hosts([])


@pytest.mark.parametrize("runner", ["files_terminal_eval.py", "files_eval.py", "guide_eval.py"])
def test_every_eval_runner_turns_the_network_block_on(runner):
    src = (hg.REPO / "tests" / runner).read_text(encoding="utf-8")
    assert "home_guard.install(" in src or "home_guard.net_guard(" in src
