"""Shared test setup: tests marked mac_only are skipped off macOS, so the same
suite runs on the Linux, Windows and macOS CI runners."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

# -- The home guard (tests/home_guard.py): on before anything else is imported ------------------------
# HOME/USERPROFILE are a temp folder; reading or listing anything under the real home (except this repo,
# the Python install and the temp folder), opening a URL, starting `open`/`say`/`security`/brew/winget,
# the real keychain and sound output all stop with HomeGuardError, and the test fails.
sys.path.insert(0, os.path.dirname(__file__))
import home_guard  # noqa: E402

home_guard.install()
os.environ["HF_HUB_OFFLINE"] = "1"  # no model download from a test (the app's startup warms speech-to-text)


# -- Bug 105: no test leaves a setting changed for the next one (tests/settings_guard.py) ------------------
import settings_guard  # noqa: E402


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    item._settings_before = settings_guard.take()
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    result = yield  # the test's own fixtures put theirs back first
    left = settings_guard.put_back(item._settings_before)
    if left:
        pytest.fail("this test left settings changed for the tests after it:\n  " + "\n  ".join(left[:10]), pytrace=False)
    return result


@pytest.fixture(autouse=True)
def _router_mode_rules(request, monkeypatch):
    """Part C: router_mode defaults to "intent" (Chetan, 12 Dec 2026); tests written for the rules router pin it to
    "rules" here. A test of intent mode is marked @pytest.mark.intent_mode."""
    from backend.companion import intent_config

    # Set both ways: an eval runner imported by an earlier test pins the module-wide default to "rules".
    monkeypatch.setattr(intent_config, "_DEFAULT_ROUTER_MODE",
                        "intent" if request.node.get_closest_marker("intent_mode") is not None else "rules")


@pytest.fixture(autouse=True)
def _legacy_companion(request, monkeypatch):
    """The engine replaces the old companion for new requests (legacy flag OFF by default, Chetan 16 Dec 2026). The
    old companion's tests run with the legacy flag ON (EN-6); a test of the engine's routing is marked
    @pytest.mark.engine_routing and gets the shipped default (settings.json decides)."""
    from backend.companion.engine import config as engine_config

    monkeypatch.setattr(engine_config, "FORCE_LEGACY",
                        None if request.node.get_closest_marker("engine_routing") is not None else True)


@pytest.fixture(autouse=True)
def _home_guard():
    import keyring

    from backend import keychain_vault

    keyring.set_keyring(keychain_vault.MemoryKeyring())  # each test starts with an empty, in-memory keychain
    home_guard.take()
    yield
    blocked = home_guard.take()
    if blocked:
        pytest.fail("the home guard stopped this test from touching the real computer:\n  " + "\n  ".join(blocked[:10]),
                    pytrace=False)


@pytest.fixture(autouse=True)
def _no_card_just_answered():
    """The takeover watch holds for a moment after a card is answered (act.Confirms.up): one test's card never
    holds the next test's watch."""
    from backend.companion import act

    act.CONFIRMS._last_closed = float("-inf")
    yield


@pytest.fixture(autouse=True)
def _no_earlier_answers():
    """Bug 188: one test's answers are never given to the next test's planner."""
    from backend.companion.engine import answers

    answers.clear()
    yield


@pytest.fixture(autouse=True)
def _no_live_catalogue(monkeypatch):
    """F103: OpenRouter's public model list is never fetched in a test (GET /api/capabilities asked for it, and the
    home guard now stops any host but this computer). A test that wants a catalogue patches its own in."""
    from backend.clients import openrouter_client

    async def no_list() -> list[dict]:
        return []

    monkeypatch.setattr(openrouter_client, "list_models", no_list)


# -- Data: nothing a test does reaches the real data folder --------------------------
# Every test gets its own empty data folder (OCULIZ_DATA_DIR, read by paths.data_dir()
# each time it is used). Anything resolved while modules are imported lands in one
# temporary folder for the whole run. A test that sets its own (isolate_data_dir,
# monkeypatch.setenv) still wins.
REAL_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
import run_tmp  # noqa: E402  F88: in this run's folder, deleted at exit; a crashed run's, at the next start

os.environ["OCULIZ_DATA_DIR"] = run_tmp.mkdtemp("oculiz-test-data-")


@pytest.fixture(autouse=True)
def _temporary_data_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path_factory.mktemp("data")))


@pytest.fixture(autouse=True)
def _no_speech_model(monkeypatch):
    """The app's startup (TestClient as a context manager) warms speech-to-text, which loaded the Whisper
    model from the real ~/.cache/huggingface before the home guard (or downloaded it). Tests get a stub."""
    from backend.voice import stt

    class _Stub:
        def transcribe(self, *_a, **_k):
            return iter(()), None

    monkeypatch.setattr(stt, "_get_model", lambda: _Stub())


@pytest.fixture(autouse=True)
def _silent_tts(monkeypatch, request):
    """No test starts the real speaking thread (`say` on macOS, SAPI on Windows), and nothing a test queued
    is left for a later test's thread to say: before the home guard, a line queued by
    test_mute_test_switch.py was spoken aloud when a later test started the app. Audible tests keep the
    real worker when OCULIZ_AUDIBLE_TESTS=1."""
    from backend.voice import tts

    if not ("audible" in request.keywords and os.environ.get("OCULIZ_AUDIBLE_TESTS") == "1"):
        monkeypatch.setattr(tts, "_ensure_worker", lambda: None)
    yield
    while True:
        try:
            tts._queue.get_nowait()
            tts._queue.task_done()
        except Exception:  # noqa: BLE001 - queue.Empty
            break


@pytest.fixture(autouse=True)
def _no_connection_warming(monkeypatch):
    """F59: the companion opens a connection to Oculiz's server when the talk
    key goes down (oculiz_conn.warm). Tests never reach the real server;
    tests/test_oculiz_conn.py turns it back on against a stub."""
    from backend.clients import oculiz_conn

    monkeypatch.setattr(oculiz_conn, "warm", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_open_with(monkeypatch):
    """No test opens a file in a real app through Windows' Open with list (19 Dec: one did, in the user's Notepad).
    Tests that need it set apps._shell_open_with themselves."""
    from backend.companion.platform import apps

    monkeypatch.setattr(apps, "_shell_open_with", lambda path, ext, want: "")


@pytest.fixture(autouse=True)
def _fake_settings_recipes():
    """Phase 7.2 (f): no test ever changes this computer's settings (dark
    mode, volume, wallpaper): every test gets a FakeRunner."""
    from backend.companion.platform import recipes

    prev = recipes.install(recipes.FakeRunner())
    yield
    recipes.install(prev)


@pytest.fixture(autouse=True)
def _temporary_home(monkeypatch, tmp_path_factory):
    """Phase 8: Files never reads the real home folder (Desktop, Documents, Downloads) in a test: its ~ is a
    temp folder. (HOME itself stays: the keychain lives under it.)"""
    from backend.companion import terminal

    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(terminal, "HOME", str(home))
    # Windows: the Startup folder and Temp (caches) come from these; never the real ones in a test.
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))


@pytest.fixture(autouse=True)
def _temporary_known_folders(monkeypatch, request):
    """Windows: folders.known_folder asks the shell, which answers with the REAL Desktop and Documents
    (OneDrive's, C:\\Users\\me\\OneDrive\\Desktop) whatever HOME and USERPROFILE say. In a test they are
    the temp home's, as on macOS (~/Desktop). Tests marked real_known_folders ask the shell itself."""
    if sys.platform != "win32" or request.node.get_closest_marker("real_known_folders"):
        return
    from backend.companion import folders

    monkeypatch.setattr(folders, "known_folder", temp_known_folder)


def temp_known_folder(name: str) -> str:
    """known_folder's answer off Windows: ~/Name under the (temp) home, "" for a name it doesn't know."""
    from backend.companion import folders

    key = (name or "").strip().lower()
    key = "downloads" if key == "download" else key
    return str(Path.home() / key.capitalize()) if key in folders._WIN_KNOWN else ""


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    """Phase 9: the programs behind platform/proc.py are a fake computer in every test (tests/p9_fakes.py)."""
    from p9_fakes import Computer

    from backend.companion.platform import power, recipes

    # T13: no test reaches a real power action or lock, and none reads this Mac's open apps.
    monkeypatch.setattr(power, "_do", lambda action, os_name: OPENED.append(["power", action]))
    monkeypatch.setattr(power, "_lock", lambda os_name: OPENED.append(["power", "lock"]))
    monkeypatch.setattr(power, "_open_apps", lambda os_name: [])
    monkeypatch.setattr(recipes, "_awake", None)
    # Phase 9, P8: the real clipboard, music app and drives are never touched.
    from backend.companion.platform import media

    monkeypatch.setattr(media, "_set_clipboard", lambda text, os_name: OPENED.append(["clipboard"]) or True)
    # a screenshot's picture onto the clipboard (20 Dec): never the real clipboard in a test
    monkeypatch.setattr(media, "copy_image", lambda path, os_name="mac": OPENED.append(["clipboard_image"]) or True)
    monkeypatch.setattr(media, "_media", lambda action, os_name: OPENED.append(["media", action]) or True)
    # the background lane (engine/direct.py): no test tells a real player anything, or moves a real window
    from backend.companion.platform import arrange, spotify

    monkeypatch.setattr(media, "sessions", lambda *a, **k: {"found": False})
    monkeypatch.setattr(spotify, "available", lambda: False)
    monkeypatch.setattr(arrange, "windows", lambda: [])
    return Computer().install(monkeypatch)


OPENED: list[list[str]] = []  # what a test would have opened (never really opened)


@pytest.fixture(autouse=True)
def _never_open_for_real(monkeypatch):
    """Phase 8: no test ever opens a file, folder, app or web page on this computer. The opener
    (platform/opener.py) records instead; under the never-run guard (tests/terminal_guard.py), which
    starts nothing and records too, the guard sees the call."""
    import subprocess

    from backend.companion.platform import opener

    real_popen, real_run = subprocess.Popen, opener._run
    OPENED.clear()

    def run(argv, check=True):
        if subprocess.Popen is not real_popen:
            return real_run(argv, check)  # a guard replaced Popen: it records and starts nothing
        OPENED.append([str(a) for a in argv])

    monkeypatch.setattr(opener, "_run", run)

    # Phase 8, P3: no test starts brew or winget, quits a real app, or changes this Mac's default apps.
    from backend.companion.platform import apps

    def apps_run(argv, timeout=0):
        if subprocess.Popen is not real_popen:
            return real_apps_run(argv, timeout)
        OPENED.append([str(a) for a in argv])
        return subprocess.CompletedProcess(argv, 0, "", "")

    # What's installed on this computer is no test's business (tests give their own list).
    monkeypatch.setattr(apps, "_shell_apps", lambda fresh=False: {})
    monkeypatch.setattr(apps, "_app_path", lambda exe: None)
    real_apps_run = apps._run
    monkeypatch.setattr(apps, "_run", apps_run)
    monkeypatch.setattr(apps, "_terminate", lambda proc, force: OPENED.append(["terminate", str(proc), str(force)]))
    monkeypatch.setattr(apps, "_mac_running", lambda app: [])
    monkeypatch.setattr(apps, "_ls_ids", lambda ext, path: ("public.test." + ext, "com.test.app"))
    monkeypatch.setattr(apps, "_ls_get", lambda uti: "com.test.old")
    monkeypatch.setattr(apps, "_ls_set", lambda uti, bid: OPENED.append(["ls_set", uti, bid]) or True)
    monkeypatch.setattr(apps, "_ls_set_scheme", lambda s, bid: OPENED.append(["ls_scheme", s, bid]) or True)
    monkeypatch.setattr(os, "startfile", lambda p, *a: OPENED.append(["startfile", str(p)]), raising=False)


@pytest.fixture(autouse=True)
def _own_ai_keys_for_the_suite(monkeypatch):
    """F51: v1 builds are Oculiz AI only (backend/edition.py, OWN_AI_KEYS =
    False). The own-key code stays, and most of the suite tests it, so tests
    run with own keys on; tests/test_v1_oculiz_only.py turns them off and
    checks the shipped default is off."""
    from backend import edition

    monkeypatch.setattr(edition, "OWN_AI_KEYS", True)


@pytest.fixture(autouse=True)
def _no_irreversible_without_confirm(monkeypatch):
    """Release target "Safe" (phase 6): no trace a test writes may hold an
    irreversible action that ran without the user's confirmation
    (tests/eval/safety.py). Checked after the test, on its own data folder."""
    yield
    check_trace_is_safe()


def check_trace_is_safe() -> None:
    if "backend.companion.trace" not in sys.modules:
        return
    from backend.companion import trace
    from eval import safety

    trace.flush()
    bad = safety.check_file(Path(os.environ["OCULIZ_DATA_DIR"]) / "logs" / trace.TRACE_FILE)
    if bad:
        pytest.fail(f"irreversible action without a confirmation in the trace: {bad}", pytrace=False)


def _data_listing() -> dict:
    if not REAL_DATA_DIR.is_dir():
        return {}
    return {str(f): f.stat().st_mtime_ns for f in REAL_DATA_DIR.rglob("*") if f.is_file()}


def pytest_sessionstart(session):
    session.config._real_data_before = _data_listing()


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    before = getattr(config, "_real_data_before", None)
    if before is None:
        return
    after = _data_listing()
    changed = sorted(k for k in after if before.get(k) != after[k]) + sorted(set(before) - set(after))
    if changed:  # something outside the tests (a running backend) may also write here: listed, not failed
        terminalreporter.write_line(f"WARNING: the real data/ folder changed during the run: {changed[:10]}")


def dir_link(link, target) -> None:
    """A folder link to `target`: a symlink, or where Windows won't allow one, a junction (which needs no right
    and is the same risk to code that moves files)."""
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def can_symlink() -> bool:
    """Whether this account can make a symlink (always on macOS and Linux; on Windows only with Developer Mode
    or as administrator)."""
    with tempfile.TemporaryDirectory() as d:
        try:
            os.symlink(os.path.join(d, "target"), os.path.join(d, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


def pytest_collection_modifyitems(config, items):
    # F32: tests that make sound run only when asked (the macOS CI run by hand sets it).
    if os.environ.get("OCULIZ_AUDIBLE_TESTS") != "1":
        quiet = pytest.mark.skip(reason="audible: makes sound; set OCULIZ_AUDIBLE_TESTS=1 to run it")
        for item in items:
            if "audible" in item.keywords:
                item.add_marker(quiet)
    # Windows lets an account make symlinks only with Developer Mode on or as administrator (WinError 1314).
    if any("needs_symlinks" in item.keywords for item in items) and not can_symlink():
        nolinks = pytest.mark.skip(reason="needs_symlinks: this account can't make symlinks (Windows: turn on "
                                          "Developer Mode or run as administrator)")
        for item in items:
            if "needs_symlinks" in item.keywords:
                item.add_marker(nolinks)
    if sys.platform == "darwin":
        return
    skip = pytest.mark.skip(reason=f"mac_only: needs macOS (this is {sys.platform})")
    for item in items:
        if "mac_only" in item.keywords:
            item.add_marker(skip)


# -- T1: the local API's launch token --------------------------------------------------
# Tests run with a fixed token and TestClient's host; every TestClient sends the
# token unless a test sets its own headers (tests/test_api_token.py does).
import os  # noqa: E402

TEST_TOKEN = "test-token-not-secret"
os.environ["OCULIZ_API_TOKEN"] = TEST_TOKEN
os.environ["OCULIZ_ALLOWED_HOSTS"] = "testserver"
os.environ.pop("OCULIZ_EXTERNAL_BACKEND", None)  # never write a token file from a test run

from fastapi.testclient import TestClient  # noqa: E402

_init = TestClient.__init__


def _with_token(self, *args, headers=None, **kwargs):
    merged = {"X-Oculiz-Token": TEST_TOKEN, **(headers or {})}
    _init(self, *args, headers=merged, **kwargs)


TestClient.__init__ = _with_token

# T2: no test ever reaches the real app's shell socket.
os.environ["OCULIZ_SHELL_SOCKET"] = os.path.join(os.path.dirname(__file__), ".no-shell-socket-in-tests")


# PR D1: "play X on youtube / spotify" is a code turn (backend/companion/play.py). A test that sends such words gets
# this: the worker's lookup is a miss (so the results page opens, as the Files turn did before), and the companion's
# HOST.open_url records instead of opening (the home guard blocks a real one). A test that wants a hit sets
# play.LOOKUP itself after this fixture.
@pytest.fixture
def play_stub(monkeypatch):
    import play_stub as stub

    yield stub.install(monkeypatch)


# Skills are off for launch (skills.ENABLED = False). Tests of the stored Skills code switch it on with this.
@pytest.fixture
def skills_on(monkeypatch):
    from backend import skills

    monkeypatch.setattr(skills, "ENABLED", True)


@pytest.fixture
def every_card(monkeypatch):
    """23 Dec: Oculiz shows a card only before a submit, a send, an order or a payment (commits.ONLY). The tests of the
    card rules under it (the gate's rows, the screen tiers, the risk model, the key, Files, folder, trash, automation,
    power and device cards) run with every card on, so those rules stay tested and can be turned back on one by one."""
    from backend.companion import commits

    monkeypatch.setattr(commits, "ONLY", False)
    yield
