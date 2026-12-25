"""Bug 52: the Mac's reader met every piece of static text and dropped it (Windows lists it), so the planner didn't see
what a row says, and rows were told apart by their place only. The desktop driver's look now asks for the words. They
go beside the controls, never among them: nothing can press one, find() can't answer with one, and the change check,
Guide and the speech hints don't see them. Made-up trees and names only."""

from __future__ import annotations

import pytest

from backend.companion import ax, escalate, platform, uia
from backend.companion.autopilot import errors, verify
from backend.companion.autopilot.desktop import controls as ctl
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind
from backend.companion.engine import planner, refind
from backend.companion.platform import mac as mac_mod
from tests.chrome_tree import node
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)
from tests.test_driver_row import APP, Rows

RECT = [0, 0, 1000, 800]


def text(s, y, x=20, **kw):
    return dict(node("AXStaticText", "", (x, y, 200, 20), **kw), AXValue=s)


def row(i, *words, button="Remove"):
    y = 100 + 40 * i
    return node("AXGroup", "", (0, y, 900, 40), [*(text(w, y + 8, 20 + 210 * n) for n, w in enumerate(words)),
                                                 node("AXButton", button, (800, y + 8, 60, 20))])


@pytest.fixture
def tree(monkeypatch):
    """tree(*children): what the reader lists for a window with them. `reads`: how many elements were read."""
    from types import SimpleNamespace as N

    made = N(reads=0, win=None, read=[])

    def read(el):
        made.reads += 1
        made.read.append(el.get("AXValue") if isinstance(el, dict) else None)
        return dict(el) if isinstance(el, dict) else None

    app = N()
    monkeypatch.setattr(ax, "_app", lambda pid: app)
    monkeypatch.setattr(ax, "_attr", lambda el, name: {"AXWindows": [made.win]}.get(name) if el is app else el.get(name))
    monkeypatch.setattr(ax, "_read", read)
    monkeypatch.setattr(ax, "_equal", lambda p, q: p is q)
    monkeypatch.setattr(ax, "_run", lambda fn, timeout: fn())

    def look(*children, words=True, bounds=RECT):
        made.reads, made.win = 0, node("AXWindow", "Files", RECT, list(children), subrole="AXStandardWindow")
        return ax.elements(7, bounds, win={"hwnd": 7, "pid": 70, "rect": RECT, "popup": False, "words": words})

    look.made = made
    return look


def said(items):
    return [c["name"] for c in items if c.get("only_text")]


# -- the reader ----------------------------------------------------------------------------------------------------
def test_the_words_are_listed_only_when_asked_for_and_cost_no_read(tree):
    rows = [row(0, "a.txt", "3 KB"), row(1, "b.txt", "9 KB")]
    plain = tree(*rows, words=False)
    reads = tree.made.reads
    full = tree(*rows)
    assert said(plain) == [] and said(full) == ["a.txt", "3 KB", "b.txt", "9 KB"] and tree.made.reads == reads
    assert [c for c in full if not c.get("only_text")] == plain  # the controls are as they were


def test_a_secure_fields_text_is_never_listed_or_read(tree):
    inside = [text("hunter2", 100)]
    got = tree(node("AXSecureTextField", "Password", (20, 100, 200, 24), inside),
               node("AXTextField", "PIN", (20, 200, 200, 24), [text("4417", 200)], subrole="AXSecureTextField"))
    assert said(got) == [] and all("hunter2" not in str(c) and "4417" not in str(c) for c in got)
    assert not {"hunter2", "4417"} & set(tree.made.read)  # a secure field is never entered


def test_at_most_as_many_as_windows_and_as_long(tree):
    got = said(tree(*[text(f"line {i} " + "x" * 300, 2 * i) for i in range(200)]))
    assert ax.TEXT_MAX == uia.TEXT_MAX and len(got) == ax.TEXT_MAX and all(len(t) == 160 for t in got)


def test_a_controls_own_label_is_not_said_twice(tree):
    got = tree(node("AXButton", "Send", (20, 100, 80, 24), [text("Send", 100)]), text("Send", 300),
               node("AXRow", "", (0, 400, 900, 30), [text("a.txt", 400), text("3 KB", 400, 300)]))
    assert said(got) == ["Send", "3 KB"]  # the label beside a button is its own text; the one inside it isn't


def test_the_platform_hands_the_wish_on_and_no_one_else_asks(monkeypatch):
    asked = []
    monkeypatch.setattr(ax, "elements", lambda hwnd, area, win=None, **k: asked.append(dict(win or {})) or [])
    src = next(c for c in vars(mac_mod).values() if isinstance(c, type) and "elements" in vars(c))
    get = src.__new__(src)
    for w in ({"hwnd": 7, "pid": 70, "rect": RECT}, {"hwnd": 7, "pid": 70, "rect": RECT, "words": True},
              {"hwnd": 7, "pid": 70, "rect": RECT, "words": True, "web_root": True}):
        get.elements(w, RECT, 0.9, False)
    assert [bool(w.get("words")) for w in asked] == [False, True, True] and asked[2]["web_root"]


# -- the driver's look -----------------------------------------------------------------------------------------------
class MacRows(Rows):
    """Rows whose words the reader marks as the Mac's does; the point says its text in "text", no name."""

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        self.asked = bool(window.get("words"))
        return [dict(c, **({"only_text": True} if c["kind"] == "text" else {})) for c in super().snapshot(window, area)
                if c["kind"] != "text" or self.asked]

    def element_at(self, x, y, full=False):
        c = super().element_at(x, y, full)
        return dict(c, name="", kind="control", text=c["name"]) if c and c["kind"] == "text" else c


@pytest.fixture
def mac():
    p = MacRows()
    p.rows = [["a.txt", "3 KB"], ["b.txt", "9 KB"]]
    prev = platform.install(p)
    yield p
    platform.install(prev)


def driver():
    d = DesktopDriver(Turn(), dict(APP), poll=False, watch=False)
    d.drive, d.hand_to_user = True, False
    return d


async def test_the_words_are_beside_the_controls_never_among_them(mac):
    d = driver()
    obs = await d.observe()
    assert [c.role for c in obs.controls] == ["button"] * 3 and [w.name for w in obs.words] == ["a.txt", "3 KB", "b.txt", "9 KB"]
    assert all(obs.control(w.ref) is None for w in obs.words)
    assert obs.data_text.splitlines() == ["Files", "a.txt", "3 KB", "b.txt", "9 KB"]
    await d.close()


async def test_a_text_is_never_found_in_place_of_a_control(mac):
    mac.rows, mac.button = [["Send"]], "Send"
    d = driver()
    obs = await d.observe()
    got = await d.find({"role": "button", "name": "Send", "path": []})
    assert got is not None and got.role == "button" and [c.role for c in obs.controls if c.name == "Send"] == ["button"]
    assert await d.find({"role": "text", "name": "Send", "path": []}) is None
    await d.close()


async def test_the_quick_check_reads_the_words_and_a_removed_row_is_not_pressed(mac):
    d = driver()
    obs = await d.observe()
    first, looks = [c for c in obs.controls if c.name == "Remove"][0], mac.looks
    assert (await d.act(Command(CommandKind.CLICK, ref=first.ref))).ok and mac.looks == looks  # no second look
    mac.pressed.clear()
    mac.rows = [["b.txt", "9 KB"], ["c.txt", "1 KB"]]
    r = await d.act(Command(CommandKind.CLICK, ref=first.ref))
    assert r.reason == errors.NO_SUCH_CONTROL and mac.pressed == []
    await d.close()


async def test_a_text_that_changes_is_never_a_press_that_worked(mac):
    d = driver()
    before, was = await d.observe(), await _look(d)
    target = next(c for c in before.controls if c.name == "Done")
    mac.rows[0][1] = "4 KB"
    after, now = await d.observe(), await _look(d)
    got = escalate.judge(was, now, target.fingerprint, "click")
    assert (got.result, got.reason) == (escalate.FAILED, "no_change")  # as before the words were read
    cmd = Command(CommandKind.CLICK, ref=target.ref)
    assert await verify.check(cmd, before, after, ActResult(ok=True), target=target) != "done"
    await d.close()


async def _look(d):
    import asyncio

    return await asyncio.to_thread(d.host.look)


async def test_a_window_with_only_text_still_gets_its_picture(mac, monkeypatch):
    mac.items = lambda: [{"kind": "text", "name": "Loading", "rect": [20, 100, 90, 20], "path": ["window:0"], "state": [],
                          "enabled": True}]
    d, shots = driver(), []
    monkeypatch.setattr(d, "_screenshot", lambda: shots.append(1))
    await d.observe()
    assert shots == [1]
    await d.close()


# -- the prompt ----------------------------------------------------------------------------------------------------
def prompt(obs):
    return planner.build_prompt(planner.PlanRequest(goal="remove a.txt", observation=obs, turn=1))


async def test_the_planner_sees_which_row_each_button_is_in(mac):
    d = driver()
    p = prompt(await d.observe())
    lines = [ln for ln in p.splitlines() if ln.startswith("@")]
    assert len(lines) == 3 and "row" not in lines[0]  # no line for a text: it has no number to press
    assert 'in the row "a.txt' in lines[1] and 'in the row "b.txt' in lines[2]
    await d.close()


async def test_words_never_push_a_control_out_of_the_prompt(mac):
    mac.top, mac.rows = 0, [[f"name {i}", "x" * 150] for i in range(19)]
    d = driver()
    obs = await d.observe()
    mac.rows = [[] for _ in range(19)]
    bare = await d.observe()
    count = lambda o: sum(ln.startswith("@") for ln in prompt(o).splitlines())  # noqa: E731
    assert count(obs) == count(bare) == 20
    assert len(prompt(obs)) - len(prompt(bare)) < planner.MAX_DATA + 20 * 75
    await d.close()


def test_rows_are_told_apart_quickly_in_a_long_list():
    import time

    controls, words = [], []
    for i in range(75):
        at = ["window:0", "n:1", f"n:{i}"]
        for n in range(2):
            controls.append(ctl.to_control({"kind": "button", "name": ("Edit", "Remove")[n], "path": [*at, f"n:{n}"],
                                            "rect": [700 + 70 * n, 40 * i, 60, 20]}, 2 * i + n + 1))
        words.append(ctl.word({"name": f"file {i}.txt", "path": [*at, "n:7"], "rect": [20, 40 * i, 180, 20]}))
    obs = ctl.WindowLook(lane="desktop", controls=tuple(controls), words=tuple(words))
    t = time.perf_counter()
    rows = refind.rows(obs)
    assert time.perf_counter() - t < 1.0 and len(rows) == 150 and rows[149][0].name == "file 74.txt"


@pytest.mark.parametrize("held_by", ["AXGroup", "AXRow", "AXSecureTextField"])
def test_the_words_at_a_point_are_read_with_what_was_read_already(monkeypatch, held_by):
    """A row's or a plain group's text at a point: the click's own target is as before, and the words come with it."""
    said_there = text("a.txt", 100)
    holder = node(held_by, "Row", (0, 90, 900, 40), [said_there])
    said_there["AXParent"], reads = holder, []
    monkeypatch.setattr(ax, "_element_at_point", lambda x, y: (said_there, 70))
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.get(name))
    monkeypatch.setattr(ax, "_read", lambda el: reads.append(1) or dict(el))
    got = ax._element_at(30, 110)
    assert got.get("text") == (None if held_by == "AXSecureTextField" else "a.txt")
    assert got["kind"] == {"AXGroup": "control", "AXRow": "listitem", "AXSecureTextField": "edit"}[held_by]
    assert len(reads) == (3 if held_by == "AXGroup" else 2)
