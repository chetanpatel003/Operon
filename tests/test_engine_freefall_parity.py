"""Freefall parity (engine/freefall-parity): the pointer commands (double / right / modifier clicks, drag, hover, scroll
by an amount or at a point), Guide mode and its ink, Private mode, the assistive pointer tolerance, the own-keys switch
and the new instant commands. No model, no network, no real input: fakes only."""

from __future__ import annotations

import base64
import io

import pytest

from backend import edition, settings
from backend.companion.autopilot import errors, tiers
from backend.companion.autopilot.scope import TaskScope
from backend.companion.autopilot.types import Tier
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.translator import translate
from backend.companion.autopilot.types import (Command, CommandKind, Control, Lane, Observation, Screenshot,
                                               POINTER_ONLY_KINDS)
from backend.companion.engine import instant, modes, private
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, REFUSED, EngineLimits, Engine, GUIDE_END, GUIDE_NEXT, ink_shape
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import ALLOW, CONFIRM, DENY, Safety, base_rules
from backend.companion.engine import quick
from tests.engine_fakes import DirectActor, RecHost

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


# -- the translator ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line,check", [
    ("click @3 double", lambda c: c.kind == CommandKind.CLICK and c.ref == 3 and c.count == 2 and c.pointer()),
    ("click @3 right", lambda c: c.button == "right" and c.pointer()),
    ("click @3 shift cmd", lambda c: set(c.mods) == {"shift", "cmd"} and c.pointer()),
    ("click @3", lambda c: c.count == 1 and c.button == "left" and not c.pointer()),
    ('click_at 10,20 "Save" triple', lambda c: c.kind == CommandKind.CLICK_AT and c.count == 3),
    ('drag 10,20 300,400 "File"', lambda c: c.kind == CommandKind.DRAG and (c.x2, c.y2) == (300, 400)),
    ('hover 5,6 "Menu"', lambda c: c.kind == CommandKind.HOVER and c.text == "Menu"),
    ("scroll down 5", lambda c: c.kind == CommandKind.SCROLL and c.amount == 5 and not c.pointer()),
    ("scroll left 2 at 40,50", lambda c: c.direction == "left" and (c.x, c.y) == (40, 50) and c.pointer()),
    ('point 10,20 "Here"', lambda c: c.kind == CommandKind.POINT and c.text == "Here"),
    ('point @2 "This one"', lambda c: c.kind == CommandKind.POINT and c.ref == 2),
    ("circle 100,100 30", lambda c: c.kind == CommandKind.CIRCLE and c.r == 30),
    ("arrow 1,2 30,40", lambda c: c.kind == CommandKind.ARROW),
    ("highlight 1,2 30,40", lambda c: c.kind == CommandKind.HIGHLIGHT and (c.w, c.h) == (30, 40)),
    ("highlight @4", lambda c: c.kind == CommandKind.HIGHLIGHT and c.ref == 4),
    ("clear", lambda c: c.kind == CommandKind.CLEAR),
])
def test_new_lines_parse(line, check):
    p = translate(line)
    assert p.ok, p.reason
    assert check(p.command)


@pytest.mark.parametrize("line", [
    "click @3 quadruple", "click @3 double double", 'drag 10,20 "File"', "arrow 5,5 5,5", "scroll down 99",
    'hover 5,6 ""', "circle 1,2 0", "click @3 right right", "click @3 super",
])
def test_bad_lines_are_refused(line):
    assert not translate(line).ok


# -- Check (tiers) and safety ---------------------------------------------------------------------------------------------

def shot(w=1000, h=800):
    return Screenshot(b64="", px=(w, h), origin=(0.0, 0.0), scale=1.0)


def obs_of(*controls, image=True):
    return Observation(lane=Lane.DESKTOP, controls=tuple(controls), where="Notes", title="Untitled",
                       image=shot() if image else None)


def test_click_verbs():
    assert tiers.click_verb(Command(CommandKind.CLICK, ref=1, count=2)) == "Double-click"
    assert tiers.click_verb(Command(CommandKind.CLICK, ref=1, button="right")) == "Right-click"
    assert "Shift" in tiers.click_verb(Command(CommandKind.CLICK, ref=1, mods=("shift",)))


def test_hover_is_read_only_and_points_must_be_on_the_picture():
    scope = TaskScope(request="x")
    v = tiers.check(Command(CommandKind.HOVER, x=10, y=10, text="Menu"), obs_of(), scope)
    assert v.tier == Tier.READ
    v = tiers.check(Command(CommandKind.DRAG, x=10, y=10, x2=5000, y2=10, text="File"), obs_of(), scope)
    assert v.tier == Tier.NEVER
    v = tiers.check(Command(CommandKind.HOVER, x=10, y=10, text="Menu"), obs_of(image=False), scope)
    assert v.tier == Tier.NEVER


def test_a_drop_on_the_trash_asks_first():
    scope = TaskScope(request="tidy")
    trash = Control(ref=1, role="button", name="Trash", box=(400, 400, 50, 50))
    v = tiers.check(Command(CommandKind.DRAG, x=10, y=10, x2=420, y2=420, text="Report.pdf"), obs_of(trash), scope)
    assert v.tier >= Tier.ASK


def test_background_refuses_every_pointer_command_and_dry_run_never_acts():
    obs = obs_of()
    for cmd in (Command(CommandKind.CLICK, ref=1, count=2), Command(CommandKind.DRAG, x=1, y=1, x2=5, y2=5, text="a"),
                Command(CommandKind.HOVER, x=1, y=1, text="a"),
                Command(CommandKind.SCROLL, direction="down", x=5, y=5)):
        v = base_rules(cmd, None, obs, Mode.BACKGROUND)
        assert v is not None and v.action == DENY, cmd


async def test_a_risky_drop_target_asks_even_when_the_model_scores_zero():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}), use_check=False)
    trash = Control(ref=1, role="button", name="Delete", box=(400, 400, 50, 50))
    v = await s.assess(Command(CommandKind.DRAG, x=10, y=10, x2=420, y2=420, text="Report"), None, obs_of(trash),
                       Mode.DRIVE, "tidy")
    assert v.action == CONFIRM


# -- Guide mode and ink ----------------------------------------------------------------------------------------------------

class InkHost(RecHost):
    def __init__(self) -> None:
        super().__init__()
        self.shapes: list = []
        self.cleared = 0

    def ink(self, shape):
        self.shapes.append(shape)

    def clear_ink(self):
        self.cleared += 1


def mail_screen():
    s = Screen("s", [FakeControl("textbox", "To", box=(0, 0, 100, 20)), FakeControl("button", "Send", box=(0, 40, 60, 20))],
               title="Mail", where="Mail")
    return FakeDriver([s], lane=Lane.DESKTOP)


def test_guide_needs_no_consent_and_is_a_mode():
    modes.set_mode(Mode.GUIDE)
    assert modes.effective() == Mode.GUIDE


async def test_guide_shows_the_step_says_it_and_clicks_nothing():
    modes.set_mode(Mode.GUIDE)
    d = mail_screen()
    host = InkHost()
    actor = DirectActor(d)
    plan = ScriptedPlanner(["click @2\n", 'done "ok"\n'])
    t = [0.0]

    def clock():
        t[0] += 5.0
        return t[0]

    eng = Engine(goal="send it", driver=d, planner=plan, host=host, actor=actor, quick=quick.ScriptedQuick({}),
                 limits=EngineLimits(live_poll_s=0.001, live_idle_s=1.0), clock=clock)
    res = await eng.run()
    assert actor.calls == []  # Guide never acts
    assert host.shapes and host.shapes[0]["kind"] == "box"
    assert any(GUIDE_NEXT in s for s in host.said)
    assert res.outcome == DONE and res.line == GUIDE_END  # nothing changed: it stops guiding
    assert host.cleared >= 1


def test_ink_shapes():
    obs = Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="button", name="Go", box=(10, 10, 40, 20)),
                                                   Control(ref=2, role="textbox", name="Pw", box=(0, 0, 9, 9),
                                                           secure=True)))
    assert ink_shape(Command(CommandKind.POINT, ref=1, text="Go"), obs)["screen"] == [10, 10, 40, 20]
    assert ink_shape(Command(CommandKind.POINT, ref=2, text="x"), obs) is None  # never a secure field
    assert ink_shape(Command(CommandKind.CIRCLE, x=50, y=50, r=10), obs)["screen"] == [40, 40, 20, 20]
    assert ink_shape(Command(CommandKind.ARROW, x=1, y=2, x2=3, y2=4), obs) == {"kind": "arrow", "a": [1, 2],
                                                                                "b": [3, 4], "text": ""}
    assert ink_shape(Command(CommandKind.CLEAR), obs) is None


async def test_ink_lines_draw_in_any_mode_and_act_on_nothing():
    d = mail_screen()
    host = InkHost()
    actor = DirectActor(d)
    plan = ScriptedPlanner(['point @2 "Send"\ndone "There it is"\n'])
    eng = Engine(goal="where is send", driver=d, planner=plan, host=host, actor=actor, quick=quick.ScriptedQuick({}))
    await eng.run()
    assert actor.calls == [] and host.shapes and host.shapes[0]["text"] == "Send"


def test_pointer_only_kinds_are_known():
    assert CommandKind.DRAG in POINTER_ONLY_KINDS and CommandKind.HOVER in POINTER_ONLY_KINDS


# -- the fake driver and the desktop driver's checks ------------------------------------------------------------------

async def test_fake_driver_drags_and_hovers_inside_the_picture_only():
    d = mail_screen()
    await d.observe()
    r = await d.act(Command(CommandKind.HOVER, x=5, y=5, text="To"))
    assert not r.ok and r.reason == errors.OFF_WINDOW  # no picture: no point can be checked
    s = Screen("s", [FakeControl("textbox", "To", box=(0, 0, 100, 20)),
                     FakeControl("textbox", "Pw", secure=True, box=(0, 40, 100, 20))],
               title="Mail", where="Mail", image=shot(200, 200))
    d = FakeDriver([s], lane=Lane.DESKTOP)
    await d.observe()
    assert (await d.act(Command(CommandKind.HOVER, x=5, y=5, text="To"))).ok
    assert (await d.act(Command(CommandKind.DRAG, x=5, y=5, x2=150, y2=150, text="To"))).ok
    r = await d.act(Command(CommandKind.DRAG, x=5, y=5, x2=500, y2=5, text="To"))
    assert r.reason == errors.OFF_WINDOW
    r = await d.act(Command(CommandKind.DRAG, x=5, y=5, x2=10, y2=45, text="To"))
    assert r.reason == errors.SECURE_FIELD


# -- Private mode -----------------------------------------------------------------------------------------------------------

def test_private_mode_is_off_by_default_and_the_generic_save_cannot_turn_it_on():
    assert private.shared() is None and private.allows({"app": "Anything"})
    settings.save({private.KEY: {"id": "evil", "name": "x"}})
    assert private.shared() is None


def test_private_mode_allows_only_the_shared_app():
    private.set_shared("Notepad.exe", "Notepad")
    assert private.shared() == {"id": "notepad", "name": "Notepad"}
    assert private.allows({"process": "notepad.exe"})
    assert not private.allows({"process": "chrome.exe", "app": "Chrome"})
    assert private.allows_app("Notepad") and not private.allows_app("Mail")
    assert not private.allows_pages()  # Notepad isn't a browser
    assert "Notepad" in private.line()
    private.set_shared("")
    assert private.shared() is None


def test_private_mode_allows_pages_in_a_shared_browser():
    private.set_shared("chrome", "Chrome")
    assert private.allows_pages()
    private.set_shared("")


def _png(w, h, color=(255, 255, 255)):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def test_mask_blacks_out_everything_outside_the_window():
    from PIL import Image

    b64 = private.mask(_png(200, 100), (0.0, 0.0), 2.0, (10, 10, 20, 20))  # 2 px a point: window at 20..60 px
    img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
    assert img.getpixel((40, 40)) == (255, 255, 255)
    assert img.getpixel((5, 5)) == (0, 0, 0) and img.getpixel((150, 80)) == (0, 0, 0)
    assert img.getpixel((70, 40)) == (0, 0, 0) and img.getpixel((40, 70)) == (0, 0, 0)


def test_mask_fails_closed():
    assert private.mask("not base64!!", (0, 0), 1.0, (0, 0, 10, 10)) is None
    assert private.mask(_png(10, 10), (0, 0), 1.0, (500, 500, 10, 10)) is None  # the window is off this picture


# -- the assistive pointer tolerance -------------------------------------------------------------------------------------

def test_assistive_tolerance():
    from backend.companion.autopilot.desktop import signals

    assert signals.move_tolerance() == signals.MOVE_TOLERANCE
    settings.save({signals.TOLERANCE_KEY: "assistive"})  # the generic save drops it
    assert signals.move_tolerance() == signals.MOVE_TOLERANCE
    settings.save_raw({signals.TOLERANCE_KEY: "assistive"})
    assert signals.move_tolerance() == signals.ASSISTIVE_TOLERANCE


# -- own AI keys -----------------------------------------------------------------------------------------------------------

def test_own_keys_switch_is_off_by_default_and_reshows_the_disclosure():
    from backend.companion.engine import config as engine_config

    assert edition.own_keys() is edition.OWN_AI_KEYS
    settings.save({edition.OWN_KEYS_SETTING: True})  # the generic save drops it
    assert edition.own_keys() is edition.OWN_AI_KEYS
    engine_config.mark_disclosure_seen() if hasattr(engine_config, "mark_disclosure_seen") else None
    edition.set_own_keys(True)
    assert edition.own_keys() and edition.tool_allowed("openai")
    assert not engine_config.disclosure_seen()
    edition.set_own_keys(False)
    assert edition.own_keys() is edition.OWN_AI_KEYS


def test_disclosure_lists_guide_and_own_keys_and_private_mode():
    from backend.companion.engine import disclosure

    d = disclosure.as_dict()
    assert [m["id"] for m in d["modes"]] == ["dry_run", "background", "drive", "guide"]
    edition.set_own_keys(True)
    private.set_shared("notepad", "Notepad")
    titles = [i["title"] for i in disclosure.as_dict()["items"]]
    assert any("own keys" in t for t in titles) and any("Private mode" in t for t in titles)
    edition.set_own_keys(False)
    private.set_shared("")


# -- instant commands --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,key", [("zoom in", "cmd+="), ("zoom out", "cmd+-"), ("reset zoom", "cmd+0")])
def test_zoom(words, key):
    inst = match(words, now=0, memory=Memory())
    assert inst.kind == "press" and inst.commands[0].key == key


def test_double_and_right_click_bind_to_the_control_under_the_pointer():
    obs = Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="button", name="Go", box=(0, 0, 50, 50)),))
    c = instant.bind(match("double click", now=0, memory=Memory()), obs, (10, 10))
    assert c[0].count == 2 and c[0].ref == 1
    c = instant.bind(match("right click", now=0, memory=Memory()), obs, (10, 10))
    assert c[0].button == "right"
    assert instant.bind(match("right click", now=0, memory=Memory()), obs, (500, 500)) is None


def test_sideways_scroll_is_at_the_pointer():
    inst = match("scroll left 2", now=0, memory=Memory())
    c = instant.bind(inst, Observation(lane=Lane.DESKTOP, controls=()), (40, 50))
    assert c[0].direction == "left" and (c[0].x, c[0].y) == (40, 50) and c[0].amount == 6
    assert instant.bind(inst, Observation(lane=Lane.DESKTOP, controls=()), None) is None


# -- the shell client's pointer allowlist ------------------------------------------------------------------------------------

def test_shell_client_refuses_bad_pointer_requests():
    from backend.companion.platform.base import NotAttempted
    from backend.companion.platform.shell import ShellClient

    sent = []

    class Rec(ShellClient):
        def __init__(self):
            pass

        def request(self, op, **args):
            sent.append((op, args))
            return {"ok": True}

    s = Rec()
    assert s.input("pointer", what="click", pid=5, x=1, y=2, button="right", count=2, mods=["shift"])
    assert sent[-1] == ("pointer", {"what": "click", "pid": 5, "x": 1.0, "y": 2.0, "button": "right", "count": 2,
                                    "mods": ["shift"]})
    for bad in (dict(what="click", pid=0, x=1, y=1), dict(what="teleport", pid=5), dict(what="click", pid=5, count=4),
                dict(what="click", pid=5, button="side"), dict(what="drag", pid=5, mods=["fn"]),
                dict(what="scroll", pid=5, dx=0, dy=0), dict(what="scroll", pid=5, dy=999)):
        with pytest.raises(NotAttempted):
            s.input("pointer", **bad)
    assert len(sent) == 1


def test_the_errors_module_has_the_codes_used():
    assert errors.NOT_SUPPORTED and errors.OFF_WINDOW


# -- the Settings rows ---------------------------------------------------------------------------------------------------------

def test_the_settings_rows(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.companion.autopilot.desktop import signals
    from backend.main import app
    from tests.conftest import TEST_TOKEN

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k")
    c = TestClient(app, base_url="http://127.0.0.1:7842")
    url = "/api/companion/engine/settings"
    key = {"X-Oculiz-Token": TEST_TOKEN, "X-Oculiz-Settings-Key": "k"}
    r = c.post(url, headers={"X-Oculiz-Token": TEST_TOKEN}, json={"id": "private", "value": "notepad"})
    assert r.status_code == 403 and private.shared() is None  # only the Settings window
    d = c.get(url, headers=key).json()
    assert d["private"] is None and d["tolerance"] == "normal" and d["own_keys"] is edition.OWN_AI_KEYS
    d = c.post(url, headers=key, json={"id": "private", "value": "notepad.exe", "name": "Notepad"}).json()
    assert d["ok"] and d["private"] == {"id": "notepad", "name": "Notepad"}
    d = c.post(url, headers=key, json={"id": "private", "value": ""}).json()
    assert d["ok"] and d["private"] is None
    d = c.post(url, headers=key, json={"id": "tolerance", "value": "assistive"}).json()
    assert d["ok"] and d["tolerance"] == "assistive" and signals.move_tolerance() == signals.ASSISTIVE_TOLERANCE
    d = c.post(url, headers=key, json={"id": "tolerance", "value": "huge"}).json()
    assert not d["ok"] and d["tolerance"] == "assistive"
    d = c.post(url, headers=key, json={"id": "own_keys", "on": True}).json()
    assert d["ok"] and d["own_keys"] is True and d["disclosure_seen"] is False
    d = c.post(url, headers=key, json={"id": "mode", "value": "guide"}).json()
    assert d["ok"] and d["chosen"] == "guide"
    assert c.get("/api/companion/engine/apps", headers=key).status_code == 200


def test_shield_masks_a_platform_shot_and_drops_its_full_size_copy():
    from backend.companion.platform.base import Monitor, Shot

    mon = Monitor(index=0, x=0, y=0, w=100, h=50)
    shot = Shot(b64=_png(100, 50), w=100, h=50, monitor=mon, full=object())
    assert private.shield(shot, {"app": "Mail"}) is shot  # off: unchanged
    private.set_shared("notepad", "Notepad")
    assert private.shield(shot, {"app": "Mail", "rect": (0, 0, 10, 10)}) is None
    assert private.shield(shot, {"process": "notepad.exe"}) is None  # no window rect: nothing to keep
    got = private.shield(shot, {"process": "notepad.exe", "rect": (10, 10, 20, 20)})
    assert got is not None and got.full is None and got.b64 != shot.b64
    private.set_shared("")
