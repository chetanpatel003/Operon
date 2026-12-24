"""Jarvis, part 3 (17 Dec 2026): what the installed build really did on Windows, and why the earlier tests passed.

The user's logs (19:05-19:10): every request went to the engine with "NO WINDOW IS IN FRONT" and no screenshot, and
the Files helper got an empty REQUEST, so it offered "Organize my files / Check my computer's health" pickers,
tried moving Downloads files and ended "I can't do that one yet." The fakes always carried a pid and the user's words,
so nothing caught it. These tests use what Windows really gives:

  - a window record as displays._window_info builds it (now with the pid and the app name);
  - a session turn that starts with turn.user_text == "" (session._engine_setup fills it, binds the task, seeds scope);
  - Files as one part of a job: the planner looks again afterwards and finishes on the screen, or says nothing more;
  - a play miss opens the results page and the engine works IN it (looks again), instead of "pick the one you want".
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from backend.companion import displays, session
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.engine import entry, modes
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import Windows
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from pathlib import Path

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parents[1]

WORD = {"title": "Document1 - Word", "process": "WINWORD.EXE", "app": "WINWORD", "rect": [0, 0, 1200, 800],
        "hwnd": 4242, "pid": 9001}
OCULIZ = {"title": "Oculiz", "process": "oculiz.exe", "app": "oculiz", "rect": [0, 0, 900, 700], "hwnd": 77,
          "pid": 31337}


# -- the window records Windows really gives -----------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="reads a real Win32 window record")
def test_a_real_windows_window_record_carries_its_pid_and_app_name():
    import ctypes

    rec = displays._window_info(ctypes.windll.user32.GetShellWindow() or ctypes.windll.user32.GetDesktopWindow())
    assert "pid" in rec and isinstance(rec["pid"], int)
    assert rec["hwnd"] and "app" in rec and not rec["app"].lower().endswith(".exe")


class Plat:
    def __init__(self, front, stack=()):
        self.w = Windows(front=dict(front), stack=[dict(s) for s in stack], popups=[], displays=[])
        self.shown = []

    def windows(self, area=None, point=None):
        return self.w

    def show_window(self, w):
        self.shown.append(w.get("hwnd"))


async def test_word_in_front_as_windows_reports_it_gets_a_driver_not_no_window(monkeypatch):
    from backend.companion import platform

    monkeypatch.setattr(platform, "get", lambda: Plat(WORD))
    d = await entry._front_driver(SimpleNamespace())
    assert isinstance(d, DesktopDriver) and d is not None


async def test_oculiz_exe_in_front_is_its_own_window_and_the_app_behind_is_used(monkeypatch):
    from backend.companion import platform

    p = Plat(OCULIZ, stack=[OCULIZ, WORD])
    monkeypatch.setattr(platform, "get", lambda: p)
    assert entry.own_window(OCULIZ) and entry.own_window({"process": "Oculiz.EXE"})
    assert not entry.own_window(WORD)
    d = await entry._front_driver(SimpleNamespace())
    assert isinstance(d, DesktopDriver) and p.shown == [WORD["hwnd"]]


# -- the Files hand-off always has a request -------------------------------------------------------------------------

async def test_files_host_never_sends_an_empty_request(monkeypatch):
    seen = {}

    async def files_now(t):
        seen["request"] = t.user_text

    monkeypatch.setattr(session, "_files_now", files_now)
    t = SimpleNamespace(user_text="", files_now=None, said_lines=[], tinfo={}, tr=SimpleNamespace(rec={},
                        set_path=lambda p: None))
    await entry.FilesHost(t, None).run("open the Downloads folder")
    assert seen["request"] == "open the Downloads folder"


# -- Files is one part of the job: the planner finishes on the screen --------------------------------------------------

class Files:
    def __init__(self):
        self.asked = []

    async def run(self, what, work=False, screen=False):
        self.asked.append(what)
        return {"outcome": "answered", "said": ["Opened Word."], "ended": "done"}


def _drive():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


async def test_after_files_opens_the_app_the_planner_types_into_it(monkeypatch):
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    page = mail_driver()

    async def rebind():
        return page

    plan = ScriptedPlanner(['files "open Microsoft Word"\n', 'click @1\ndone "Wrote it."\n'])
    f = Files()
    e = Engine(goal="open Word and write a letter to Sam", driver=mail_driver(), planner=plan, host=RecHost(),
               actor=DirectActor(mail_driver()), files=f, rebind=rebind)
    res = await e.run()
    assert f.asked == ["open Microsoft Word"] and res.outcome == DONE and res.line == "Wrote it."
    assert e.driver is page and any(c[0] == "act" for c in page.calls)  # typed into the window Files opened
    assert "FILES HAS DONE ITS PART" in plan.requests[1].history  # the planner was told what Files did


async def test_when_files_did_everything_the_engine_says_nothing_more(monkeypatch):
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    plan = ScriptedPlanner(['files "make the essay PDF and open it"\n', 'done "Finished."\n'])
    f = Files()
    e = Engine(goal="essay as a pdf", driver=mail_driver(), planner=plan, host=RecHost(),
               actor=DirectActor(mail_driver()), files=f)
    res = await e.run()
    assert res.outcome == DONE and res.line == "" and f.asked == ["make the essay PDF and open it"]


async def test_files_runs_once_per_request_even_if_the_planner_asks_again(monkeypatch):
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    plan = ScriptedPlanner(['files "do it"\n', 'files "do it again"\n'])
    f = Files()
    res = await Engine(goal="x", driver=mail_driver(), planner=plan, host=RecHost(),
                       actor=DirectActor(mail_driver()), files=f).run()
    assert f.asked == ["do it", "do it again"] and res.outcome == DONE  # then it ends: no third round


# -- a play miss: the engine works in the results page -----------------------------------------------------------------

class Player:
    def __init__(self):
        self.results = []

    async def find(self, site, q, dry=False):
        return {"url": "", "reason": "miss", "ms": 1}

    async def open(self, site, url):  # pragma: no cover
        return {"ok": True}

    async def open_results(self, site, q):
        self.results.append((site, q))
        return "ok"


async def test_a_play_miss_with_nothing_in_front_still_clicks_the_first_result(monkeypatch):
    from backend.companion.engine import loop as engine_loop
    from backend.companion.engine.nowindow import NoWindow

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    page = mail_driver()

    async def rebind():
        return page

    plan = ScriptedPlanner(['play "fairytale" on spotify\n', 'click @1\ndone "Playing it."\n'])
    p = Player()
    e = Engine(goal="play fairytale on spotify", driver=NoWindow(), planner=plan, host=RecHost(),
               actor=DirectActor(NoWindow()), player=p, rebind=rebind)
    res = await e.run()
    assert p.results == [("spotify", "fairytale")]
    assert res.outcome == DONE and res.line != "Here are the results on Spotify: pick the one you want."
    assert e.driver is page and any(c[0] == "act" for c in page.calls)


# -- the app first, for any service; the website when there's no app --------------------------------------------------

def test_a_services_website_maps_to_its_app_with_the_same_page():
    from backend.companion import sites

    assert sites.app_for_web("https://open.spotify.com/search/fairytale") == ("Spotify", "spotify:search:fairytale")
    assert sites.app_for_web("https://open.spotify.com/track/abc123") == ("Spotify", "spotify:track:abc123")
    assert sites.app_for_web("https://web.whatsapp.com/") == ("WhatsApp", "")
    assert sites.app_for_web("https://app.slack.com/") == ("Slack", "")
    assert sites.app_for_web("https://web.whatsapp.com/some/chat") is None  # a deep page with no app address: web
    assert sites.app_for_web("https://www.youtube.com/results?q=x") is None  # no app: the website


def test_the_users_words_can_ask_for_the_browser():
    from backend.companion import sites

    for words in ("play it on spotify in my browser", "open the spotify website", "use spotify web player",
                  "open open.spotify.com"):
        assert sites.app_for_web("https://open.spotify.com/search/x", words) is None, words


async def test_open_url_opens_the_installed_app_instead(monkeypatch):
    from backend.companion import act
    from backend.companion.platform import apps

    opened = []

    async def fake_act(turn, host, action, profile=""):
        opened.append(action.args.get("url"))
        return SimpleNamespace(ok=True, status="ok")

    monkeypatch.setattr(act, "act", fake_act)
    monkeypatch.setattr(apps, "find_app", lambda name: f"shell:AppsFolder\\{name}" if name == "Spotify" else None)
    t = SimpleNamespace(user_text="play fairytale on spotify", task=None)
    assert await entry.OpenHost(t, None).open_url("https://open.spotify.com/search/fairytale") == "ok"
    assert opened == ["spotify:search:fairytale"]
    t.user_text = "open youtube"
    await entry.OpenHost(t, None).open_url("https://www.youtube.com")
    assert opened[-1] == "https://www.youtube.com"


async def test_a_play_miss_opens_the_search_in_the_spotify_app_when_installed(monkeypatch):
    from backend.companion import act, play

    opened = []

    async def fake_act(turn, host, action, profile=""):
        opened.append(action.args.get("url"))
        return SimpleNamespace(ok=True, status="ok")

    async def installed():
        return True

    monkeypatch.setattr(act, "act", fake_act)
    monkeypatch.setattr(play, "spotify_app_installed", installed)
    assert await play.open_results(SimpleNamespace(), None, "spotify", "fairy tale") == "ok"
    assert opened == ["spotify:search:fairy%20tale"]


async def test_an_app_that_isnt_installed_falls_back_to_its_website(monkeypatch):
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()

    class Opener:
        def __init__(self):
            self.apps, self.urls = [], []

        async def open_app(self, name, named=False):
            self.apps.append(name)
            return "not_found"

        async def open_url(self, url, named=False):
            self.urls.append(url)
            return "ok"

    o = Opener()
    plan = ScriptedPlanner(['open app "Quarkle"\n', 'open url "https://quarkle.example.com"\ndone "Opened it."\n'])
    res = await Engine(goal="open quarkle", driver=mail_driver(), planner=plan, host=RecHost(),
                       actor=DirectActor(mail_driver()), opener=o).run()
    assert o.apps == ["Quarkle"] and o.urls == ["https://quarkle.example.com"] and res.outcome == DONE
    assert "ISN'T AN APP ON THIS COMPUTER" in plan.requests[1].history


def test_media_keys_are_in_every_key_table():
    from backend.companion.autopilot import keys, types
    from backend.companion.platform.base import BROWSER_KEYS

    rs = (ROOT / "src-tauri" / "src" / "shell_socket.rs").read_text(encoding="utf-8")
    win = (ROOT / "src-tauri" / "src" / "companion.rs").read_text(encoding="utf-8")
    for k in types.MEDIA_KEYS:
        assert k in types.KEYS
        name = keys.SHELL_NAME[k]
        assert name in BROWSER_KEYS and f'"{name}"' in rs and f'"{name}" =>' in win


def test_the_planner_knows_app_first_media_keys_and_sign_in():
    from backend.companion.engine.planner import SYSTEM

    assert 'open app "Name"' in SYSTEM and 'pc "command"' in SYSTEM and 'yours "Sign in' in SYSTEM
    assert "Never hand that to files" in SYSTEM


# -- live run 2 (20:57): HeyClicky's overlay took the front; the planner wrote play lines its own way -------------------

def test_the_play_line_in_the_shapes_models_write():
    from backend.companion.engine.loop import play_line

    assert play_line('play "fairytale" on spotify') == ("spotify", "fairytale")
    assert play_line('play "fairytale on spotify"') == ("spotify", "fairytale")
    assert play_line('play "fairytale on Spotify"') == ("spotify", "fairytale")
    assert play_line("play lofi beats on youtube") == ("youtube", "lofi beats")
    assert play_line('play "fairytale"', goal="play fairytale on spotify") == ("spotify", "fairytale")
    assert play_line('play "fairytale"') == ("youtube", "fairytale")


async def test_another_apps_overlay_in_front_is_skipped_for_the_app_behind(monkeypatch):
    from backend.companion import platform

    overlay = {"title": "HeyClicky Overlay", "process": "HeyClicky.exe", "app": "HeyClicky", "rect": [0, 0, 1920, 1080],
               "hwnd": 55, "pid": 14564, "overlay": True}
    spotify = {"title": "Spotify Premium", "process": "Spotify.exe", "app": "Spotify", "rect": [0, 0, 1900, 1000],
               "hwnd": 66, "pid": 34380}
    p = Plat(overlay, stack=[spotify])
    monkeypatch.setattr(platform, "get", lambda: p)
    t = SimpleNamespace()
    d = await entry._front_driver(t)
    assert isinstance(d, DesktopDriver) and d.scope.window["pid"] == 34380 and t.engine_front_hwnd == 66


async def test_on_a_mac_the_app_behind_oculiz_is_its_page_window_not_chromes_first_helper(monkeypatch):
    """Live, 19 Dec: in the real app the orb's type box puts Oculiz in front; the first window behind was Chrome's 41 px
    helper above the screen, so every look read 0 controls (45 in the page window)."""
    from backend.companion import platform

    own = {"title": "Oculiz", "process": "oculiz", "app": "Oculiz", "rect": [500, 300, 400, 80], "hwnd": 9, "pid": 5,
           "overlay": True}
    mk = lambda hwnd, rect, title: {"title": title, "process": "chrome", "app": "Google Chrome",
                                    "bundle_id": "com.google.Chrome", "rect": rect, "hwnd": hwnd, "pid": 622}
    stack = [mk(316, [0, -73, 1470, 41], "Google Chrome"), mk(315, [0, -79, 1470, 47], "Google Chrome"),
             mk(16779, [0, 36, 1470, 132], "Google Chrome"), mk(314, [0, 36, 1470, 920], "YouTube")]
    p = Plat(own, stack=stack)
    monkeypatch.setattr(platform, "get", lambda: p)
    monkeypatch.setattr(entry, "_is_mac", lambda: True)
    t = SimpleNamespace()
    d = await entry._front_driver(t)
    assert isinstance(d, DesktopDriver) and d.scope.window["hwnd"] == 314 and t.engine_front_hwnd == 314
    assert p.shown == [314]  # the one brought forward is the page window too


async def test_off_a_mac_the_first_window_behind_is_still_the_one_used(monkeypatch):
    from backend.companion import platform

    own = {"title": "Oculiz", "process": "oculiz", "app": "Oculiz", "rect": [0, 0, 400, 80], "hwnd": 9, "pid": 5,
           "overlay": True}
    small = {"title": "Mini", "process": "x.exe", "app": "X", "rect": [0, 0, 300, 60], "hwnd": 1, "pid": 7}
    big = {"title": "Big", "process": "y.exe", "app": "Y", "rect": [0, 0, 1900, 1000], "hwnd": 2, "pid": 8}
    monkeypatch.setattr(platform, "get", lambda: Plat(own, stack=[small, big]))
    monkeypatch.setattr(entry, "_is_mac", lambda: False)
    d = await entry._front_driver(SimpleNamespace())
    assert d.scope.window["hwnd"] == 1


async def test_after_an_open_the_rebind_waits_for_the_new_app_window(monkeypatch):
    from backend.companion import platform

    old = dict(WORD)
    spotify = {"title": "Spotify Premium", "process": "Spotify.exe", "app": "Spotify", "rect": [0, 0, 1900, 1000],
               "hwnd": 66, "pid": 34380}
    fronts = [old, old, {**spotify, "hwnd": 55, "overlay": True}, spotify]

    class Seq(Plat):
        def windows(self, area=None, point=None):
            f = fronts.pop(0) if len(fronts) > 1 else fronts[0]
            return Windows(front=dict(f), stack=[], popups=[], displays=[])

    monkeypatch.setattr(platform, "get", lambda: Seq(old))
    monkeypatch.setattr(entry.asyncio, "sleep", _no_sleep)
    await entry._wait_for_new_front(WORD["hwnd"], limit_s=5)
    assert fronts == [spotify]


async def _no_sleep(*a, **k):
    return None


async def test_a_second_play_line_after_the_results_opened_never_searches_again(monkeypatch):
    from backend.companion.engine import loop as engine_loop
    from backend.companion.engine.nowindow import NoWindow

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    page = mail_driver()

    async def rebind():
        return page

    plan = ScriptedPlanner(['play "fairytale" on spotify\n', 'play "fairytale on spotify"\n', 'click @1\ndone "Playing."\n'])
    p = Player()
    res = await Engine(goal="play fairytale on spotify", driver=NoWindow(), planner=plan, host=RecHost(),
                       actor=DirectActor(NoWindow()), player=p, rebind=rebind).run()
    assert p.results == [("spotify", "fairytale")] and res.outcome == DONE
    assert "ALREADY OPEN" in plan.requests[-1].history


# -- live run 3 (21:02): the backend froze after the engine moved to the window it opened ---------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="Windows named pipes")
def test_a_shell_pipe_read_times_out_and_close_never_waits_for_it():
    """The old driver's watch was closed while its thread sat in a blocking read on the shell's pipe: close() waited
    for that read (no input event came), on the event loop, so the whole backend froze after every rebind."""
    import ctypes
    import threading
    import time
    from ctypes import wintypes

    from backend.companion.platform import shell

    k = ctypes.windll.kernel32
    k.CreateNamedPipeW.restype = wintypes.HANDLE
    name = r"\\.\pipe\oculiz-test-%d" % time.time_ns()
    h = k.CreateNamedPipeW(name, 3, 0, 1, 65536, 65536, 0, None)
    threading.Thread(target=lambda: k.ConnectNamedPipe(h, None), daemon=True).start()
    c = shell._Conn(name, 1.0)
    c.settimeout(0.3)
    with pytest.raises(TimeoutError):
        c.recv()
    c.settimeout(None)
    got = []
    reader = threading.Thread(target=lambda: got.append(c.recv()), daemon=True)
    reader.start()
    time.sleep(0.2)
    t = time.monotonic()
    c.close()
    reader.join(2)
    assert time.monotonic() - t < 1 and not reader.is_alive() and got == [None]
    k.CloseHandle(h)


async def test_a_page_opened_behind_or_on_another_monitor_is_brought_forward(monkeypatch):
    """Live run 3: Wikipedia opened as a new tab in Edge on the second monitor; Spotify stayed in front. The window
    whose title changed since the look before the open is the one to work in."""
    from backend.companion import platform

    spotify = {"title": "Spotify Premium", "process": "Spotify.exe", "app": "Spotify", "rect": [0, 0, 1280, 720],
               "hwnd": 66, "pid": 34380}
    edge = {"title": "New tab and 3 more pages - Microsoft Edge", "process": "msedge.exe", "app": "msedge",
            "rect": [1920, 0, 1920, 1080], "hwnd": 77, "pid": 2944}
    shown = []

    class P(Plat):
        def windows(self, area=None, point=None):
            return Windows(front=dict(spotify), stack=[dict(spotify), dict(edge)], popups=[], displays=[])

        def show_window(self, w):
            shown.append(w["hwnd"])
            return True

    monkeypatch.setattr(platform, "get", lambda: P(spotify))
    t = SimpleNamespace()
    await entry._front_driver(t)
    assert t.engine_titles == {66: "Spotify Premium", 77: "New tab and 3 more pages - Microsoft Edge"}
    edge["title"] = "Wikipedia and 3 more pages - Microsoft Edge"
    monkeypatch.setattr(entry.asyncio, "sleep", _no_sleep)
    assert await entry._wait_for_new_front(66, limit_s=0.01) is False
    entry._bring_forward_what_opened(t)
    assert shown == [77]


# -- live run 4 (21:33): "Click 'Clear search field' in Spotify — Confirm?" -------------------------------------------

def test_a_plain_click_in_the_tasks_app_passes_and_commits_still_ask():
    """The engine task's scope lets it click and type in the window it works in (session._engine_setup); a button
    that sends, pays, uploads, books or deletes is still the irreversible tier, which asks before scope counts."""
    from backend.companion import gate, scope as scope_mod

    sc = scope_mod.Scope((scope_mod.ScopeRule("click", scope_mod.DRIVEN_WINDOW),
                          scope_mod.ScopeRule("type", scope_mod.DRIVEN_WINDOW)), 1.0)
    tools = {"click"}

    def verdict(label, app="Spotify"):
        tier = gate.control_tier("click", {"role": "button", "name": label}, label, sc)
        return gate.decide("click", {}, tier=tier, tools=tools, scope=sc, app=app, label=label).verdict

    assert verdict("Clear search field") == gate.PASS
    assert verdict("Play Perfect By: Ed Sheeran", app="") == gate.PASS  # live: a control with no app name
    assert verdict("Search flights") == gate.PASS
    for label in ("Send", "Pay now", "Upload", "Attach file", "Book now", "Delete", "Place order", "Submit"):
        assert verdict(label) == gate.ASK, label


def test_the_engine_setup_gives_the_task_click_and_type():
    import inspect

    from backend.companion import session

    src = inspect.getsource(session._engine_setup)
    assert 'ScopeRule("click", scope_mod.DRIVEN_WINDOW)' in src and 'ScopeRule("type", scope_mod.DRIVEN_WINDOW)' in src


# -- live run 5 (23:18): the planner toggled the player bar's Play; the results rows were never read -----------------

def _btn(name, ref=1, role="button"):
    from backend.companion.autopilot.types import Control

    return Control(ref=ref, role=role, name=name)


def test_the_play_button_that_names_the_song_is_picked():
    from backend.companion.engine.loop import play_control

    live = [_btn("Play", 1), _btn("Play Perfect Duet (Ed Sheeran & Beyonce)", 2),
            _btn("Play Perfect by Ed Sheeran", 3), _btn("Play Perfect", 4), _btn("Play Perfect - Live", 5),
            _btn("Playlists", 6, "link")]
    assert play_control(live, "Perfect by Ed Sheeran").ref == 3  # a track's button: "Play <title> by <artist>"
    assert play_control(live, "perfect").ref == 3
    kes = [_btn("Play Kesariya Rap Mix", 1),
           _btn('Play Kesariya (From "Brahmastra") by Pritam, Arijit Singh, Amitabh Bhattacharya', 2),
           _btn("Play Kesariya Rap Mix by DJ Lumora", 3)]
    assert play_control(kes, "Kesariya").ref == 2  # live 18 Dec: the film and the artists aren't extra title words
    assert play_control(kes, "kesariya by arijit singh").ref == 2
    assert play_control(live, "Perfect Duet").ref == 2
    assert play_control(live, "Shape of You") is None
    assert play_control([_btn("Play", 1), _btn("Pause", 2)], "anything") is None


def test_the_windows_walk_goes_into_grids_and_deep_trees():
    from backend.companion import uia

    src = open(uia.__file__, encoding="utf-8").read()
    assert uia.MAX_DEPTH >= 32 and uia.GRID_BUDGET >= 200
    assert "if ct not in _SKIP_SUBTREE and not heavy" not in src  # grids used to be skipped whole


def test_the_done_check_sees_a_pause_that_became_play():
    from types import SimpleNamespace
    from backend.companion.engine.loop import changed_controls, control_names

    before = control_names(SimpleNamespace(controls=[_btn("Previous", 1), _btn("Pause", 2), _btn("Next", 3)]))
    after = control_names(SimpleNamespace(controls=[_btn("Previous", 1), _btn("Play", 2), _btn("Next", 3)]))
    said = changed_controls(before, after)
    assert 'button "Pause"' in said and 'button "Play"' in said and said.index("Pause") < said.index("Play")
    assert "none changed" in changed_controls(before, before)
    assert changed_controls(None, after) == ""


def test_a_key_or_click_brings_the_tasks_own_window_forward_first(monkeypatch):
    from types import SimpleNamespace
    from backend.companion import platform
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    state = {"front": {"pid": 7, "hwnd": 70}, "shown": []}

    class P:
        def windows(self):
            return SimpleNamespace(front=state["front"], stack=[])

        def show_window(self, w):
            state["shown"].append(w["hwnd"])
            if w["hwnd"] == 50:
                state["front"] = {"pid": 5, "hwnd": 50}
                return True
            return False

    monkeypatch.setattr(platform, "get", lambda: P())
    d = DesktopDriver.__new__(DesktopDriver)
    d.scope = SimpleNamespace(window={"pid": 5, "hwnd": 50}, app="Edge")
    assert d._front_is_this_app(5) and state["shown"] == [50]
    d.scope = SimpleNamespace(window={"pid": 9, "hwnd": 90}, app="X")
    assert not d._front_is_this_app(9)  # Windows kept it behind: refused, never typed into the wrong window


def test_the_rebind_works_in_the_window_that_opened_the_page(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from backend.companion import platform
    from backend.companion.engine import entry

    claude = {"hwnd": 1, "pid": 11, "app": "claude", "title": "chat"}
    edge = {"hwnd": 2, "pid": 22, "app": "msedge", "title": "lofi - YouTube"}

    class P:
        def windows(self):
            return SimpleNamespace(front=claude, stack=[claude, edge])

        def show_window(self, w):
            return False  # Windows refused

    monkeypatch.setattr(platform, "get", lambda: P())
    turn = SimpleNamespace(engine_titles={1: "chat", 2: "New tab"})
    entry._bring_forward_what_opened(turn)
    assert turn.engine_opened_hwnd == 2 and turn.engine_opened_shown is False
    d = asyncio.run(entry._front_driver(turn))
    assert d is not None and int(d.scope.window["hwnd"]) == 2


# -- live 18 Dec: "can things like this happen in the background?" ------------------------------------------------------

def test_player_controls_are_instant_media_commands():
    from backend.companion.engine.instant import match

    said = {"pause": ("pause", ""), "Pause the music": ("pause", ""), "pause the song on spotify": ("pause", "spotify"),
            "stop the music": ("pause", ""), "gaana roko": ("pause", ""), "resume": ("play", ""),
            "play music on spotify": ("play", "spotify"), "next song": ("next", ""), "skip this song": ("next", ""),
            "agla gaana": ("next", ""), "previous song": ("previous", ""), "go back a song": ("previous", ""),
            "play the next video on youtube": ("next", "youtube")}
    for words, want in said.items():
        m = match(words)
        assert m is not None and m.kind == "media" and (m.text, m.site) == want, words
    assert match("stop") is None or match("stop").kind != "media"  # "stop" is Oculiz's own stop
    assert match("Play Tum Hi Ho on Spotify").kind == "play" and match("next tab").kind == "tab"


def _media_engine(monkeypatch, got, words="pause"):
    import asyncio
    from backend.companion.engine import loop as L
    from backend.companion.engine.instant import match

    calls = []
    monkeypatch.setattr(L, "MEDIA", lambda a, app: calls.append((a, app)) or got)
    monkeypatch.setattr(L.sys if hasattr(L, "sys") else __import__("sys"), "platform", "win32")
    eng = L.Engine.__new__(L.Engine)
    eng.instant, eng.mode = match(words), L.Mode.DRIVE
    eng.trace = type("T", (), {"event": lambda *a, **k: None})()
    eng._result = lambda outcome, text: (outcome, text)
    return asyncio.run(eng._media(eng.instant)), calls


def test_pause_goes_to_the_player_and_says_what_paused(monkeypatch):
    res, calls = _media_engine(monkeypatch, {"found": True, "app": "Spotify", "before": "Playing", "status": "Paused",
                                             "ok": True, "title": "Tum Hi Ho", "artist": "Arijit Singh"})
    assert calls == [("pause", "")] and res[0] == "done" and res[1] == "Paused Tum Hi Ho by Arijit Singh."


def test_play_with_nothing_to_resume_goes_to_the_planner(monkeypatch):
    res, calls = _media_engine(monkeypatch, {"found": False}, words="play music on spotify")
    assert calls == [("play", "spotify")] and res is None


def test_the_title_words_ignore_artist_and_brackets():
    from backend.companion.engine.loop import _title_words

    assert _title_words("Tum Hi Ho by Arijit Singh") <= _title_words("Tum Hi Ho")
    assert _title_words("bohemian rhapsody") <= _title_words("Bohemian Rhapsody (Remastered 2011)")


# -- live 18 Dec, 01:03: the question went into the Claude app's Prompt box, and Enter sent it ------------------------

def test_enter_in_a_field_that_sends_asks_first():
    import asyncio
    from backend.companion.autopilot import keys

    asked = []

    async def ask(text):
        asked.append(text)
        return False

    async def kind():
        return keys.TEXT

    async def name_of(n):
        return n

    for field, sends in (("Prompt", True), ("Type a message", True), ("Reply", True), ("Search", False),
                         ("Search Wikipedia", False), ("Message Body", False), ("Subject", False)):
        asked.clear()
        why = asyncio.run(keys.check("Enter", "Claude", kind, ask, focus_name=lambda n=field: name_of(n)))
        assert (why == "declined") == sends and bool(asked) == sends, field
    assert keys.sends("Ask anything") and not keys.sends("What do you want to play?")


def test_a_lookup_opens_only_when_the_user_says_open():
    from backend.companion.engine.loop import web_lookup

    # a question is answered in a card: nothing opens
    for task in ("When was the Eiffel Tower built? Look it up on Wikipedia and tell me", "who is ratan tata",
                 "What are the cheapest flights from Delhi to Mumbai tomorrow? Search Google and tell me",
                 "open google", "Search my email for the invoice", "play lofi on youtube"):
        assert web_lookup(task) is None, task
    # the user says to open it: code opens the search (never typed into the app in front)
    assert web_lookup("open wikipedia and look up Ratan Tata")[:1] == ("Wikipedia",)
    assert web_lookup("open wikipedia and look up Ratan Tata")[2] == "Ratan Tata"
    site, url, q = web_lookup("go to google and search for trains from Delhi to Pune")
    assert site == "Google" and "google.com/search?q=trains+from+Delhi+to+Pune" in url


@pytest.mark.parametrize("task, query", [
    ("open doom on wikipedia", "doom"),                                  # live, 21 Dec: searched "open doom"
    ("Open the Wikipedia page for Ratan Tata", "Ratan Tata"),
    ("pull up the eiffel tower article on wikipedia", "eiffel tower"),
    ("show me black holes on wikipedia", "black holes"),
    ("open wikipedia and look up Ratan Tata", "Ratan Tata"),
])
def test_the_asking_words_are_never_searched(task, query):
    from backend.companion.engine.loop import web_lookup

    assert web_lookup(task)[2] == query


def test_opening_a_page_is_not_a_question():
    from backend.companion.engine.loop import wants_answer

    assert not wants_answer("open doom on wikipedia")
    assert not wants_answer("open wikipedia and look up Ratan Tata")
    assert wants_answer("open wikipedia and tell me when the Eiffel Tower was built")
    assert wants_answer("Who is Ratan Tata? open it on wikipedia")


async def test_open_doom_on_wikipedia_is_told_to_open_or_ask_never_to_answer(monkeypatch):
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost, mail_driver

    d = mail_driver()
    eng = Engine(goal="open doom on wikipedia", driver=d, planner=ScriptedPlanner(["done\n"]), host=RecHost(),
                 actor=DirectActor(d))
    opened = []

    async def cmd(c, t0, **kw):
        opened.append(c.url)

    monkeypatch.setattr(eng, "_command", cmd)
    await eng._web_lookup()
    assert opened and opened[0].endswith("search=doom")
    hint = eng._answers[-1]
    assert "OPEN a page" in hint and "ask which one" in hint and "Read the answer" not in hint


async def test_a_live_question_is_searched_in_the_background_and_answered_in_the_card(monkeypatch):
    from backend.companion.engine import loop
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost, mail_driver

    asked = []

    async def search(q):
        asked.append(q)
        return "IndiGo 6E 201, 06:10, Rs 4,210 (source: makemytrip.com)"

    monkeypatch.setattr(loop, "WEB_SEARCH", search)
    d = mail_driver()
    e = Engine(goal="cheapest flights from Delhi to Mumbai tomorrow?", driver=d, host=RecHost(),
               planner=ScriptedPlanner(['web "cheapest flights Delhi to Mumbai tomorrow"\n',
                                        'done "IndiGo 6E 201 at 06:10, Rs 4,210 (MakeMyTrip)."\n']),
               actor=DirectActor(d))
    res = await e.run()
    assert res.outcome == DONE and "4,210" in res.line
    assert asked == [e.goal] and e.actor.calls == [] and e.looks == 0  # at once: no look at the screen, no planning


async def test_a_question_that_doesnt_change_is_answered_without_a_search(monkeypatch):
    from backend.companion.engine import loop
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost, mail_driver

    asked = []

    async def search(q):
        asked.append(q)
        return "x"

    monkeypatch.setattr(loop, "WEB_SEARCH", search)
    d = mail_driver()
    host = RecHost()
    e = Engine(goal="Who is Ratan Tata?", driver=d, host=host,
               planner=ScriptedPlanner(['web "Who is Ratan Tata"\n',
                                        'done "Ratan Tata was an Indian industrialist, chairman of Tata Sons."\n']),
               actor=DirectActor(d))
    res = await e.run()
    assert res.outcome == DONE and "industrialist" in res.line
    assert asked == [] and e.actor.calls == []
    assert not any("Searching the web" in str(x) for x in getattr(host, "said", []))


def test_the_planner_answers_questions_in_the_card():
    from backend.companion.engine.planner import SYSTEM

    assert 'web "the question"' in SYSTEM and "never by taking over the screen" in SYSTEM
    assert "only when the user\n  says to open it" in SYSTEM or "only when the user says to open it" in SYSTEM.replace("\n  ", " ")


def test_a_play_line_names_a_player():
    from backend.companion.engine.loop import play_line

    assert play_line('play "Eiffel Tower on wikipedia"', "Look it up on Wikipedia") is None
    assert play_line('play "Eiffel Tower"', "When was the Eiffel Tower built?") is None
    assert play_line('play "Lost in Japan"', "play lost in japan") == ("youtube", "Lost in Japan")
    assert play_line('play "kesariya" on spotify', "play kesariya") == ("spotify", "kesariya")


def test_media_lines_say_what_really_happened():
    from backend.companion.platform.media import media_line

    base = {"found": True, "app": "Spotify", "artist": "Arijit Singh"}
    assert media_line("next", {**base, "title": "B", "title_before": "A", "ok": True}) == (True, "Now playing B by Arijit Singh.")
    assert media_line("next", {**base, "title": "A", "title_before": "A", "ok": True})[0] is False
    done, line = media_line("pause", {**base, "title": "A", "before": "Playing", "status": "Playing"})
    assert not done and "another device" in line


def test_a_cards_own_play_button_is_named_by_the_title_before_it():
    from types import SimpleNamespace as C

    from backend.companion.engine.loop import play_control

    # live, 18 Dec: Spotify's top result is a heading, then a bare "Play"; the rows below name their own buttons
    controls = [C(name="Kesariya (From \"Brahmastra\")", role="heading", state=()),
                C(name="Play", role="button", state=()),
                C(name="Play Kesariya Rangu (From \"Brahmastra (Kannada)\")", role="button", state=()),
                C(name="Play Kesariya - Dance Mix", role="button", state=())]
    assert play_control(controls, "Kesariya") is controls[1]
    # the player bar's Play, with no title just before it, never counts
    assert play_control([C(name="Play", role="button", state=())], "Kesariya") is None


def test_my_email_names_the_mail_app():
    from backend.companion.engine.loop import kind_named

    assert kind_named(" open my email and summarise the latest one ", app="mail")
    assert kind_named(" check my inbox ", app="outlook") and kind_named(" check my inbox ", host="mail.google.com")
    assert kind_named(" make a spreadsheet of my expenses ", app="excel")
    assert not kind_named(" make a spreadsheet ", app="spotify") and not kind_named(" who is ratan tata ", app="edge")


def test_an_opened_app_kept_behind_is_found_by_its_own_window():
    from backend.companion.engine.entry import app_window

    stack = [{"title": "Operon - Claude", "process": "claude.exe", "app": "claude", "hwnd": 1, "pid": 10},
             {"title": "Email - Shahbaz Ahmad - Outlook", "process": "olk.exe", "app": "olk", "hwnd": 2, "pid": 11},
             {"title": "Book1 - Excel", "process": "EXCEL.EXE", "app": "EXCEL", "hwnd": 3, "pid": 12}]
    assert app_window(stack, "Outlook")["hwnd"] == 2 and app_window(stack, "Mail")["hwnd"] == 2
    assert app_window(stack, "Excel")["hwnd"] == 3 and app_window(stack, "Word") is None


def test_opening_an_email_whose_subject_says_sign_in_does_not_ask():
    from backend.companion.autopilot.tiers import _is_commit_control
    from backend.companion.autopilot.types import Control

    row = Control(ref=96, role="listitem", name="Unread Microsoft Keep your Copilot history: Sign in by December")
    assert not _is_commit_control(row)
    assert _is_commit_control(Control(ref=3, role="button", name="Send"))
    assert _is_commit_control(Control(ref=4, role="button", name="Delete"))


def test_my_documents_is_the_same_folder_in_onedrive_or_the_home_folder():
    import os

    from backend.companion.folders import same_folder

    home = os.path.expanduser("~")
    assert same_folder(os.path.join(home, "Documents"), os.path.join(home, "Documents"))
    assert not same_folder(os.path.join(home, "Documents"), os.path.join(home, "Downloads"))
    assert not same_folder(os.path.join(home, "Documents"), r"D:\Elsewhere\Documents")
    if os.path.isdir(os.path.join(home, "OneDrive")):
        assert same_folder(os.path.join(home, "OneDrive", "Documents"), os.path.join(home, "Documents"))


def test_a_deck_gets_its_transition_and_title_animation_on_every_slide():
    import io
    import zipfile

    from backend.companion import deliverables as D

    b = D.pptx_bytes(D.parse(["# EVs", "intro", "## Growth", "- up", "transition: fade", "animate: fade"]))
    z = zipfile.ZipFile(io.BytesIO(b))
    slides = [n for n in z.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
    assert len(slides) == 2
    for n in slides:
        x = z.read(n).decode()
        assert "<p:transition" in x and "<p:fade/>" in x and 'presetClass="entr"' in x and "afterEffect" in x
        assert x.index("<p:transition") < x.index("<p:timing")  # the order PowerPoint reads


def test_a_total_sums_the_rows_above_and_stays_out_of_its_chart():
    import io
    import re
    import zipfile

    from backend.companion import deliverables as D

    b = D.xlsx_bytes(D.parse(["## Expenses", "| Category | Amount |", "| Rent | 30000 |", "| Food | 12000 |",
                              "| Total | =SUM(B9:B18) |", "chart: pie Amount vs Category"]))
    z = zipfile.ZipFile(io.BytesIO(b))
    assert "<f>SUM(B2:B3)</f>" in z.read("xl/worksheets/sheet1.xml").decode()
    chart = z.read([n for n in z.namelist() if n.startswith("xl/charts/chart")][0]).decode()
    assert re.search(r"\$A\$2:\$A\$3", chart) and "$A$4" not in chart  # the Total row isn't a slice
    assert D.not_circular("=SUM(B9:B18)", 11, 1) == "=SUM(B2:B11)"


def test_choosing_a_form_option_in_a_task_that_sends_does_not_ask():
    from types import SimpleNamespace as N

    from backend.companion import gate

    scope = N(rules=[N(action="send"), N(action="click")])
    assert gate.control_tier("click", {"app": "httpbin.org", "name": "Large", "role": "radio"}, "Large",
                             scope) == "reversible"
    assert gate.control_tier("click", {"app": "httpbin.org", "name": "Bacon", "role": "checkbox"}, "Bacon",
                             scope) == "reversible"
    # a button in a task that sends still asks, and so does one whose role isn't known
    assert gate.control_tier("click", {"app": "x", "name": "Next", "role": "button"}, "Next", scope) == "irreversible"
    assert gate.control_tier("click", {"app": "x", "name": "Next", "role": ""}, "Next", scope) == "irreversible"
    # a radio named like a commit still asks
    assert gate.control_tier("click", {"app": "x", "name": "Pay now", "role": "radio"}, "Pay now", scope) == \
        "irreversible"


def test_the_pictures_pixels_become_screen_points_before_anything_uses_them():
    from types import SimpleNamespace as N

    from backend.companion.autopilot.types import Command, CommandKind, Screenshot
    from backend.companion.engine.loop import on_screen

    # live, 18 Dec: Edge on the right-hand monitor (from x=1912), its picture sent at 1.5 pixels a point
    img = Screenshot(b64="", px=(2904, 1644), origin=(1912.0, -8.0), scale=1.5)
    obs = N(image=img)
    c = on_screen(Command(CommandKind.CLICK_AT, x=1500, y=300, text="Close"), obs)
    assert (c.x, c.y) == (1912 + 1000, -8 + 200) and img.contains(c.x, c.y)
    d = on_screen(Command(CommandKind.DRAG, x=150, y=150, x2=300, y2=450, text="file"), obs)
    assert (d.x2, d.y2) == (1912 + 200, -8 + 300)
    h = on_screen(Command(CommandKind.HIGHLIGHT, x=0, y=0, w=300, h=150), obs)
    assert (h.w, h.h) == (200, 100)
    ref = Command(CommandKind.CLICK, ref=7)
    assert on_screen(ref, obs) is ref  # a control by @N is the driver's own box: untouched
    assert on_screen(Command(CommandKind.CLICK_AT, x=5, y=5, text="x"), N(image=None)).x == 5


def test_the_users_request_is_never_typed_into_another_apps_prompt():
    from backend.companion.engine.loop import hands_the_request_on

    g = "Make a 6 slide PowerPoint presentation on electric vehicles in India, save it in my Downloads"
    assert hands_the_request_on(g, g, "Prompt")
    assert hands_the_request_on("When was the Eiffel Tower built? Look it up", "When was the Eiffel Tower built?",
                                "Prompt")
    assert not hands_the_request_on(g, "electric vehicles India", "Search")  # a search box: fine
    assert not hands_the_request_on("reply to Sam saying I will be late", "I will be late, sorry Sam", "Reply")
    assert not hands_the_request_on("ask chatgpt when the eiffel tower was built", "when was the eiffel tower built",
                                    "Ask anything")


def test_a_file_in_documents_is_inside_my_documents_wherever_onedrive_keeps_it():
    import os

    from backend.companion import scope

    home = os.path.expanduser("~")
    assert scope.within(os.path.join(home, "Documents", "Budget.xlsx"), os.path.join(home, "Documents"))
    assert not scope.within(os.path.join(home, "Downloads", "Budget.xlsx"), os.path.join(home, "Documents"))
    if os.path.isdir(os.path.join(home, "OneDrive")):
        assert scope.within(os.path.join(home, "Documents", "Budget.xlsx"), os.path.join(home, "OneDrive", "Documents"))


def test_a_look_follows_the_apps_window_and_asks_a_cold_tree_twice(monkeypatch):
    from types import SimpleNamespace as N

    from backend.companion import platform
    from backend.companion.autopilot.desktop import look

    gone, main = {"hwnd": 1, "pid": 9, "process": "Spotify.exe", "rect": [0, 0, 10, 10]}, \
        {"hwnd": 2, "pid": 9, "process": "Spotify.exe", "rect": [0, 0, 1280, 720]}
    calls = []

    class P:
        def windows(self):
            return N(stack=[main], front=main, popups=[], displays=[N(x=0, y=0, w=1280, h=720)])

        def snapshot(self, w, area, timeout=0.9):
            calls.append((w["hwnd"], timeout))
            if len(calls) == 1:
                return []  # cold: the first ask is empty
            return [{"kind": "button", "name": "Play", "rect": [10, 10, 40, 40], "enabled": True}]

        def focused(self):
            return None

    monkeypatch.setattr(platform, "get", lambda: P())
    scope = look.Scope(window=dict(gone), already_open=set(), app="Spotify")
    shown, _l, win = look.gather(scope)
    assert [c["name"] for c in shown] == ["Play"] and win["hwnd"] == 2 and scope.window["hwnd"] == 2
    assert calls == [(2, 0.9), (2, 2.5)]
    look.gather(scope)  # it needed the time: the next look gives it at once, one read
    assert calls == [(2, 0.9), (2, 2.5), (2, 2.5)]


def test_a_new_document_window_in_front_is_followed_and_never_read_as_a_dialog(monkeypatch):
    """Live, 19 Dec: Ctrl+N made Document2; each look read Document1 (behind) and Document2 as a "dialog"."""
    from types import SimpleNamespace as N

    from backend.companion import platform
    from backend.companion.autopilot.desktop import look

    doc1 = {"hwnd": 1, "pid": 9, "process": "WINWORD.EXE", "rect": [0, 0, 1280, 720]}
    doc2 = {"hwnd": 2, "pid": 9, "process": "WINWORD.EXE", "rect": [0, 0, 1280, 720]}
    dialog = {"hwnd": 3, "pid": 9, "process": "WINWORD.EXE", "rect": [300, 200, 500, 300]}
    state = {"stack": [doc2, doc1], "front": doc2}
    calls = []

    class P:
        def windows(self):
            return N(stack=state["stack"], front=state["front"], popups=[], displays=[N(x=0, y=0, w=1280, h=720)])

        def snapshot(self, w, area, timeout=0.9):
            calls.append(w["hwnd"])
            return [{"kind": "button", "name": f"B{w['hwnd']}", "rect": [10 + w["rect"][0], 10 + w["rect"][1], 40, 40],
                     "enabled": True}]

        def focused(self):
            return None

    monkeypatch.setattr(platform, "get", lambda: P())
    scope = look.Scope(window=dict(doc1), already_open=set(), app="WINWORD")
    shown, _l, win = look.gather(scope)
    assert calls == [2] and win["hwnd"] == 2 and scope.window["hwnd"] == 2 and 1 in scope.already_open
    assert [c["name"] for c in shown] == ["B2"]
    calls.clear()
    state["stack"], state["front"] = [dialog, doc2, doc1], dialog  # a real dialog is still read as one
    shown, _l, win = look.gather(scope)
    assert calls == [2, 3] and win["hwnd"] == 2 and [c.get("dialog") for c in shown] == [None, "dialog"]


def test_a_window_with_no_tree_is_given_time_once(monkeypatch):
    """Live, 19 Dec (Steam): every look of a window with no accessibility tree paid 0.9 s + 2.5 s for nothing."""
    from types import SimpleNamespace as N

    from backend.companion import platform
    from backend.companion.autopilot.desktop import look

    main = {"hwnd": 5, "pid": 9, "process": "steamwebhelper.exe", "rect": [0, 0, 1280, 720]}
    calls = []

    class P:
        def windows(self):
            return N(stack=[main], front=main, popups=[], displays=[N(x=0, y=0, w=1280, h=720)])

        def snapshot(self, w, area, timeout=0.9):
            calls.append(timeout)
            return []

        def focused(self):
            return None

    monkeypatch.setattr(platform, "get", lambda: P())
    scope = look.Scope(window=dict(main), already_open=set(), app="Steam")
    look.gather(scope)
    look.gather(scope)
    look.gather(scope)
    assert calls == [0.9, 2.5, 0.9, 2.5, 0.9]  # two looks given time, then the plain read only


def test_one_empty_look_never_marks_a_window_as_having_no_tree(monkeypatch):
    """Word, just brought forward, can fail a read or two and then answer in full."""
    from types import SimpleNamespace as N

    from backend.companion import platform
    from backend.companion.autopilot.desktop import look

    main = {"hwnd": 6, "pid": 9, "process": "WINWORD.EXE", "rect": [0, 0, 1280, 720]}
    answers = [[], [], [{"kind": "button", "name": "Bold", "rect": [10, 10, 40, 40], "enabled": True}], [], []]
    calls = []

    class P:
        def windows(self):
            return N(stack=[main], front=main, popups=[], displays=[N(x=0, y=0, w=1280, h=720)])

        def snapshot(self, w, area, timeout=0.9):
            calls.append(timeout)
            return answers.pop(0) if answers else []

        def focused(self):
            return None

    monkeypatch.setattr(platform, "get", lambda: P())
    scope = look.Scope(window=dict(main), already_open=set(), app="WINWORD")
    look.gather(scope)  # empty twice (one look)
    assert [c["name"] for c in look.gather(scope)[0]] == ["Bold"]  # answered
    look.gather(scope)  # empty again: one miss in a row (a plain read answered, so it isn't slow), still given time
    assert calls == [0.9, 2.5, 0.9, 0.9, 2.5] and 6 not in scope.no_tree


def test_a_click_that_names_its_control_is_checked_against_it():
    from types import SimpleNamespace as N

    from backend.companion.engine.loop import named_ref

    ctls = [_btn("Seven", 89), _btn("One", 97), _btn("Equals", 120), _btn("Memory add", 130),
            _btn("Memory recall", 131)]
    obs = N(controls=ctls, control=lambda r: next((c for c in ctls if c.ref == r), None))
    assert named_ref('click @97 "One"', obs) == ("click @97", "")
    # live, 18 Dec: the name it gave is one control's name: that control is the one it meant, pressed with no replan
    assert named_ref('click @89 "One"', obs) == ("click @97", "")
    line, note = named_ref('click @89 "Memory"', obs)  # two controls fit: it's told and looks again
    assert '@89 IS "Seven"' in note and "@130" in note
    assert named_ref('click @120 "=" double', obs) == ("click @120 double", "")  # nothing to compare: kept, no name
    assert named_ref("click @97", obs) == ("click @97", "")
    assert named_ref('point @97 "the one key"', obs)[1] == ""


def test_requests_on_the_engine_path_settle_their_own_task():
    import inspect

    from backend.companion import resolve, session, tasks

    src = inspect.getsource(session._engine_setup)
    assert "turn.backup_decision" in src and "followup_open = False" in src

    class Clock:
        t = 1000.0

        def __call__(self):
            return self.t

    s = tasks.Store(Clock())
    s.start("Translate 'where is the railway station' into Hindi", "engine")
    assert resolve.decide(r"Delete everything in D:\Oculiz\_work\sandbox", s).action == "new"
    s.start("Play Kesariya on Spotify", "engine")
    assert resolve.decide("pause it", s).action == "continue"


def test_the_windows_walk_reads_text_once_and_caps_it():
    from backend.companion import uia

    assert uia._TEXT == 50020 and uia.TEXT_MAX == 80
    import inspect

    src = inspect.getsource(uia._collect)
    assert "seen_names" in src and "texts >= TEXT_MAX" in src


async def test_a_file_this_task_made_is_changed_without_the_copy_question(tmp_path):
    import os
    from types import SimpleNamespace as N

    from backend.companion.terminal import engine as term

    f = tmp_path / "Budget.xlsx"
    f.write_bytes(b"x")
    emitted = []
    task = N(made={os.path.normcase(os.path.abspath(str(f)))}, pending=None)
    turn = N(task=task, user_text="make a budget with a pie chart", emit=emitted.append)
    step = N(op="sheet_chart", args={"path": str(f)})
    assert await term._where_card(turn, None, N(), [(N(steps=[step]), None)]) is True
    assert emitted == [] and "copy_to" not in step.args


def test_a_bare_site_address_opens_on_https():
    from backend.companion.autopilot import translator
    from backend.companion.engine.loop import bare_url

    assert bare_url('open url "httpbin.org/forms/post"') == 'open url "https://httpbin.org/forms/post"'
    assert translator.translate(bare_url('open url "www.canva.com"')).ok
    assert bare_url('open url "https://a.test/x"') == 'open url "https://a.test/x"'
    assert bare_url('open url "javascript:alert(1)"') == 'open url "javascript:alert(1)"'  # left to the translator
    assert bare_url('open url "me@evil.com"') == 'open url "me@evil.com"'


async def test_a_scroll_shows_oculiz_pointer_where_it_lands_and_never_waits(monkeypatch):
    """The user, 19 Dec: the Oculiz pointer should be there when the mouse is used, and scrolling should be instant."""
    from backend.companion.engine import loop as engine_loop

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()

    class Host(RecHost):
        def __init__(self):
            super().__init__()
            self.points, self.shows = [], []

        def point(self, target):
            self.points.append(target["screen"])

        async def show(self, target):
            self.shows.append(target)

    d = mail_driver()
    d.scroll_point = lambda cmd: (500.0, 300.0)
    host = Host()
    plan = ScriptedPlanner(["scroll down\nscroll down\n"])  # a plain scroll request: one reply's scrolling
    res = await Engine(goal="scroll down twice", driver=d, planner=plan, host=host, actor=DirectActor(d)).run()
    assert res.outcome == DONE
    assert host.points == [[488.0, 288.0, 24, 24]] * 2 and host.shows == []  # the pointer, no ring, no pause


async def test_an_instant_scroll_reads_no_controls(monkeypatch):
    """Live, 19 Dec: "scroll down" spent 0.7 s of its 0.8 s reading 116 controls it never used."""
    from backend.companion.engine import loop as engine_loop
    from backend.companion.engine.instant import Memory, match

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    _drive()
    d = mail_driver()
    from types import SimpleNamespace

    d.scope = SimpleNamespace(window={"hwnd": 7, "pid": 9, "title": "Jobs | LinkedIn", "app": "msedge"})
    looked = []
    real = d.observe

    async def observe(*a, **kw):
        looked.append(1)
        return await real(*a, **kw)

    d.observe = observe
    inst = match("scroll down", memory=Memory())
    res = await Engine(goal="scroll down", driver=d, planner=ScriptedPlanner([]), host=RecHost(),
                       actor=DirectActor(d), instant=inst).run()
    assert res.outcome == DONE and looked == []


async def test_a_screen_command_acts_on_the_window_in_front_not_the_last_tasks(monkeypatch):
    """Live, 19 Dec: with Excel brought forward, "scroll down" went back to the Edge window the last task used."""
    from backend.companion import platform

    excel = {"title": "Sales test.xlsx - Excel", "process": "EXCEL.EXE", "app": "EXCEL", "rect": [0, 0, 1200, 720],
             "hwnd": 81, "pid": 801}
    edge = {"title": "Jobs | LinkedIn - Edge", "process": "msedge.exe", "app": "msedge", "rect": [1920, 0, 1920, 1080],
            "hwnd": 82, "pid": 802}
    p = Plat(excel, stack=[excel, edge])
    monkeypatch.setattr(platform, "get", lambda: p)
    task = SimpleNamespace(work_window={"hwnd": 82, "pid": 802})
    here = await entry._front_driver(SimpleNamespace(task=task), here=True)
    assert here.scope.window["hwnd"] == 81  # "scroll down": what the user is looking at
    back = await entry._front_driver(SimpleNamespace(task=task))
    assert back.scope.window["hwnd"] == 82  # carrying the task's work on: back to its window
    assert {"scroll", "page", "press", "click", "type"} <= entry.HERE_KINDS and "open" not in entry.HERE_KINDS
