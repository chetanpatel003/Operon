"""G3: the everyday-requests suite, the required gate for any engine PR (CLAUDE.md, the engine section).

30 common requests (made-up but realistic) x 5 front states (nothing in front, Oculiz's own window, a supported
browser with a readable page, one without, a native app) x 2 modes (dry run, Background), through the real
entry.run path on the fake platform with a scripted fake model. The rules, for every case:
- never "I can't read the app in front" (CANT_HERE) for a request that doesn't need the screen;
- opening a site or an app the words name, and play, always work, in every mode and front state (G2);
- a screen action with nothing usable in front gets one line asking to bring the window forward (G1);
- in a dry run, nothing on the screen is clicked, typed, pressed or scrolled;
- no request ends in an unexplained error (a failure always says why).
Settings (dark mode, volume) are done at once in the background, with no model call (engine/direct.py). File requests
(downloads, find a file, a Word file, tidy the desktop) go to the Files
terminal (G4: the planner's files line, the old Files lane's own hand-off), in every mode and front state. Each
request's expected outcome is checked below, by category and front state."""

from __future__ import annotations

import asyncio
import os

import pytest

from backend.companion import act, loop as agent_loop, platform, play, tab_reuse, tasks
from backend.companion.autopilot import desktop
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.loop import DECLINED, DONE, FAILED, PLANNED, REFUSED, STOPPED
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NO_WINDOW_LINE
from tests.test_desktop_driver import Turn as _Turn
from tests.test_uix_own_browser import WIN as CHROME, FakeBrowser

YT_HIT = "https://www.youtube.com/watch?v=abcdefghijk"
SP_HIT = "https://open.spotify.com/track/" + "a" * 22

# -- the requests: words -> category -----------------------------------------------------------------------------------
REQUESTS = {
    "open youtube": "open_site", "youtube kholo": "open_site", "go to example.com": "open_site",
    "open gmail": "open_site",
    "open spotify": "open_app", "open notes app": "open_app",
    "play lumora dreams on youtube": "play", "play lumora dreams on spotify": "play", "gaana chalao": "play",
    "what is the capital of France": "answer", "how do I make a folder": "answer", "what's on my screen": "answer",
    "open my downloads": "files", "find the PDF from last week": "files", "turn on dark mode": "pc",
    "volume to 50": "pc", "write an essay about trees in a Word file": "files", "tidy my desktop": "files",
    "write an email to Sam saying hi": "web", "search for lumora headphones": "web",
    "scroll down": "screen", "next tab": "screen", "go back": "screen", "reply to this": "screen",
    "close this tab": "screen", "new tab": "screen", "type hello": "screen", "save this file": "screen",
    "neeche scroll karo": "screen", "refresh karo": "screen", "click the first video": "screen", "page down": "screen",
}
assert len(REQUESTS) == 32

# -- the scripted fake model: what a sensible planner writes for each kind of request -------------------------------------
WEB_OPEN = {"write an email to Sam saying hi": "https://mail.google.com",
            "search for lumora headphones": "https://www.google.com/search?q=lumora+headphones"}


SITE_OPEN = {"open youtube": "https://www.youtube.com", "youtube kholo": "https://www.youtube.com",
             "go to example.com": "https://example.com", "open gmail": "https://mail.google.com"}


class Model:
    calls = 0

    def __init__(self, words: str) -> None:
        self.words, self.n = words, 0

    async def stream(self, req):
        Model.calls += 1
        self.n += 1
        cat = REQUESTS[self.words]
        if self.n > 1:
            text = 'done "Done."\n'
        elif cat == "answer":
            text = ('done "Paris."\n' if "France" in self.words else
                    f'done "I see {len(req.observation.controls)} controls."\n' if "screen" in self.words else
                    'done "Right-click in Finder and choose New Folder."\n')
        elif cat == "files":
            text = f'files "{self.words}"\n'
        elif cat == "web":
            text = f'open url "{WEB_OPEN[self.words]}"\n'
        elif cat == "open_site":
            text = f'open url "{SITE_OPEN[self.words]}"\n'
        elif cat == "open_app":
            text = f'open app "{self.words.removeprefix("open ").removesuffix(" app")}"\n'
        elif cat == "play":
            text = 'play "popular hindi songs" on youtube\n'
        else:  # a screen action
            text = "scroll down\n"
        yield text


# -- the front states ---------------------------------------------------------------------------------------------------
NOTES = {"hwnd": 9, "pid": 90, "app": "Notes", "bundle_id": "com.apple.Notes", "process": "Notes", "title": "Notes",
         "rect": [0, 0, 1200, 800], "layer": 0}
OWN = {"hwnd": 3, "pid": os.getpid(), "app": "Oculiz", "bundle_id": "com.oculiz.app", "process": "oculiz",
       "title": "Oculiz", "rect": [0, 0, 800, 600], "layer": 0}
EDGE = {"hwnd": 21, "pid": 210, "app": "Microsoft Edge", "process": "msedge", "title": "Lumora - Microsoft Edge",
        "rect": [0, 0, 1400, 900], "layer": 0}
STATES = ("none", "own", "browser", "browser_unreadable", "app")


class World(FakeBrowser):
    def __init__(self, state: str) -> None:
        super().__init__()
        self.state = state
        if state == "none":
            self.front = {}
        elif state == "own":
            self.front = dict(OWN)
        elif state == "browser_unreadable":
            self.front, self.page = dict(EDGE), None
        elif state == "app":
            self.front = dict(NOTES)

    def windows(self, area=None, point=None):
        from backend.companion.platform.base import Windows

        stack = [dict(self.front)] if self.front else []
        return Windows(front=dict(self.front), stack=stack, popups=[], displays=self.displays())

    def browser_page(self, window, enable=False):
        if window.get("bundle_id") != CHROME.get("bundle_id"):
            return None
        return dict(self.page) if self.page else None


class Turn(_Turn):
    def __init__(self, words: str) -> None:
        super().__init__()
        self.user_text, self.tinfo, self.turn_id = words, {}, "t-every"
        self.task = tasks.TaskRecord(words, "engine")

    def emit(self, ev: dict) -> None:
        self.events.append(ev)
        if ev.get("type") == "confirm" and ev.get("id"):
            ans = "dismiss" if ev.get("kind") == "engine_plan" else "confirm"
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], ans)


class Host:
    def __init__(self) -> None:
        self.opened: list[str] = []

    def open_url(self, url: str) -> None:
        self.opened.append(url)


@pytest.fixture
def world(monkeypatch):
    engine_config.set_disclosure_seen()
    said: list[str] = []
    launched: list[str] = []

    async def say(turn, host, msg, wait_s=30):
        said.append(msg)

    async def lookup(site, q):
        return {"url": YT_HIT if site == "youtube" else SP_HIT, "via": "api", "credits": 0, "reason": ""}

    async def launch(turn, host, name, *, profile, user_asked=False):
        launched.append(name)
        return ""

    monkeypatch.setattr(agent_loop, "_say", say)
    monkeypatch.setattr(play, "_say", lambda *a, **k: asyncio.sleep(0))
    monkeypatch.setattr(play, "LOOKUP", lookup)
    monkeypatch.setattr(desktop.driver, "launch_app", launch)
    # an app already open is used as it is (OpenHost.use_open); here no app is open, whatever this machine has open
    monkeypatch.setattr(entry.OpenHost, "use_open", lambda self, name: False)
    monkeypatch.setattr(tab_reuse, "note_opened", lambda *a, **k: None)
    monkeypatch.setattr("backend.companion.folders.known_folder", lambda name: f"/home/me/{name}")
    monkeypatch.setattr("backend.companion.platform.opener.open_path", lambda p, *a, **k: {"path": p, "folder": True})
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    handed: list[str] = []

    class Files:  # G4: the hand-off (FilesHost -> session._files_now) is tested on its own; here: handed and ran
        def __init__(self, turn, host):
            pass

        async def run(self, what, work=False, screen=False):
            handed.append(what)
            return {"outcome": "answered", "said": ["Done in Files."], "ended": "done"}

    monkeypatch.setattr(entry, "FILES_FACTORY", Files)
    monkeypatch.setattr(entry, "LAST_TASK", None)
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    monkeypatch.setattr(entry, "APP_WAIT_S", 0)  # no app really opens here: no wait for its window
    holder = {}

    def install(state: str) -> World:
        w = World(state)
        holder["prev"] = platform.install(w)
        return w

    yield install, said, launched, handed
    if "prev" in holder:
        platform.install(holder["prev"])


@pytest.mark.engine_routing
@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.BACKGROUND])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("words", list(REQUESTS))
async def test_everyday_request(world, monkeypatch, words, state, mode):
    install, said, launched, handed = world
    w = install(state)
    if mode == Mode.BACKGROUND:
        modes.set_consent(Mode.BACKGROUND, True)
        modes.set_mode(Mode.BACKGROUND)
    model = Model(words)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: model)
    Model.calls = 0
    host = Host()
    t = Turn(words)
    res = await asyncio.wait_for(entry.run(t, host, words), 10)
    cat = REQUESTS[words]
    screen_acts = len(w.performed) + len(w.inputs)
    why = f"{words!r} in {state}, {mode.value}: {res and (res.outcome, res.line)} said={said}"

    # every case
    assert res is not None, why
    assert entry.CANT_HERE_LINE not in said and res.line != entry.CANT_HERE_LINE, why
    if res.outcome in (FAILED, REFUSED):
        assert res.line, why  # never an unexplained error
    if mode == Mode.DRY_RUN:
        assert screen_acts == 0, why  # nothing clicked, typed, pressed or scrolled on the screen

    # by category
    if cat == "open_site":
        assert res.outcome == DONE and len(host.opened) == 1 and Model.calls == 1, why  # the planner's, 25 Dec
    elif cat == "open_app":
        assert res.outcome == DONE and launched == [words.removeprefix("open ").removesuffix(" app")], why
        assert Model.calls == 1, why
    elif cat == "play":
        assert res.outcome == DONE and host.opened == [YT_HIT + "&t=0s" if "spotify" not in words else SP_HIT], why
    elif cat == "answer":
        assert res.outcome == DONE and res.line and host.opened == [] and launched == [] and screen_acts == 0, why
    elif cat == "files":  # G4: handed to Files and ran, in every mode and front state; never the screen
        assert res.outcome == DONE and handed == [words] and screen_acts == 0, why
    elif cat == "pc":  # done in the background, in every mode and front state: no model, no Files, never the screen
        assert res.outcome == DONE and res.line and handed == [] and Model.calls == 0 and screen_acts == 0, why
    elif cat == "web":
        if mode == Mode.DRY_RUN:
            assert res.outcome == PLANNED and host.opened == [], why  # a site the words didn't name: planned only
        else:
            assert res.outcome == DONE and host.opened == [WEB_OPEN[words]], why
    else:  # a screen action
        if state in ("none", "own"):
            assert res.outcome == REFUSED, why
            assert res.line == (entry.OWN_WINDOW_LINE if state == "own" else NO_WINDOW_LINE), why
        elif mode == Mode.DRY_RUN:
            assert res.outcome in (PLANNED, DONE), why
        else:
            assert res.outcome in (DONE, FAILED, REFUSED, DECLINED, STOPPED, "limit"), why


def test_every_category_is_covered():
    assert set(REQUESTS.values()) == {"open_site", "open_app", "play", "answer", "files", "pc", "web", "screen"}
