"""Bug 19 (live, 24 Dec 2026): Chrome in full screen on a second display (1920x1080 at x = -1920, left of the laptop's)
read 0 controls on every look, or only the 7 of its tab strip. macOS lists only some of an app's windows under
AXWindows (read on Chetan's Mac: none at all for Chrome in full screen on a Space that wasn't the active one, while
AXMainWindow still named the page's window), and the reader then took the focused window: in full screen that can be
the strip Chrome keeps for its tabs. The window is now found by its bounds wherever the app names it. Made-up trees."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import ax
from backend.companion.autopilot.browser.driver import _inside
from backend.companion.autopilot.desktop import controls as ctl
from backend.companion.platform.base import Monitor, display_of, is_full_screen
from tests.chrome_tree import node

LAPTOP = Monitor(0, 0, 0, 1470, 956, 2.0, True)
SECOND = Monitor(1, -1920, 0, 1920, 1080, 1.0, False)
RIGHT = Monitor(1, 1470, -124, 1920, 1080, 1.0, False)
URL = "https://www.amazon.in/"


def full(m: Monitor) -> list:
    return [m.x, m.y, m.w, m.h]


def page_window(rect) -> dict:
    """A page with ten links down each side and one in the middle, and one control on another display."""
    x, y, w, h = rect
    links = [node("AXLink", f"Left {i}", (x + 10, y + 50 + i * 40, 120, 20)) for i in range(10)]
    links += [node("AXLink", f"Right {i}", (x + w - 140, y + 50 + i * 40, 120, 20)) for i in range(10)]
    links += [node("AXTextField", "Search Amazon.in", (x + w // 2 - 100, y + 10, 200, 30)),
              node("AXLink", "Elsewhere", (x + w + 300, y + 50, 120, 20))]
    web = node("AXWebArea", "Amazon.in", rect, links, url=URL)
    return node("AXWindow", "Amazon.in", rect, [node("AXGroup", "", rect, [web])], subrole="AXStandardWindow")


def strip_window(rect) -> dict:
    x, y, w, _h = rect
    r = (x, y, w, 132)
    return node("AXWindow", "", r, [node("AXButton", "New tab", (x + 300, y + 5, 28, 28)),
                                    node("AXButton", "Close", (x + 250, y + 5, 16, 16))])


@pytest.fixture
def app(monkeypatch):
    """One app's accessibility, as attributes by name; `under` is the window a hit test inside the app finds."""
    a = SimpleNamespace(attrs={}, under=None, hits=[])

    def attr(el, name):
        if el is a:
            return a.attrs.get(name)
        return el.get(name) if isinstance(el, dict) else None

    def hit(_app, x, y):
        a.hits.append((x, y))
        return {"AXRole": "AXGroup", "AXWindow": a.under, "children": []} if a.under is not None else None

    monkeypatch.setattr(ax, "_app", lambda pid: a)
    monkeypatch.setattr(ax, "_attr", attr)
    monkeypatch.setattr(ax, "_read", lambda el: el if isinstance(el, dict) else None)
    monkeypatch.setattr(ax, "_equal", lambda p, q: p is q)
    monkeypatch.setattr(ax, "_hit_in", hit, raising=False)
    monkeypatch.setattr(ax, "_url_of", lambda el: URL)
    return a


def look(rect, displays) -> list[str]:
    """What the browser driver keeps: the walk, then its two filters."""
    got = ax._collect({"hwnd": 397, "pid": 70, "rect": rect, "web_root": True}, rect, 2.0, False)
    page = ax._page(70, rect, "Amazon.in")
    area = page["web_rect"] if page else None
    return [c["name"] for c in got if ctl.visible(c, displays) and _inside(c["rect"], area)]


# how macOS and Chrome may name the page's window when AXWindows doesn't list it
WAYS = {
    "listed": lambda a, page, strip: a.attrs.update(AXWindows=[strip, page], AXFocusedWindow=strip),
    "main": lambda a, page, strip: a.attrs.update(AXWindows=[], AXMainWindow=page, AXFocusedWindow=strip),
    "focused": lambda a, page, strip: a.attrs.update(AXWindows=[strip], AXFocusedWindow=page),
    "has the focus": lambda a, page, strip: a.attrs.update(
        AXWindows=None, AXFocusedWindow=strip, AXFocusedUIElement={"AXRole": "AXLink", "AXWindow": page}),
    "under the point": lambda a, page, strip: (a.attrs.update(AXWindows=[strip], AXMainWindow=strip,
                                                              AXFocusedWindow=strip), setattr(a, "under", page)),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("mon", [LAPTOP, SECOND, RIGHT], ids=["laptop", "left", "right"])
def test_a_full_screen_page_reads_the_same_on_every_display(app, mon, way):
    rect = full(mon)
    WAYS[way](app, page_window(rect), strip_window(rect))
    names = look(rect, [LAPTOP, mon])
    assert len(names) == 21 and "Search Amazon.in" in names and "Elsewhere" not in names
    assert "New tab" not in names  # the strip was read instead: the bug
    assert is_full_screen(rect, mon) and display_of(rect, [LAPTOP, mon]) == mon.index


def test_a_window_across_both_displays_reads_both_halves(app):
    rect = [-600, 40, 1200, 800]
    app.attrs.update(AXWindows=[page_window(rect)])
    names = look(rect, [LAPTOP, SECOND])
    assert len(names) == 21 and "Left 0" in names and "Right 9" in names


def test_a_listed_window_is_used_as_before_with_no_extra_reads(app):
    a, b = page_window([0, 36, 1470, 920]), page_window([50, 80, 900, 600])
    app.attrs.update(AXWindows=[a, b], AXMainWindow=b, AXFocusedWindow=b)
    assert ax._window_for(app, [0, 36, 1470, 920]) is a and app.hits == []


def test_a_window_of_another_size_under_the_point_is_not_taken(app):
    strip, other = strip_window(full(SECOND)), page_window([-1800, 100, 700, 500])
    app.attrs.update(AXWindows=[], AXFocusedWindow=strip)
    app.under = other
    assert ax._window_for(app, full(SECOND)) is strip  # nothing has these bounds: the focused window, as before


def test_two_windows_with_the_same_bounds_are_still_told_apart(app):
    rect = full(SECOND)
    news, cart = page_window(rect), page_window(rect)
    news["AXTitle"], cart["AXTitle"] = "News - Google Chrome", "Cart - Google Chrome"
    app.attrs.update(AXWindows=[], AXMainWindow=news, AXFocusedWindow=cart)
    assert ax._window_for(app, rect, "Cart") is cart and ax._window_for(app, rect, "News") is news
