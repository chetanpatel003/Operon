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

    async def run(self, what):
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

    assert 'open app "Name"' in SYSTEM and "MediaPlayPause" in SYSTEM and "not signed in" in SYSTEM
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
