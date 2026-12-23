"""Bug 5 (live, 24 Dec, d35d070e0a): the planner aimed at a dialog in its picture, the dialog closed, and the click
opened the tab that had been under it. A click aimed at a picture goes only while that spot still looks the same,
unless Accessibility names the control there. Drawn pictures and fakes only."""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.companion import platform
from backend.companion.autopilot.desktop import driver as drv, spot
from backend.companion.autopilot.types import Command, CommandKind, Screenshot
from backend.companion.engine.frames import downscale
from tests.test_h2_any_app import App, _driver

W, H = 1470, 956
AT = (520.0, 400.0)


def screen(kind="dialog", **k):
    """The made-up app at one pixel a point: a list of topics, and over it, or not, a dialog with a button."""
    img = Image.new("RGB", (W, H), k.get("back", "white"))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(16)
    for i in range(40):
        d.text((120 + 40 * (i % 3), 60 + 22 * i), f"Topic {i} of many things to learn here and now", fill="black", font=font)
    if kind == "dialog":
        d.rectangle([330, 300, 710, 500], fill="#f4f4f4", outline="#888")
        d.rounded_rectangle([440, 382, 600, 418], 8, fill=k.get("button", "#2f6fde"))
        d.text((460, 390), "Open on the site", fill=k.get("ink", "white"), font=font)
        if k.get("caret"):
            d.line([(590, 388), (590, 412)], fill="black", width=2)
    return img


def frame(img, scale=2):
    """As the planner gets it: a Retina capture, JPEG, made smaller."""
    buf = io.BytesIO()
    img.resize((W * scale, H * scale)).save(buf, "JPEG", quality=80)
    return downscale(Screenshot(base64.b64encode(buf.getvalue()).decode(), (W * scale, H * scale), (0.0, 0.0), float(scale)))


class Seen(App):
    def __init__(self):
        super().__init__()
        self.now, self.areas, self.order = screen(), [], []

    def capture_area(self, rect):
        self.areas.append(rect)
        self.order.append("look")
        x, y, w, h = (round(v) for v in rect)
        return self.now.crop((x, y, x + w, y + h)).resize((w * 2, h * 2))

    def input(self, kind, **a):
        self.order.append(a.get("what") or kind)
        return super().input(kind, **a)


@pytest.fixture
def app(monkeypatch):
    p = Seen()
    prev = platform.install(p)
    monkeypatch.setattr(drv, "POINTER_SETTLE_S", 0)
    yield p
    platform.install(prev)


async def click(p, label="Open on the site", shown=None, **k):
    d = _driver()
    await d.observe()
    d.planner_frame = frame(shown or screen())
    r = await d.act(Command(CommandKind.CLICK_AT, x=AT[0], y=AT[1], text=label, **k))
    await d.close()
    return r


async def test_an_unchanged_spot_is_clicked_after_one_small_look_with_the_pointer_there(app):
    r = await click(app)
    assert r.ok and app.clicks == [AT] and app.order == ["move", "look", "click"]
    (x, y, w, h), = app.areas
    assert w <= 2 * spot.HALF_W + 2 and h <= 2 * spot.HALF_H + 2 and x < AT[0] < x + w and y < AT[1] < y + h


@pytest.mark.parametrize("more", [{}, {"count": 2}, {"button": "right"}])
async def test_a_dialog_that_closed_is_not_clicked_through(app, more):
    app.now = screen("page")
    r = await click(app, **more)
    assert not r.ok and r.reason == drv.SCREEN_CHANGED and not app.clicks and app.order == ["move", "look"]


@pytest.mark.parametrize("now", [dict(caret=True), dict(button="#1b4fb0"), dict(button="#9dbdf5", ink="black")],
                         ids=["caret", "darker", "inverted"])
async def test_a_caret_or_a_button_lit_by_the_pointer_is_the_same_thing(app, now):
    app.now = screen(**now)
    assert (await click(app)).ok and app.clicks == [AT]


async def test_a_control_accessibility_names_needs_no_look(app):
    app.now = screen("page")
    app.at = {"kind": "button", "name": "Open on the site", "rect": [440, 382, 160, 36], "password": False}
    assert (await click(app)).ok and app.areas == []


@pytest.mark.parametrize("at", [{"kind": "control", "name": "Open on the site and more"}, {"kind": "button", "name": ""},
                                {"kind": "tab", "name": "Dynamic things"}], ids=["container", "nameless", "other"])
async def test_a_container_a_nameless_thing_or_another_name_is_no_proof(app, at):
    app.now = screen("page")
    app.at = {**at, "rect": [440, 382, 160, 36], "password": False}
    r = await click(app)
    assert not r.ok and r.reason == drv.SCREEN_CHANGED and not app.clicks


async def test_when_no_picture_can_be_taken_it_goes_as_before(app, monkeypatch):
    monkeypatch.setattr(app, "capture_area", lambda rect: None)
    assert (await click(app)).ok and app.clicks == [AT]


def test_flat_areas_are_told_apart_by_shade():
    a, near, far = (Image.new("RGB", (60, 24), c) for c in ("#dddddd", "#c8c8c8", "#222222"))
    assert spot.same(a, near) and not spot.same(a, far)


async def test_the_engine_holds_the_click_to_the_planners_own_picture_and_says_why():
    from backend.companion.autopilot.fake_driver import FakeDriver, Screen
    from backend.companion.autopilot.types import ActResult, Lane
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    shot = frame(screen())
    d = FakeDriver([Screen("s", [], image=shot, title="App", where="App")], lane=Lane.DESKTOP,
                   results=[ActResult(ok=False, changed=None, reason=drv.SCREEN_CHANGED, ms=1)])
    plan = ScriptedPlanner(['click_at 360,278 "Open on the site"\ndone "Opened it."\n', 'done "It had closed."\n'])
    modes.set_consent(Mode.DRIVE, True)
    try:
        await Engine(goal="open it on the site", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                     mode=Mode.DRIVE).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert d.planner_frame is not None and len(plan.requests) == 2
    again = plan.requests[1]
    assert "changed after your PICTURE" in again.history and again.image is not None  # sent, though it looks the same
