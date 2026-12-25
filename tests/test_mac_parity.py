"""The Mac's half of the 23 Dec fixes: the clipboard, the whole address, Paste in a right-click menu, a new file, and
clicks and keys that go to the task's own window. Everything here is faked: no real clipboard, window or app."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from backend.companion import ax, escalate, macos, platform, session
from backend.companion.autopilot import errors
from backend.companion.autopilot.types import Command, CommandKind, Lane
from backend.companion.engine import clip
from backend.companion.engine.safety import Safety
from backend.companion.escalate import Look
from backend.companion.platform.base import Windows
from tests.test_uix_own_browser import WIN, FakeBrowser, _driver


# -- 2: the clipboard ----------------------------------------------------------------------------------------------
class Pasteboard:
    def __init__(self, busy: int = 0, keeps: str | None = None):
        self.busy, self.keeps, self.cleared, self.text = busy, keeps, 0, "old"

    def clearContents(self):
        self.cleared += 1
        self.text = None

    def setString_forType_(self, text, kind):
        if self.busy:
            self.busy -= 1
            return False
        self.text = self.keeps if self.keeps is not None else text
        return True

    def stringForType_(self, kind):
        return self.text


def _board(monkeypatch, pb):
    monkeypatch.setattr(macos, "_pasteboard", lambda: pb)
    monkeypatch.setattr(macos, "CLIPBOARD_WAIT_S", 0)
    return pb


def test_the_clipboard_is_cleared_then_set_and_read_back(monkeypatch):
    pb = _board(monkeypatch, Pasteboard())
    assert macos.set_clipboard("https://a.example/x") and pb.cleared == 1
    assert macos.get_clipboard() == "https://a.example/x"


def test_a_busy_clipboard_is_tried_again(monkeypatch):
    pb = _board(monkeypatch, Pasteboard(busy=2))
    assert macos.set_clipboard("x") and pb.cleared == 3


def test_a_clipboard_that_holds_something_else_is_not_a_yes(monkeypatch):
    pb = _board(monkeypatch, Pasteboard(keeps="another app's"))
    assert macos.set_clipboard("x") is False and pb.cleared == macos.CLIPBOARD_TRIES


def test_tests_never_reach_the_real_clipboard():
    assert macos._pasteboard() is None and macos.get_clipboard() is None and macos.set_clipboard("x") is False


# -- 3 and 4: accessibility reads ----------------------------------------------------------------------------------
class El:
    def __init__(self, role, parent=None, **attrs):
        self.a = {"AXRole": role, "AXParent": parent, **attrs}


# Another app's process: never this run's or its parent's, which ax.py takes for Oculiz's own and doesn't read (bug 73: a
# run whose parent has gone belongs to process 1, the number these tests used).
OTHER_APP = max(os.getpid(), os.getppid()) + 1


@pytest.fixture
def tree(monkeypatch):
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.a.get(name))
    monkeypatch.setattr(ax, "_read", lambda el: dict(el.a))


LONG = "https://www.amazon.in/Inner-Game-Tennis/dp/1035046547/ref=sr_1_1?crid=ABCDEF&keywords=inner+game"


def test_the_whole_address_is_read_from_the_box_around_the_point(tree, monkeypatch):
    piece = El("AXStaticText", El("AXGroup", El("AXTextField", AXValue=LONG)), AXValue="amazon.in")
    monkeypatch.setattr(ax, "_element_at_point", lambda x, y: (piece, OTHER_APP))
    assert ax._value_at(1, 1) == LONG


def test_a_password_box_around_the_point_is_never_read(tree, monkeypatch):
    piece = El("AXStaticText", El("AXTextField", AXSubrole="AXSecureTextField", AXValue="pw"), AXValue="pw")
    monkeypatch.setattr(ax, "_element_at_point", lambda x, y: (piece, OTHER_APP))
    assert ax._value_at(1, 1) is None


def test_the_open_pages_address_is_its_link():
    assert clip.page_link(SimpleNamespace(lane=Lane.WEB, where=LONG)) == LONG
    assert clip.page_link(SimpleNamespace(lane=Lane.DESKTOP, where=LONG)) == ""
    assert clip.page_link(SimpleNamespace(lane=Lane.WEB, where="file:///Users/demo/x.html")) == ""


@pytest.mark.mac_only
def test_a_right_click_menu_is_found_from_a_point_inside_its_window(tree, monkeypatch):
    import ApplicationServices

    menu = El("AXMenu")
    hits = iter([(0, El("AXGroup")), (0, El("AXMenuItem", menu, AXTitle="Paste"))])  # a separator, then an item
    monkeypatch.setattr(ApplicationServices, "AXUIElementCopyElementAtPosition", lambda *a: next(hits))
    assert ax._menu_in(object(), (100, 100, 200, 300)) is menu
    assert ax._menu_in(object(), None) is None


# -- 5: a new file ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("words, doc", [
    ("make an excel sheet of these numbers and save as Sales Test 5", ""),
    ("add a total column", "/Users/demo/Sales Test 4.xlsx"),
])
def test_a_new_file_never_works_in_the_open_workbook(monkeypatch, words, doc):
    from backend.companion.engine import entry
    from backend.companion.platform import office

    path = "/Users/demo/Sales Test 4.xlsx"
    monkeypatch.setattr(office, "front", lambda: path)
    monkeypatch.setattr(office, "documents", lambda: [path])
    monkeypatch.setattr(entry, "_names_another_window", lambda w: False)
    assert session._front_document(words) == doc
    assert session._front_document() == path


# -- 7a: the task's own window --------------------------------------------------------------------------------------
MINE = {"hwnd": 7, "pid": 70, "rect": [0, 0, 1000, 800], "title": "Cart"}


class Desk:
    """A platform where `under` is what is at any point, and show_window brings the task's window there if it can."""

    def __init__(self, under, popups=(), can_show=True):
        self.under, self.popups, self.can_show, self.shown = under, list(popups), can_show, 0

    def windows(self, area=None, point=None):
        return Windows(front=dict(self.under), stack=[], popups=self.popups, displays=[], under=dict(self.under))

    def show_window(self, window):
        self.shown += 1
        if self.can_show:
            self.under = dict(window)
        return self.can_show


SCOPE = SimpleNamespace(window=MINE, already_open={8})


@pytest.mark.parametrize("under, popups, want", [
    (MINE, (), True),
    ({"hwnd": 8, "pid": 70}, (), False),    # another window the app already had
    ({"hwnd": 9, "pid": 70}, (), True),     # a dialog the task opened
    ({"hwnd": 5, "pid": 50}, (), False),    # another app
    ({"hwnd": 5, "pid": 50}, ({"pid": 70, "rect": [0, 0, 50, 50]},), True),   # the app's own menu on top
    ({"hwnd": 5, "pid": 50}, ({"pid": 50, "rect": [0, 0, 50, 50]},), False),  # another app's menu
    ({}, (), None),
])
def test_whose_window_a_click_would_land_in(under, popups, want):
    assert escalate.on_top(Desk(under, popups), SCOPE, 10, 10) is want


@pytest.mark.parametrize("can_show", [True, False])
def test_a_covered_window_is_brought_forward_or_the_click_is_refused(monkeypatch, can_show):
    p = Desk({"hwnd": 8, "pid": 70}, can_show=can_show)
    monkeypatch.setattr(platform, "get", lambda: p)
    assert escalate.bring_on_top(SCOPE, 10, 10) is can_show and p.shown == 1


def test_the_window_to_raise_is_told_by_place_then_title():
    r = [0, 0, 1000, 800]
    two = [{"rect": r, "title": "Inbox - Google Chrome"}, {"rect": r, "title": "Cart - Google Chrome"}]
    assert ax.pick_window(two, r, "Cart") == 1
    assert ax.pick_window(two, r, "") is None  # can't be told: none is raised
    assert ax.pick_window([{"rect": [5, 90, 10, 10], "title": "Cart"}], r, "Cart") is None


# -- 7b: a site opened for the task ----------------------------------------------------------------------------------
def test_an_opened_site_is_in_the_tasks_scope_and_others_are_not():
    s = Safety()
    goal = "buy the inner game of tennis"
    assert not s.scope(goal).all_domains
    s.allow_site(goal, "https://www.amazon.in/")
    assert s.scope(goal).all_domains == {"amazon.in"}


@pytest.mark.parametrize("acted, driven, on_web, starts", [
    (0, 0, False, True), (1, 0, False, True),  # it only opened something first
    (1, 1, False, False),                      # a click led there: a link in a message isn't the user's page
    (2, 0, True, False),
])
async def test_the_start_page_is_the_first_one_not_one_a_click_led_to(monkeypatch, acted, driven, on_web, starts):
    from backend.companion.engine.loop import Engine
    from tests.test_uix_own_browser import _driver as browser

    p = FakeBrowser()
    prev = platform.install(p)
    started = []
    eng = Engine(goal="x", driver=browser(), planner=None, host=None)
    monkeypatch.setattr(eng.safety, "start_page", lambda goal, url: started.append(url))
    eng.acted, eng._driven, eng._on_web = acted, driven, on_web
    try:
        await eng._look()
        await eng.driver.close()
    finally:
        platform.install(prev)
    assert bool(started) is starts


# -- 7c: a box that already has the cursor ---------------------------------------------------------------------------
def test_a_click_into_a_box_that_has_the_cursor_is_done():
    box = {"kind": "edit", "name": "Message", "rect": [10, 10, 200, 30], "state": []}
    seen = Look(ok=True, controls=[box], focused=dict(box, name="hello"))  # named by what is typed in it
    fp = platform_fp(box)
    assert escalate.judge(seen, seen, fp, "click").reason == "focus"
    away = Look(ok=True, controls=[box], focused=dict(box, rect=[10, 300, 200, 30]))
    assert escalate.judge(away, away, fp, "click").result == escalate.FAILED


def platform_fp(c):
    from backend.companion.platform import fingerprint

    return fingerprint.fingerprint(c)


# -- 7d: a key right after a hand-over -------------------------------------------------------------------------------
class Shy(FakeBrowser):
    """The task's window is behind until it is shown."""

    def __init__(self):
        super().__init__()
        self.shown, self.refuse = 0, 0

    def show_window(self, window):
        self.shown += 1
        self.front = dict(WIN)
        return True

    def input(self, kind, **args):
        if self.refuse:
            self.refuse -= 1
            return False
        return super().input(kind, **args)


@pytest.fixture
def shy():
    p = Shy()
    prev = platform.install(p)
    yield p
    platform.install(prev)


KEY = Command(CommandKind.KEY, key="PageDown")


async def test_the_window_comes_forward_before_the_key(shy):
    d = _driver()
    await d.observe()
    shy.front = dict(WIN, hwnd=99, pid=99)
    assert (await d.act(KEY)).ok and shy.shown == 1 and len(shy.inputs) == 1
    await d.close()


async def test_a_key_the_shell_refused_is_sent_once_more_and_no_more(shy):
    d = _driver()
    await d.observe()
    shy.refuse = 1
    assert (await d.act(KEY)).ok and len(shy.inputs) == 1
    shy.inputs.clear()
    shy.refuse = 2
    r = await d.act(KEY)
    assert not r.ok and r.reason == errors.NOT_SUPPORTED and shy.inputs == []
    await d.close()
