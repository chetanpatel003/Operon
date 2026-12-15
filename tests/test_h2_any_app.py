"""H2 (Chetan, 15 Dec 2026, "your computer"): any app in front. Where the window's tree gives no usable control, the
desktop driver observes the window's screenshot and the model may answer click_at X,Y "label"; the driver checks what
is really at the point (never a secure field or a sensitive region, the name agreeing with the label), then act() and
the gate, the shell's click. Fakes only."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import platform
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Monitor
from tests.test_desktop_driver import Turn as _Turn
from tests.test_uix_own_browser import FakeBrowser

SPOTIFY = {"hwnd": 41, "pid": 4141, "app": "Spotify", "process": "spotify", "bundle_id": "com.spotify.client",
           "title": "Spotify", "rect": [100, 50, 1000, 800], "layer": 0, "display": 0}


class Shot:
    def __init__(self, w, h):
        self.b64, self.w, self.h = "aGVsbG8=", w, h


class App(FakeBrowser):
    """A front app whose tree reads nothing (Spotify's Electron/Chromium view), a 1470 x 956 display at 2x."""

    def __init__(self):
        super().__init__()
        self.front = dict(SPOTIFY)
        self.controls = []
        self.at = None  # what Accessibility says is at a point
        self.clicks = []

    def displays(self):
        return [Monitor(0, 0, 0, 1470, 956, 2.0, True)]

    def capture(self, display):
        return Shot(2940, 1912)

    def element_at(self, px, py, full=False):
        return dict(self.at) if self.at else None

    def input(self, kind, **args):
        if kind == "click":
            self.clicks.append((args["x"], args["y"]))
            return True
        return super().input(kind, **args)


class Turn(_Turn):
    def __init__(self):
        super().__init__()
        self.answer = "confirm"

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm":
            from backend.companion import act

            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], "confirm")


@pytest.fixture
def app():
    p = App()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def _driver():
    return DesktopDriver(Turn(), dict(SPOTIFY), poll=False, watch=False)


async def test_an_empty_tree_gives_the_model_the_windows_screenshot(app):
    d = _driver()
    obs = await d.observe()
    assert obs.image is not None and obs.image.px == (2940, 1912) and obs.image.scale == 2.0
    assert obs.image.origin == (0.0, 0.0) and obs.image.contains(600, 400)
    assert d.turn.steps("observe_via")[0]["result"] == "screenshot"
    await d.close()


async def test_a_usable_tree_takes_no_screenshot(app):
    app.controls = [{"kind": "button", "name": "Play", "rect": [500, 700, 40, 40], "state": []}]
    d = _driver()
    assert (await d.observe()).image is None and d.turn.steps("observe_via") == []
    await d.close()


async def test_click_at_clicks_what_the_label_names(app):
    app.at = {"kind": "button", "name": "Play", "rect": [500, 700, 40, 40], "password": False}
    d = _driver()
    await d.observe()
    r = await d.act(Command(CommandKind.CLICK_AT, x=520.0, y=720.0, text="Play"))
    assert r.ok and app.clicks == [(520.0, 720.0)]
    await d.close()


@pytest.mark.parametrize("x,y,at,label,why", [
    (50.0, 20.0, None, "Play", errors.OFF_WINDOW),  # outside the app's window
    (520.0, 720.0, {"kind": "edit", "name": "Password", "password": True, "rect": [500, 700, 200, 30]}, "field",
     errors.SECURE_FIELD),
    (520.0, 720.0, {"kind": "button", "name": "Log out", "password": False, "rect": [500, 700, 40, 40]}, "Play",
     errors.NO_SUCH_CONTROL),  # what is there isn't what the label says
])
async def test_click_at_refusals(app, x, y, at, label, why):
    app.at = at
    d = _driver()
    await d.observe()
    r = await d.act(Command(CommandKind.CLICK_AT, x=x, y=y, text=label))
    assert not r.ok and r.reason == why and app.clicks == []
    await d.close()


async def test_click_at_never_in_an_app_that_isnt_in_front(app):
    app.front = dict(SPOTIFY, pid=1, hwnd=2, app="Finder")
    d = _driver()
    r = await d.act(Command(CommandKind.CLICK_AT, x=520.0, y=720.0, text="Play"))
    assert not r.ok and r.reason == errors.OFF_WINDOW and app.clicks == []
    await d.close()


# -- Decide sees the screenshot; the loop turns its pixels into points ----------------------------------------------------
def test_the_prompt_says_a_screenshot_is_attached():
    from backend.companion.autopilot.decide import SYSTEM, DecideRequest, build_prompt
    from backend.companion.autopilot.types import Lane, Observation, Screenshot

    img = Screenshot(b64="aGk=", px=(2940, 1912), origin=(0.0, 0.0), scale=2.0)
    text = build_prompt(DecideRequest("play my liked songs", Observation(Lane.DESKTOP, (), image=img)))
    assert "SCREENSHOT: attached, 2940 x 1912 pixels" in text and 'click_at X,Y "label"' in SYSTEM


async def test_the_decide_call_carries_the_image_only_with_a_screenshot(monkeypatch):
    from backend.companion import brain
    from backend.companion.autopilot import decide
    from backend.companion.autopilot.types import Lane, Observation, Screenshot

    sent = []

    async def pick():
        return "oculiz_ai", "oculiz-ai"

    async def stream(tool, model, system, messages, *a, **k):
        sent.append(messages)
        yield 'done "x"'
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", stream)
    img = Screenshot(b64="aGk=", px=(20, 10), origin=(0.0, 0.0), scale=2.0)
    await decide.BrainDecider().decide(decide.DecideRequest("g", Observation(Lane.DESKTOP, (), image=img)))
    await decide.BrainDecider().decide(decide.DecideRequest("g", Observation(Lane.DESKTOP, ())))
    with_img, without = sent[0][0]["content"], sent[1][0]["content"]
    assert isinstance(with_img, list) and with_img[1]["image_url"]["url"].endswith("aGk=") and isinstance(without, str)


async def test_the_loop_turns_the_models_pixels_into_points():
    from backend.companion.autopilot import loop as L
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import Lane, Screenshot
    from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider

    img = Screenshot(b64="aGk=", px=(2000, 1600), origin=(100.0, 50.0), scale=2.0)
    a = Screen("a", [FakeControl("button", "Full screen", box=(900, 700, 40, 30))], image=img, on={"Full screen": "b"},
               title="Player", where="Player")
    b = Screen("b", [FakeControl("button", "Exit full screen", box=(900, 700, 40, 30))], image=img, title="Player",
               where="Player")
    d = FakeDriver([a, b], lane=Lane.DESKTOP)
    # (920, 715) in points is pixel ((920 - 100) * 2, (715 - 50) * 2) = (1640, 1330)
    ap = L.Autopilot(goal="make it full screen", driver=d, decider=ScriptDecider(['click_at 1640,1330 "Full screen"',
                                                                                 'done "Full screen."']),
                     host=FakeHost(), enabled=lambda: True)
    await ap.run()
    clicks = [c[1] for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.CLICK_AT]
    assert clicks and (clicks[0].x, clicks[0].y) == (920.0, 715.0) and d.current == "b"


# -- driver review: a screenshot after a failed step; privacy ---------------------------------------------------------------
async def test_after_a_failed_step_the_next_look_carries_a_screenshot_once(app):
    """The tree lists controls, but the target wasn't one of them (a player's overlay): after no_such_control or
    nothing changed, the next look carries a screenshot; the one after doesn't."""
    app.controls = [{"kind": "button", "name": "Shuffle", "rect": [500, 700, 40, 40], "state": []}]
    d = _driver()
    assert (await d.observe()).image is None
    d.want_screenshot()
    assert (await d.observe()).image is not None
    assert (await d.observe()).image is None
    await d.close()


async def test_the_loop_asks_for_a_screenshot_after_no_such_control():
    from backend.companion.autopilot import loop as L
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import Lane
    from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider

    class Driver(FakeDriver):
        wanted = 0

        def want_screenshot(self):
            self.wanted += 1

    d = Driver([Screen("a", [FakeControl("button", "Shuffle")], title="Spotify", where="Spotify")], lane=Lane.DESKTOP)
    ap = L.Autopilot(goal="play my liked songs", driver=d, decider=ScriptDecider(["click @99", 'done "x"']),
                     host=FakeHost(), enabled=lambda: True)
    await ap.run()
    assert d.wanted == 1


async def test_no_screenshot_while_a_secure_field_has_focus(app):
    app.focused = lambda: {"kind": "edit", "name": "Password", "password": True}
    d = _driver()
    assert (await d.observe()).image is None and d.turn.steps("observe_via") == []
    await d.close()


async def test_no_screenshot_when_the_screen_policy_is_never(app, monkeypatch):
    from backend.companion import intent_config

    real = intent_config.get
    monkeypatch.setattr(intent_config, "get", lambda k: "never" if k == "screen_policy" else real(k))
    d = _driver()
    assert (await d.observe()).image is None
    await d.close()


def test_the_screenshot_is_the_same_capture_as_guides():
    """platform.capture (session.CompanionHost.capture calls the same): Oculiz's own windows are left out."""
    import inspect

    from backend.companion import session

    assert "platform.get().capture(monitor)" in inspect.getsource(session.CompanionHost.capture)
    assert "P.capture(mon)" in inspect.getsource(DesktopDriver._screenshot)


def test_the_autopilot_route_only_lists_models_that_take_images():
    """H2 sends the screenshot on the autopilot kind. The worker's route for it (AI_MODELS_GEMINI_AUTOPILOT, then
    AI_MODELS_OR_AUTOPILOT) must name only models that read images (Gemini); the routing itself (Gemini, then paid
    zero-retention OpenRouter, never free or Workers AI, with a picture too) is tests/test_worker_autopilot_route.py::
    test_decide_with_a_picture_takes_the_same_route."""
    import re
    from pathlib import Path

    toml = (Path(__file__).resolve().parents[1] / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    for var in ("AI_MODELS_GEMINI_AUTOPILOT", "AI_MODELS_OR_AUTOPILOT"):
        models = re.search(rf'^{var}\s*=\s*"([^"]*)"', toml, re.M).group(1).split(",")
        assert models and all(re.match(r"^(google/)?gemini-", m.strip()) for m in models), (var, models)
