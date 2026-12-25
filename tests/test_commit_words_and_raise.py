"""Bugs 64, 66, 67 and 119. 64: a window already on top is not raised again, its app is only made active. 66: a short name
in a script with vowel signs has words. 67: Enter on a focused button that backs out (Cancel, Close) isn't a send. 119: the card
for ending a call isn't reworded as a send. A real send always asks. Fakes only."""

from __future__ import annotations

import unicodedata

import pytest

from backend.companion import ax, commits, gate
from backend.companion.autopilot import tiers
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.gated import key_focus
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation, Tier
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import ALLOW, CONFIRM, Safety
from backend.companion.platform import mac
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_t1 import allow

GOAL = "send hi to Tarun on Orbix"

# -- 66: does a name have words ----------------------------------------------------------------------------------------
WORDS = ["खोजें", "हाँ", "ठीक", "बंद", "पीछे", "रद्द", "தேடு", "ਖੋਜ", "ค้นหา", "بحث", "חפש", "検索", "Go", "OK"]
NO_WORDS = ["", "➤", "X", "é", "e\u0301", "✈️", "ℹ️", "1️⃣", "®️", "\u093e", "icon", "paper plane", "✓", "\ue001"]


@pytest.mark.parametrize("name", WORDS)
def test_a_short_name_in_any_script_has_words(name):
    for form in ("NFC", "NFD"):
        n = unicodedata.normalize(form, name)
        assert commits._has_words(n) and gate._has_words(n), form


@pytest.mark.parametrize("name", NO_WORDS)
def test_a_symbol_a_letter_and_an_icon_have_none(name):
    assert not commits._has_words(name) and not gate._has_words(name)


@pytest.mark.parametrize("name, kind", [("खोजें", ""), ("बंद", ""), ("भेजें", "send"), ("भेजो", "send"), ("", "send"), ("➤", "send")])
def test_in_a_task_that_sends_only_a_send_or_a_wordless_button_is_one(name, kind):
    assert commits.of_press(name, "button", build(GOAL)) == kind


# -- 67: Enter on a focused button ---------------------------------------------------------------------------------------
def on(*controls, title="Chat"):
    return Observation(lane=Lane.DESKTOP, where="Orbix", title=title, data_text="", controls=tuple(
        Control(ref=n, role=role, name=name, state=frozenset({"focused"} if f else ()))
        for n, (role, name, f) in enumerate(controls, 1)))


async def judged(obs, key="Enter", goal=GOAL, old=False):
    s = Safety(None)
    s.look_is_old = old
    return await s.assess(Command(CommandKind.KEY, key=key), None, obs, Mode.DRIVE, goal)


def at_the_gate(role, name, key="Enter", obs=None):
    return commits.of_focused_key(key, key_focus(name, role, screen=obs or on((role, name, True))), None, words=(GOAL,))


@pytest.mark.parametrize("role, name", [("button", "Cancel"), ("button", "Not now"), ("menuitem", "Close"),
                                        ("link", "Back"), ("button", "\u200eCancel")])
async def test_enter_on_a_button_that_backs_out_never_asks(role, name):
    o = on((role, name, True), ("textbox", "Message", False))
    assert (await judged(o)).action == ALLOW and at_the_gate(role, name) == ""
    assert tiers.check(Command(CommandKind.KEY, key="Enter"), o, build(GOAL)).tier != Tier.ASK


SENDS = [("button", "Send"), ("button", ""), ("button", "➤"), ("button", "भेजें"), ("textbox", ""), ("textbox", "Message"),
         ("textbox", "Orbix box"), ("", ""), ("link", "Send"), ("group", "Cancel"), ("checkbox", "Remember"),
         # not known to back out: a Send in a language no list here has may be one of these
         ("button", "Küldés"), ("button", "Leave"), ("button", "रद्द"), ("button", "Rename"), ("link", "Help"),
         ("button", "Cancel and send"), ("button", "Close\u200bdeal"), ("button", "Can\u200bcel")]


@pytest.mark.parametrize("role, name", SENDS)
async def test_a_real_send_and_a_place_that_may_send_still_ask(role, name):
    assert (await judged(on((role, name, True)))).action == CONFIRM
    assert at_the_gate(role, name) == commits.SEND


@pytest.mark.parametrize("key", ["cmd+enter", "ctrl+enter"])
async def test_the_send_shortcut_asks_wherever_the_keyboard_is(key):
    assert (await judged(on(("button", "Cancel", True)), key)).action == CONFIRM
    assert at_the_gate("button", "Cancel", key) == commits.SEND


async def test_an_old_look_never_waves_enter_through():
    o = on(("button", "Cancel", True), ("textbox", "", False))
    assert (await judged(o, old=True)).action == CONFIRM and (await judged(o)).action == ALLOW


@pytest.mark.parametrize("box", ["", "Message"])
async def test_a_text_box_that_has_the_keyboard_too_asks(box):
    o = on(("button", "Cancel", True), ("textbox", box, True))
    assert (await judged(o)).action == CONFIRM
    assert tiers.check(Command(CommandKind.KEY, key="Enter"), o, build(GOAL)).tier == Tier.ASK


async def test_nothing_focused_asks_as_before():
    assert (await judged(on(("button", "Cancel", False)))).action == CONFIRM


@pytest.mark.parametrize("goal, name, kind", [("buy the lamp", "Pay now", "pay"), ("buy the lamp", "Confirm", "pay"),
                                              ("fill in and submit the form", "Submit", "submit")])
async def test_a_button_that_pays_or_submits_asks_on_enter(goal, name, kind):
    o = on(("button", name, True))
    v = await judged(o, goal=goal)
    assert v.action == CONFIRM and Safety(None).commit_of(Command(CommandKind.KEY, key="Enter"), None, o, goal) == kind


def engine(screens, replies, goal=GOAL):
    allow(Mode.DRIVE)
    d = FakeDriver(screens, lane=Lane.DESKTOP)
    host = RecHost(confirm=False)
    e = Engine(goal=goal, driver=d, planner=ScriptedPlanner(replies + ['done "ok"\n'] * 3), host=host,
               actor=DirectActor(d), mode=Mode.DRIVE)
    return e, host


def focused(role, name):
    return FakeControl(role, name, state=frozenset({"focused"}))


async def test_enter_on_cancel_runs_with_no_card():
    e, host = engine([Screen("chat", [focused("button", "Cancel"), FakeControl("textbox", "Message")], where="Orbix",
                             title="Chat")], ['key "Enter"\n'])
    await e.run()
    assert host.cards == [] and [c.key for c, _ in e.actor.calls] == ["Enter"]


async def test_enter_after_another_step_of_the_same_reply_asks():
    """The look says Cancel has the keyboard, but a click since then may have put it in the message box."""
    e, host = engine([Screen("chat", [focused("button", "Cancel"), FakeControl("textbox", "")], where="Orbix",
                             title="Chat")], ['click @2\nkey "Enter"\n'])
    await e.run()
    assert len(host.cards) == 1 and not any(c.kind == CommandKind.KEY for c, _ in e.actor.calls)


# -- 119: the card says what the press does -------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["Enter", "Space"])
@pytest.mark.parametrize("name, title", [("Leave", "Orbix Meeting"), ("Leave meeting", "Orbix")])
async def test_the_card_for_a_focused_leave_ends_the_meeting(key, name, title):
    e, host = engine([Screen("m", [focused("button", name), FakeControl("textbox", "Message")], where="Orbix",
                             title=title)], [f'key "{key}"\n'])
    await e.run()
    assert len(host.cards) == 1 and "meeting" in host.cards[0]
    assert "Send" not in host.cards[0] and not e.actor.calls


async def test_the_card_for_a_send_is_worded_as_before():
    e, host = engine([Screen("chat", [focused("textbox", "Message")], where="Orbix", title="Chat")], ['key "Enter"\n'])
    await e.run()
    assert len(host.cards) == 1 and host.cards[0].startswith("Send")


# -- 64: a window already on top -------------------------------------------------------------------------------------------
R = (0, 40, 1000, 800)


def info(n, pid, rect=R, title="", layer=0):
    x, y, w, h = rect
    return {"kCGWindowOwnerName": f"App{pid}", "kCGWindowOwnerPID": pid, "kCGWindowNumber": n, "kCGWindowName": title or f"W{n}",
            "kCGWindowLayer": layer, "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h}}


class Desk(mac.MacSource):
    """The system's window list, front first, and which app is active. `obeys`: making an app active works."""

    def __init__(self, *infos, active=0, obeys=True):
        self.infos, self.active, self.obeys, self.did = list(infos), active, obeys, []

    def window_infos(self):
        return self.infos

    def own_pids(self):
        return set()

    def bundle_id(self, pid):
        return f"app.{pid}"

    def workspace_front(self):
        return self.active, ""

    def focused_window_rect(self, pid):
        return None

    def monitors(self):
        return []


@pytest.fixture
def show(monkeypatch):
    monkeypatch.setattr(mac, "SHOW_WAIT_S", 0.05)

    def go(desk, hwnd=1, pid=70, rect=R):
        def activate(p):
            desk.did.append("activate")
            if desk.obeys:
                desk.active = p
                first = next(w for w in desk.infos if w["kCGWindowOwnerPID"] == p)
                desk.infos.sort(key=lambda w: w is not first)  # macOS brings its own first window forward
            return desk.obeys

        def raise_window(p, *a, **k):
            desk.did.append("raise")
            desk.active = p
            desk.infos.sort(key=lambda w: w["kCGWindowNumber"] != hwnd)
            return True
        monkeypatch.setattr(ax, "is_active", lambda p: desk.active == p, raising=False)
        monkeypatch.setattr(ax, "make_active", activate, raising=False)
        monkeypatch.setattr(ax, "raise_window", raise_window)
        monkeypatch.setattr(mac, "_activate_app", activate, raising=False)
        return mac.MacPlatform(desk).show_window({"hwnd": hwnd, "pid": pid, "rect": list(rect)}), desk
    return go


def test_on_top_and_not_active_is_only_made_active(show):
    ok, desk = show(Desk(info(1, 70), info(2, 71), active=71))
    assert ok and "raise" not in desk.did and desk.active == 70


BESIDE = (1200, 40, 1000, 800)
FULL = {
    "another app's window over it": lambda: Desk(info(2, 71, (100, 100, 400, 400)), info(1, 70), active=71),
    "its app's other window in front": lambda: Desk(info(3, 70, BESIDE), info(1, 70), active=71),
    "its app is active already": lambda: Desk(info(1, 70), info(2, 71), active=70),
    "not in the window list": lambda: Desk(info(2, 71), active=71),
    "the app doesn't come": lambda: Desk(info(1, 70), info(2, 71), active=71, obeys=False),
}


@pytest.mark.parametrize("why", FULL)
def test_anything_else_is_raised_as_before(show, why):
    ok, desk = show(FULL[why]())
    assert ok and desk.did.count("raise") == 1


def test_a_window_beside_it_or_a_strip_of_its_own_isnt_over_it(show):
    for ahead in (info(2, 71, BESIDE), info(4, 70, (0, 40, 1000, 40))):
        ok, desk = show(Desk(ahead, info(1, 70), active=71))
        assert ok and "raise" not in desk.did
