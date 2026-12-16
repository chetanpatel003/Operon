"""F2: reuse the tab. A page already showing in the user's browser comes to the front instead of opening again,
for act()'s open_url (engine, Autopilot, play) and Files' opener, across a task's follow-ups. macOS reads each browser
window's page through Accessibility; Windows uses the window Oculiz opened, while its title is unchanged. Fakes only;
made-up names."""

from __future__ import annotations

import pytest

from backend.companion import tab_reuse
from backend.companion.tab_reuse import page_key, same_page


@pytest.fixture(autouse=True)
def clean():
    tab_reuse.OPENED.clear()
    yield
    tab_reuse.OPENED.clear()


# -- the same page ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("a,b,same", [
    ("https://open.spotify.com/search/Lumora%20Song", "https://open.spotify.com/search/lumora song", True),
    ("https://www.youtube.com/results?search_query=lumora+song", "https://youtube.com/results?search_query=Lumora%20Song&sp=x", True),
    ("https://www.youtube.com/results?search_query=lumora", "https://www.youtube.com/results?search_query=zephyr", False),
    ("https://example.com/docs/", "https://example.com/docs#top", True),
    ("https://example.com/item?id=1", "https://example.com/item?id=2", False),
    ("https://m.example.com/a", "https://www.example.com/a", True),
    ("https://example.com/a", "https://example.com/b", False),
    ("https://a.example.com/x", "https://b.example.com/x", False),
    ("file:///x", "file:///x", False),
])
def test_same_page(a, b, same):
    assert same_page(a, b) is same


# -- fakes for both OSes ------------------------------------------------------------------------------------------------

class Wins:
    def __init__(self, stack):
        self.stack = stack
        self.front = stack[0] if stack else {}


class P:
    """A platform: browser windows front to back, each one's page (macOS) or none (Windows), and what was shown."""

    def __init__(self, stack, pages=None):
        self.stack, self.pages, self.shown = stack, pages or {}, []

    def windows(self, area=None, point=None):
        return Wins(self.stack)

    def browser_page(self, window, enable=False):
        u = self.pages.get(window.get("hwnd"))
        return {"url": u} if u else None

    def show_window(self, window):
        self.shown.append(window.get("hwnd"))
        return True


CHROME = {"hwnd": 1, "pid": 10, "bundle_id": "com.google.Chrome", "title": "Lumora Song - Search"}
CHROME2 = {"hwnd": 2, "pid": 10, "bundle_id": "com.google.Chrome", "title": "Other"}
EDGE_WIN = {"hwnd": 7, "pid": 70, "process": "msedge", "title": "Lumora Song - Search - Microsoft Edge"}
NOTES = {"hwnd": 9, "pid": 90, "bundle_id": "com.apple.Notes", "title": "Notes"}
SEARCH = "https://open.spotify.com/search/Lumora%20Song"


def test_macos_a_tab_already_on_the_page_is_shown_not_opened_again():
    p = P([NOTES, CHROME], {1: "https://open.spotify.com/search/lumora song"})
    assert tab_reuse.reuse(SEARCH, get=lambda: p) is True and p.shown == [1]


def test_macos_a_different_page_or_a_window_behind_another_of_its_browser_opens_as_before():
    p = P([CHROME], {1: "https://open.spotify.com/search/zephyr"})
    assert tab_reuse.reuse(SEARCH, get=lambda: p) is False and p.shown == []
    p = P([CHROME2, CHROME], {1: SEARCH})  # the page is in Chrome's second window: activating Chrome wouldn't show it
    assert tab_reuse.reuse(SEARCH, get=lambda: p) is False


def test_windows_the_window_oculiz_opened_is_reused_while_its_title_is_unchanged():
    p = P([EDGE_WIN])  # Windows: no page address can be read
    tab_reuse.note_opened(SEARCH, get=lambda: p, sleep=lambda s: None, wait=True)
    assert tab_reuse.reuse("https://open.spotify.com/search/lumora song", get=lambda: p) is True and p.shown == [7]
    p.stack = [dict(EDGE_WIN, title="Something else - Microsoft Edge")]  # the user moved on in that tab
    assert tab_reuse.reuse(SEARCH, get=lambda: p) is False


def test_windows_a_different_page_still_opens():
    p = P([EDGE_WIN])
    tab_reuse.note_opened(SEARCH, get=lambda: p, sleep=lambda s: None, wait=True)
    assert tab_reuse.reuse("https://open.spotify.com/search/zephyr", get=lambda: p) is False


def test_not_a_browser_or_no_show_window_never_reuses():
    p = P([NOTES], {9: SEARCH})
    assert tab_reuse.reuse(SEARCH, get=lambda: p) is False

    class NoShow(P):
        show_window = None

    q = NoShow([CHROME], {1: SEARCH})
    assert tab_reuse.reuse(SEARCH, get=lambda: q) is False


# -- act()'s open_url (the engine, Autopilot, the play lane) ------------------------------------------------------------

class Host:
    def __init__(self):
        self.opened = []

    def open_url(self, url):
        self.opened.append(url)


async def test_a_follow_up_open_of_the_same_search_page_makes_no_new_tab(monkeypatch):
    from backend.companion import act, platform
    from tests.test_desktop_driver import Turn

    p = P([CHROME], {})
    monkeypatch.setattr(platform, "get", lambda: p)
    monkeypatch.setattr(tab_reuse, "note_opened", lambda url, get=None, **k: tab_reuse.OPENED.append(
        {"key": page_key(url), "at": __import__("time").time(), "window": dict(CHROME), "title": CHROME["title"]}))
    host, turn = Host(), Turn()
    turn.profile = "play"
    r1 = await act.act(turn, host, act.Action("open_url", {"url": SEARCH}), profile="play")
    assert r1.status == "ok" and host.opened == [SEARCH]
    # the follow-up turn: the same search page
    r2 = await act.act(turn, host, act.Action("open_url", {"url": "https://open.spotify.com/search/lumora song"}),
                       profile="play")
    assert r2.status == "ok" and r2.detail.get("reused") is True and host.opened == [SEARCH] and p.shown == [1]
    # a different page still opens
    r3 = await act.act(turn, host, act.Action("open_url", {"url": "https://open.spotify.com/search/zephyr"}),
                       profile="play")
    assert r3.status == "ok" and len(host.opened) == 2
    steps = [s["result"] for s in turn.tr.rec["steps"] if s["cmd"] == "open_url"
             and s["result"] in ("opened", "reused_tab")]  # (the gate's own asked rows come first, as always)
    assert steps == ["opened", "reused_tab", "opened"]


# -- Files' opener --------------------------------------------------------------------------------------------------------

def test_files_opener_reuses_the_tab_too(monkeypatch):
    from backend.companion import platform
    from backend.companion.platform import opener

    p = P([CHROME], {1: SEARCH})
    monkeypatch.setattr(platform, "get", lambda: p)
    ran = []
    monkeypatch.setattr(opener, "_run", lambda args, **k: ran.append(args))
    out = opener.open_url(SEARCH, "mac")
    assert out["reused"] is True and ran == [] and p.shown == [1]
    monkeypatch.setattr(tab_reuse, "note_opened", lambda *a, **k: None)
    out = opener.open_url("https://example.com/new", "mac")
    assert "reused" not in out and ran and ran[0][-1] == "https://example.com/new"
    assert opener.open_url(SEARCH, "mac", app="Safari").get("reused") is None  # a named app: as asked


def test_the_platform_layer_has_show_window_everywhere():
    from backend.companion.platform import base, fake, mac, win

    for cls in (mac.MacPlatform, win.WinPlatform, fake.FakePlatform, base.NoPlatform):
        assert callable(getattr(cls, "show_window", None)), cls
    assert base.NoPlatform().show_window({"hwnd": 1}) is False
