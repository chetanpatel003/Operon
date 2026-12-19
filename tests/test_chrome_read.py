"""PR F (fix/chrome-read): what the read-only check on Chetan's real Chrome showed (15 Dec 2026), fixed and pinned.

1. The front window was a 41 px helper strip above the screen, not Chrome's real window (so the page read found no web
   area). 2. The page walk never went below the window (children read under the wrong key) and stopped at 600 nodes.
3. AXManualAccessibility is unsupported on Chrome (-25205) and not needed: only Electron apps get it, tried once."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.companion import ax, macos
from tests.chrome_tree import chrome_window, count

FIX = json.loads((Path(__file__).parent / "fixtures" / "chrome_windows.json").read_text(encoding="utf-8"))


def _infos():
    out = []
    for i, w in enumerate(FIX["windows"]):
        x, y, ww, hh = w["rect"]
        out.append({"kCGWindowOwnerName": "Google Chrome", "kCGWindowOwnerPID": FIX["pid"], "kCGWindowNumber": 900 + i,
                    "kCGWindowLayer": 0, "kCGWindowAlpha": 1.0, "kCGWindowName": w.get("title", ""),
                    "kCGWindowBounds": {"X": x, "Y": y, "Width": ww, "Height": hh}, "kCGWindowIsOnscreen": True})
    return out


# -- 1. the front window ------------------------------------------------------------------------------------------------
def test_the_helper_strips_are_never_the_front_window():
    wins = macos.parse_windows(_infos(), set(), lambda pid: "com.google.Chrome")
    assert [w["rect"] for w in wins][0] == [0, -73, 1470, 41]  # CG puts a helper first: the bug
    front = macos.front_window(wins)
    assert front["rect"] == [0, 36, 1470, 920] and front["title"] == "Spider-Man trailer - YouTube"


def test_the_apps_focused_window_wins_when_known():
    wins = macos.parse_windows(_infos(), set(), lambda pid: "com.google.Chrome")
    front = macos.front_window(wins, focused=(FIX["pid"], FIX["focused_window"]))
    assert front["rect"] == FIX["focused_window"]


# Live, 19 Dec (Chetan's Chrome in full screen, rects only): besides the helper strips Chrome keeps a 132 px window
# titled "Google Chrome" across the top of the page, which sometimes came first or was the focused window. The engine
# bound to it and read 0 controls; the page window ("YouTube") reads 75.
STRIP = {"kCGWindowOwnerName": "Google Chrome", "kCGWindowOwnerPID": FIX["pid"], "kCGWindowNumber": 16779,
         "kCGWindowLayer": 0, "kCGWindowAlpha": 1.0, "kCGWindowName": "Google Chrome",
         "kCGWindowBounds": {"X": 0, "Y": 36, "Width": 1470, "Height": 132}, "kCGWindowIsOnscreen": True}


def _wins_with_strip_first():
    return macos.parse_windows([STRIP] + _infos(), set(), lambda pid: "com.google.Chrome")


def test_a_strip_across_the_top_of_the_page_is_never_the_front_window():
    wins = _wins_with_strip_first()
    assert wins[0]["hwnd"] == 16779  # the platform lists it first: the bug
    front = macos.front_window(wins)
    assert front["rect"] == [0, 36, 1470, 920] and front["title"] == "Spider-Man trailer - YouTube"


def test_the_strip_is_never_the_focused_window_either():
    front = macos.front_window(_wins_with_strip_first(), focused=(FIX["pid"], [0, 36, 1470, 132]))
    assert front["rect"] == [0, 36, 1470, 920]


def test_main_window_names_the_page_window_for_the_strip_only():
    wins = _wins_with_strip_first()
    strip = next(w for w in wins if w["hwnd"] == 16779)
    page = next(w for w in wins if w["rect"] == [0, 36, 1470, 920])
    assert macos.main_window(strip, wins)["hwnd"] == page["hwnd"]
    assert macos.main_window(page, wins) is page


def test_a_dialog_over_a_window_is_still_the_front_window():
    """Not as wide as the window below: a real dialog, not a strip."""
    main = {"title": "Doc", "process": "x", "rect": [0, 36, 1470, 920], "hwnd": 1, "pid": 9, "layer": 0}
    dialog = {"title": "Save", "process": "x", "rect": [400, 300, 420, 180], "hwnd": 2, "pid": 9, "layer": 0}
    assert macos.front_window([dialog, main])["hwnd"] == 2


def test_another_apps_strip_is_never_folded_into_this_apps_window():
    main = {"title": "Doc", "process": "x", "rect": [0, 36, 1470, 920], "hwnd": 1, "pid": 9, "layer": 0}
    bar = {"title": "Bar", "process": "y", "rect": [0, 36, 1470, 132], "hwnd": 2, "pid": 10, "layer": 0}
    assert macos.front_window([bar, main])["hwnd"] == 2


def test_a_lone_strip_is_still_what_there_is():
    strip = {"title": "Bar", "process": "y", "rect": [0, 36, 1470, 132], "hwnd": 2, "pid": 10, "layer": 0}
    assert macos.front_window([strip])["hwnd"] == 2


# Live, 19 Dec, in the real app: typing in the orb puts Oculiz's own window in front, and the engine then takes "the app
# behind". Chrome's windows, as the platform lists them (public dicts, no "layer"): two helpers above the screen, the
# 132 px strip, then the page. The first one was taken: 0 controls on every look.
def _chrome_stack():
    mk = lambda hwnd, rect, title: {"title": title, "process": "chrome", "app": "Google Chrome",
                                    "bundle_id": "com.google.Chrome", "rect": rect, "hwnd": hwnd, "pid": 622}
    return [mk(316, [0, -73, 1470, 41], "Google Chrome"), mk(315, [0, -79, 1470, 47], "Google Chrome"),
            mk(16779, [0, 36, 1470, 132], "Google Chrome"), mk(314, [0, 36, 1470, 920], "YouTube")]


def test_the_app_behind_oculiz_is_its_page_window_not_a_helper():
    assert macos.app_behind(_chrome_stack(), lambda w: False)["hwnd"] == 314


def test_the_app_behind_skips_what_the_caller_skips():
    own = {"title": "Oculiz", "process": "oculiz", "app": "Oculiz", "rect": [100, 100, 900, 600], "hwnd": 7, "pid": 5}
    got = macos.app_behind([own] + _chrome_stack(), lambda w: w["pid"] == 5)
    assert got["hwnd"] == 314


def test_when_every_window_behind_is_a_helper_the_first_is_used_as_before():
    helpers = _chrome_stack()[:2]
    assert macos.app_behind(helpers, lambda w: False)["hwnd"] == 316
    assert macos.app_behind([], lambda w: False) is None


def test_a_dialog_behind_oculiz_is_still_the_app_behind_when_it_is_first():
    dialog = {"title": "Save", "process": "x", "app": "X", "rect": [400, 300, 420, 180], "hwnd": 2, "pid": 9}
    main = {"title": "Doc", "process": "x", "app": "X", "rect": [0, 36, 1470, 920], "hwnd": 1, "pid": 9}
    assert macos.app_behind([dialog, main], lambda w: False)["hwnd"] == 2


@pytest.mark.parametrize("rect,helper", [([0, -73, 1470, 41], True), ([0, 0, 1470, 36], True), ([0, 36, 150, 400], True),
                                         ([0, 36, 1470, 920], False), ([300, 200, 420, 180], False)])
def test_what_counts_as_a_helper(rect, helper):
    assert macos.is_helper({"rect": rect, "layer": 0}) is helper


def test_a_small_real_dialog_still_fronts_when_nothing_else_does():
    wins = [{"title": "Alert", "process": "x", "rect": [400, 300, 260, 90], "hwnd": 5, "pid": 9, "layer": 0}]
    assert macos.front_window(wins)["hwnd"] == 5  # every layer-0 window is a helper: the old rule (first one)


def test_the_mac_platform_asks_the_front_app_for_its_focused_window():
    from backend.companion.platform.base import Monitor
    from backend.companion.platform.mac import MacPlatform

    class Src:
        def window_infos(self, on_screen_only=True):
            return _infos()

        def own_pids(self):
            return set()

        def bundle_id(self, pid):
            return "com.google.Chrome"

        def workspace_front(self):
            return FIX["pid"], "Google Chrome"

        def focused_window_rect(self, pid):
            return list(FIX["focused_window"])

        def monitors(self):
            return [Monitor(0, 0, 0, 1470, 956, 2.0, True)]

    assert MacPlatform(Src()).windows().front["rect"] == [0, 36, 1470, 920]


# -- 2. the page ----------------------------------------------------------------------------------------------------------
def test_the_page_is_found_in_a_chrome_sized_tree():
    win, web, _ = chrome_window()
    assert count(win) >= 2600
    got = ax.walk_page(win, lambda n: n)
    assert got["web"] is not None and got["web"][1] is web
    assert got["back"]["name"] == "Back" and got["address"]["name"] == "Address and search bar"
    assert got["seen"] < 600  # depth-first, the page's own thousands of nodes never walked


def test_the_old_walk_would_not_have_found_it():
    """The bug, pinned: children read under "AXChildren" (ax._read keeps them as "children") never go below the window."""
    win, _, _ = chrome_window()
    assert "AXChildren" not in win and win["children"]


def test_the_fast_path_finds_the_page_above_the_focused_element(monkeypatch):
    win, web, full = chrome_window()
    parents = {}

    def index(n, parent=None):
        parents[id(n)] = parent
        for c in n["children"]:
            index(c, n)
    index(win)
    monkeypatch.setattr(ax, "_attr", lambda el, name: parents.get(id(el)) if name == "AXParent" else None)
    hit = ax._web_above(full, lambda n: n)
    assert hit is not None and hit[1] is web


def test_the_players_full_screen_button_is_reachable_from_the_web_area(monkeypatch):
    """Fix 2's other half: the page's controls are walked from its AXWebArea (BrowserDriver sets web_root), so the
    player's Full screen button is a normal control (click @ref); a window-wide walk runs out first."""
    win, web, _ = chrome_window()
    monkeypatch.setattr(ax, "_read", lambda n: n)
    out: list = []
    ax._walk([web], (0, 36, 1470, 920), 5.0, False, out, root="web", max_visited=ax.WEB_VISITED, max_depth=ax.WEB_DEPTH)
    assert "Full screen (f)" in [e.get("name") for e in out]
    out2: list = []
    ax._walk([win], (0, 36, 1470, 920), 5.0, False, out2)  # the old window walk, breadth-first, 2,200 nodes
    assert "Full screen (f)" not in [e.get("name") for e in out2]


def test_the_browser_driver_reads_its_page_from_the_web_area():
    from backend.companion.autopilot.browser.driver import BrowserDriver
    from tests.test_desktop_driver import Turn
    from tests.test_uix_own_browser import WIN, FakeBrowser

    from backend.companion import platform

    prev = platform.install(FakeBrowser())
    try:
        d = BrowserDriver(Turn(), dict(WIN), bundle="com.google.Chrome", poll=False, watch=False)
        assert d.scope.window.get("web_root") is True
    finally:
        platform.install(prev)


# -- 3. the switch: Electron only, once ----------------------------------------------------------------------------------
def test_electron_is_switched_once_and_unsupported_is_never_retried(monkeypatch):
    calls = []

    def on(pid):
        calls.append(pid)
        return "unsupported"
    monkeypatch.setattr(ax, "_electron_on", on)
    monkeypatch.setattr(ax, "_run", lambda fn, timeout: fn())
    monkeypatch.setattr(ax, "_ELECTRON", {})
    assert ax.electron_accessibility(77) == "unsupported" and ax.electron_accessibility(77) == "unsupported"
    assert calls == [77]


def test_a_browser_is_never_switched_and_an_electron_app_is():
    from backend.companion import platform
    from backend.companion.autopilot.browser.driver import BrowserDriver
    from backend.companion.autopilot.desktop.driver import DesktopDriver
    from tests.test_desktop_driver import Turn
    from tests.test_uix_own_browser import WIN, FakeBrowser

    class P(FakeBrowser):
        def __init__(self):
            super().__init__()
            self.switched = []

        def app_accessibility(self, pid):
            self.switched.append(pid)
            return "on"

    p = P()
    prev = platform.install(p)
    try:
        BrowserDriver(Turn(), dict(WIN), bundle="com.google.Chrome", poll=False, watch=False)
        assert p.switched == []
        t = Turn()
        DesktopDriver(t, dict(WIN, pid=88), poll=False, watch=False)
        assert p.switched == [88] and t.steps("app_accessibility")[0]["result"] == "on"
    finally:
        platform.install(prev)


def test_the_full_screen_button_reaches_decide_as_a_button(monkeypatch):
    """The proof on Chetan's Chrome printed role None for "Full screen (f)": that is the platform dict's dialog role
    (default/cancel, set only for a dialog's buttons). Autopilot's Control.role comes from its kind: "button"."""
    from backend.companion.autopilot.desktop import controls as ctl

    _, web, _ = chrome_window()
    monkeypatch.setattr(ax, "_read", lambda n: n)
    out: list = []
    ax._walk([web], (0, 36, 1470, 920), 5.0, False, out, root="web", max_visited=ax.WEB_VISITED, max_depth=ax.WEB_DEPTH)
    item = next(e for e in out if e.get("name") == "Full screen (f)")
    assert item.get("role") is None and item["kind"] == "button"
    c = ctl.to_control(item, 7)
    assert c.role == "button" and c.ref == 7 and not c.secure
