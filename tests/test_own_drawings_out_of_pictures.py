"""Bug 151 (live, 25 Dec): Oculiz's own pointer, ring and card stood in the planner's pictures, and the look before a
click then saw a "changed" screen and refused it. The page hid them once, at the start of a turn, and the shell forgets
that after 12 s. Every picture now asks for itself. A made-up shell and drawn pictures only: no real screen."""

from __future__ import annotations

import base64
import io
import re
import threading
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.companion import macos, platform
from backend.companion.autopilot.desktop import driver as drv, spot
from backend.companion.autopilot.types import Command, CommandKind, Screenshot
from backend.companion.engine.frames import downscale
from backend.companion.platform import unseen
from backend.companion.platform.base import Monitor, NoShell, Shot
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.recorded import RecordedMacSource
from backend.companion.platform.unseen import Unseen
from tests.test_click_as_seen import AT, H, W, Seen, _driver, screen


class Shell:
    """The shell's side: hidden while asked, and forgotten after 12 s of a made-up clock."""

    def __init__(self):
        self.now, self.page, self.picture, self.asks, self.reply = 0.0, None, None, [], {"ok": True}

    def request(self, op, **args):
        assert op == "capture"
        self.asks.append(args["hidden"])
        self.picture = self.now if args["hidden"] else None
        return self.reply

    @property
    def hidden(self) -> bool:
        return any(at is not None and self.now - at < 12 for at in (self.page, self.picture))


def app_screen(kind):
    """A made-up app: its search box over the click ("search"), or the list that was under it ("page"); or a small
    dialog of a given size, in its place on that list."""
    img = screen("page")
    if isinstance(kind, tuple):
        (w, h), (x, y), d = kind, AT, ImageDraw.Draw(img)
        d.rectangle([x - w / 2, y - h / 2, x + w / 2, y + h / 2], fill="#f4f4f4", outline="#888")
        d.rounded_rectangle([x - w / 3, y - h / 4, x + w / 3, y + h / 4], 6, fill="#2f9e6b")
    if kind == "search":
        d = ImageDraw.Draw(img)
        d.rectangle([330, 340, 710, 460], fill="#f4f4f4", outline="#888")
        d.rounded_rectangle([400, 386, 640, 414], 8, fill="#e4e4e4")
        d.text((470, 391), "Search", fill="#777", font=ImageFont.load_default(14))
    return img


class Source(RecordedMacSource):
    """The made-up app, with Oculiz's pointer and ring over the search box unless they are hidden."""

    def __init__(self, shell):
        super().__init__({"windows": [], "monitors": []})
        self.shell, self.app, self.at, self.stuck = shell, "search", AT, False

    def _screen(self):
        img = app_screen(self.app)
        if self.stuck or not self.shell.hidden:
            d, (x, y) = ImageDraw.Draw(img), self.at
            d.rounded_rectangle([398, 384, 642, 416], 10, outline="#35d07f", width=2)
            d.polygon([(x, y), (x + 26, y + 9), (x + 11, y + 24)], fill="#35d07f", outline="black")
        return img

    def grab_area(self, rect):
        x, y, w, h = (round(v) for v in rect)
        return self._screen().crop((x, y, x + w, y + h)).resize((w * 2, h * 2))

    def grab(self, monitor):
        img, buf = self._screen(), io.BytesIO()
        img.resize((W * 2, H * 2)).save(buf, "JPEG", quality=80)
        return Shot(base64.b64encode(buf.getvalue()).decode(), W * 2, H * 2, monitor, full=img)


@pytest.fixture
def mac():
    shell = Shell()
    p = MacPlatform(Source(shell))
    p.unseen = Unseen(shell)
    return p, shell


@pytest.fixture(params=["refuses", "never_go"])
def stuck(mac, request, monkeypatch):
    """The windows can't be left out: the shell says no, or macOS still has them in view."""
    p, shell = mac
    monkeypatch.setattr(unseen, "WAIT_S", 0.02)
    p.src.stuck = True
    if request.param == "refuses":
        shell.reply = {"ok": False}
    else:
        p.unseen = Unseen(shell, lambda: False)
    return p, shell


async def click_late(mac, monkeypatch, before_click=lambda src: None):
    """The planner's picture 11 s into the turn, the click 13 s into it, as in the live run."""
    p, shell = mac
    shell.page = 0.0
    app = Seen()
    app.capture_area = p.capture_area
    monkeypatch.setattr(drv, "POINTER_SETTLE_S", 0)
    prev = platform.install(app)
    try:
        d = _driver()
        await d.observe()
        shell.now = 11.0
        shot = p.capture(Monitor(0, 0, 0, W, H, 2.0, True))
        d.planner_drawn_on = d.shot_drawn_on = shot.drawn_on
        d.planner_frame = downscale(Screenshot(shot.b64, (shot.w, shot.h), (0.0, 0.0), 2.0))
        shell.now = 13.0
        before_click(p.src)
        r = await d.act(Command(CommandKind.CLICK_AT, x=AT[0], y=AT[1], text="Search"))
        await d.close()
        return r, app
    finally:
        platform.install(prev)


async def test_a_click_late_in_a_task_is_not_refused_for_oculizs_own_pointer(mac, monkeypatch):
    r, app = await click_late(mac, monkeypatch)
    assert r.ok and app.clicks == [AT]


async def test_a_dialog_that_closed_is_still_not_clicked_through(mac, monkeypatch):
    r, app = await click_late(mac, monkeypatch, lambda src: setattr(src, "app", "page"))
    assert not r.ok and r.reason == drv.SCREEN_CHANGED and not app.clicks


# -- when they can't be left out ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("moved", [(0, 0), (-60, 9), (300, 300)], ids=["same_place", "beside", "elsewhere"])
async def test_our_own_pointer_alone_never_says_the_screen_changed(stuck, monkeypatch, moved):
    stuck[0].src.at = (AT[0] + moved[0], AT[1] + moved[1])
    r, app = await click_late(stuck, monkeypatch, lambda src: setattr(src, "at", AT))
    assert r.ok and app.clicks == [AT]


@pytest.mark.parametrize("dialog", ["search", (380, 200), (240, 90), (160, 60), (110, 44), (80, 40)], ids=str)
@pytest.mark.parametrize("moved", [(0, 0), (-60, 9), (300, 300)], ids=["same_place", "beside", "elsewhere"])
async def test_and_a_dialog_that_closed_is_never_clicked_through(stuck, monkeypatch, moved, dialog):
    src = stuck[0].src
    src.app, src.at = dialog, (AT[0] + moved[0], AT[1] + moved[1])

    def closed(src):
        src.app, src.at = "page", AT

    r, app = await click_late(stuck, monkeypatch, closed)
    assert not r.ok and r.reason == drv.SCREEN_CHANGED and not app.clicks


@pytest.mark.parametrize("page", ["#ffffff", "#1b4fb0", "#1fe3a1"])
def test_too_little_to_see_is_no_yes(page):
    a = Image.new("RGB", (168, 68), page)
    assert not spot.same_beside_ours(a, a.copy(), 0.7)


def test_a_picture_that_may_hold_them_says_so(stuck):
    p, _ = stuck
    assert p.capture(Monitor(0, 0, 0, W, H, 2.0, True)).drawn_on and unseen.drawn_on(p.capture_area((0, 0, 9, 9)))


def test_and_a_clean_one_does_not(mac):
    p, _ = mac
    assert not p.capture(Monitor(0, 0, 0, W, H, 2.0, True)).drawn_on
    assert not unseen.drawn_on(p.capture_area((0, 0, 9, 9)))


def test_asked_once_more_before_the_picture():
    n = []
    with Unseen(Shell(), lambda: len(n) > 3 or n.append(1))() as clean:
        assert clean
    shell = Shell()
    shell.reply = {"ok": False}
    with Unseen(shell)() as clean:
        assert not clean
    assert shell.asks == [True, True, False]


async def test_the_engines_trace_says_when_it_happened(stuck):
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import Lane
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    modes.set_consent(modes.Mode.DRIVE, True)
    shot = Screenshot(stuck[0].capture(Monitor(0, 0, 0, W, H, 2.0, True)).b64, (W * 2, H * 2), (0.0, 0.0), 2.0)
    d = FakeDriver([Screen("s", [FakeControl("button", "Next")], image=shot)], lane=Lane.DESKTOP)
    d.shot_drawn_on = d.held_to_drawn_on = True
    e = Engine(goal="press next", driver=d, host=RecHost(), actor=DirectActor(d), mode=modes.Mode.DRIVE,
               planner=ScriptedPlanner(["click @1\n", 'done "Done"\n']))
    await e.run()
    said = [r["event"] for r in e.trace.records if r.get("own_drawings")]
    assert said[:2] == ["look", "act"] and d.planner_drawn_on is True


# -- when they can ----------------------------------------------------------------------------------------------------------
def test_both_kinds_of_picture_are_clean_however_long_the_turn(mac):
    p, shell = mac
    clean = app_screen("search")
    for shell.now in (1.0, 30.0, 300.0):
        assert p.capture(Monitor(0, 0, 0, W, H, 2.0, True)).full.tobytes() == clean.tobytes()
        assert p.capture_area((440, 380, 160, 40)).tobytes() == \
            clean.crop((440, 380, 600, 420)).resize((320, 80)).tobytes()
        assert not shell.hidden  # and back in the user's own screenshots right after


def test_windows_takes_its_pictures_the_same_way():
    from backend.companion.platform.win import WinPlatform

    shell, seen = Shell(), []

    class Map:
        to_phys = staticmethod(lambda x, y: (x, y))
        monitor_phys = staticmethod(lambda d: d)
        monitor_log = staticmethod(lambda i: None)

    p = WinPlatform.__new__(WinPlatform)
    p.unseen, p._map = Unseen(shell), Map
    look = lambda s, _at: seen.append(shell.hidden)  # noqa: E731
    p.src = type("S", (), {"grab": look, "grab_area": look})()
    p.capture(Monitor(0, 0, 0, W, H, 1.0, True))
    p.capture_area((0, 0, 5, 5))
    assert seen == [True, True] and not shell.hidden


# -- around one picture ---------------------------------------------------------------------------------------------------
def test_the_picture_waits_until_the_windows_are_out_of_view():
    left = [False, False, True]
    with Unseen(Shell(), lambda: left.pop(0))():
        assert left == []


def test_a_window_that_never_goes_does_not_hold_the_picture_up(monkeypatch):
    monkeypatch.setattr(unseen, "WAIT_S", 0.05)
    t = time.monotonic()
    with Unseen(Shell(), lambda: False)():
        assert time.monotonic() - t < 1


def test_they_come_back_after_an_error_and_only_after_the_last_of_two_pictures():
    shell = Shell()
    u = Unseen(shell)
    with pytest.raises(ValueError):
        with u():
            raise ValueError
    assert not shell.hidden
    inside, go = threading.Event(), threading.Event()

    def other():
        with u():
            inside.set()
            go.wait(2)

    t = threading.Thread(target=other)
    with u():
        t.start()
        assert inside.wait(2)
    assert shell.hidden  # the other picture is still being taken
    go.set()
    t.join(2)
    assert not shell.hidden


@pytest.mark.parametrize("shell", ["none", "gone", "old", "broken"])
def test_with_no_shell_to_ask_the_picture_is_still_taken(shell):
    s = Shell()
    if shell == "old":
        s.reply = {"ok": False}
    elif shell in ("gone", "broken"):
        def request(op, **a):
            raise (NoShell("x") if shell == "gone" else OSError("x"))
        s.request = request
    with Unseen(None if shell == "none" else s)():
        pass
    assert s.asks in ([], [True, True, False])


def test_macos_says_whether_they_are_out_of_view():
    app = {"kCGWindowName": "Chats", "kCGWindowSharingState": 1}
    mine = lambda n: {"kCGWindowName": "Oculiz Companion", "kCGWindowSharingState": n}  # noqa: E731
    assert macos.overlay_unseen([app]) and macos.overlay_unseen([app, mine(0), mine(0)])
    assert not macos.overlay_unseen([app, mine(0), mine(1)])


def test_every_window_the_shell_hides_is_one_the_backend_looks_for():
    """Otherwise overlay_unseen would say yes without having looked at it. By the titles in the shell's own code."""
    src = Path(__file__).parents[1] / "src-tauri" / "src"
    code = "".join((src / f).read_text("utf-8") for f in ("main.rs", "companion_mac.rs"))
    titles = set(re.findall(r'\.title\("([^"]+)"\)', code))
    assert titles - {"Oculiz"} == macos._OWN_OVERLAYS  # "Oculiz" is the main window: a picture shows it
    for f in ("companion.rs", "companion_mac.rs"):
        body = (src / f).read_text("utf-8").split("fn protect_windows", 1)[1].split("\n}\n", 1)[0]
        assert "label(d.index)" in body and '"overlay"' in body and '"quickpanel"' in body
