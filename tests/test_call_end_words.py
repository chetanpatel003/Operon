"""Bugs 40 and 41. 40 (live, 24 Dec, eng-eec129307c): "leave call" was pressed, the next look still showed the call, the
planner pressed it again, and that press was refused off_window: the first one had ended the call. A press whose window
or control is gone afterwards isn't pressed again elsewhere, and isn't a failure. 41: the card for a bare "Leave" says
what the window says it is (a meeting), not "the call". Fakes only."""

from __future__ import annotations

import copy

import pytest

from backend.companion import commits, gate, platform
from backend.companion.autopilot import gated, tiers
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane
from backend.companion.commits import END
from backend.companion.engine import quick
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import CONFIRM, Safety
from backend.companion.platform.base import Monitor, NoPlatform, Windows
from tests.engine_fakes import DirectActor, RecHost
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)
from tests.test_ending_a_call_asks import SEND_LINK, _btn, _click, _obs
from tests.test_engine_t1 import allow

LEAVE = "Leave"
CALL = {"hwnd": 11, "pid": 60, "app": "Quarkle", "process": "quarkle", "title": "Team - group video call",
        "rect": [0, 0, 1000, 800]}
CHATS = dict(CALL, hwnd=12, title="Quarkle", rect=[0, 40, 1000, 700])
AT = [900, 700, 60, 30]


# -- 40: the driver -------------------------------------------------------------------------------------------------------
class App(NoPlatform):
    """An app with a call window over its chats. Both have a "Leave" button (the chats' leaves the group)."""

    name = "fake"

    def __init__(self, other_at=AT):
        self.open = [dict(CALL), dict(CHATS)]
        self.has = {11: [{"kind": "button", "name": LEAVE, "rect": list(AT), "state": []}],
                    12: [{"kind": "button", "name": LEAVE, "rect": list(other_at), "state": []}]}
        self.clicks, self.pressed = [], []

    def displays(self):
        return [Monitor(0, 0, 0, 1920, 1080, 1.0, True)]

    def windows(self, area=None, point=None):
        return Windows(front=dict(self.open[0]), stack=[dict(w) for w in self.open], popups=[],
                       displays=self.displays(), under=dict(self.open[0]))

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        return copy.deepcopy(self.has.get(window.get("hwnd"), []))

    def element_at(self, x, y, *a, **k):
        c = next((c for c in self.has[self.open[0]["hwnd"]] if c["rect"][0] <= x < c["rect"][0] + c["rect"][2]
                  and c["rect"][1] <= y < c["rect"][1] + c["rect"][3]), None)
        return dict(c, pid=60) if c else None

    def cursor(self):
        return (5, 5)

    def focused(self):
        return None

    def show_window(self, window):
        return True

    def input(self, kind, **a):
        if kind == "click" or a.get("what") == "click":  # not the pointer moving there
            self.clicks.append((self.open[0]["hwnd"], a.get("x"), a.get("y")))
            self.after_click()
        return True

    def after_click(self):
        pass

    def perform(self, element, action, value=None):
        self.pressed.append((self.open[0]["hwnd"], action))
        self.end()  # Background's own check sees the call go
        return True

    def end(self):
        self.open = [dict(CHATS)]


@pytest.fixture
def app():
    p = App()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def driver(drive=True):
    d = DesktopDriver(Turn(), dict(CALL), poll=False, watch=False)
    d.drive, d.user_asked = drive, True
    d.scope.already_open.clear()  # the call had the whole screen: its chats weren't on it when the task began
    return d


def press(d, obs, at=False):
    c = next(c for c in obs.controls if c.name == LEAVE)
    if at:
        return Command(CommandKind.CLICK_AT, x=c.box[0] + 30, y=c.box[1] + 15, text=LEAVE)
    return Command(CommandKind.CLICK, ref=c.ref)


@pytest.mark.parametrize("first,second", [(False, False), (True, True), (False, True), (True, False)])
@pytest.mark.parametrize("other_at", [AT, [100, 100, 60, 30]], ids=["same place", "elsewhere"])
async def test_the_same_press_never_lands_in_the_apps_other_window(app, first, second, other_at):
    app.has[12][0]["rect"] = list(other_at)
    d = driver()
    obs = await d.observe()
    assert (await d.act(press(d, obs, first))).ok and app.clicks == [(11, 930, 715)]
    obs = await d.observe()  # the call is still closing: it shows as before
    app.end()
    again = press(d, obs, second)
    assert await d.press_is_over(again)
    r = await d.act(again)
    assert not r.ok and r.reason == errors.NO_SUCH_CONTROL and len(app.clicks) == 1 and app.pressed == []
    await d.close()


async def test_a_window_that_goes_while_the_press_is_on_its_way(app, monkeypatch):
    app.has[12][0]["rect"] = [100, 100, 60, 30]
    d = driver()
    obs = await d.observe()
    await d.act(press(d, obs))
    obs = await d.observe()
    check = d._free_point

    async def then_it_ends(raw):
        app.end()
        return await check(raw)
    monkeypatch.setattr(d, "_free_point", then_it_ends)
    assert not (await d.act(press(d, obs))).ok and len(app.clicks) == 1
    await d.close()


async def test_background_never_presses_it_in_the_other_window(app):
    d = driver(drive=False)
    obs = await d.observe()
    first = press(d, obs)
    assert (await d.act(first)).ok
    n = len(app.pressed) + len(app.clicks)
    assert n
    r = await d.act(first)
    assert not r.ok and r.reason == errors.NO_SUCH_CONTROL and len(app.pressed) + len(app.clicks) == n
    await d.close()


async def test_what_the_new_window_shows_is_pressed_as_ever(app):
    d = driver()
    await d.act(press(d, await d.observe()))
    app.end()
    obs = await d.observe()  # a look at the chats: its own "Leave" is another button
    assert not await d.press_is_over(press(d, obs), obs)
    assert (await d.act(press(d, obs))).ok and [c[0] for c in app.clicks] == [11, 12]
    await d.close()


async def test_the_same_press_in_a_window_that_is_still_there_goes(app):
    d = driver()
    for n in (1, 2):
        obs = await d.observe()
        assert not await d.press_is_over(press(d, obs))
        assert (await d.act(press(d, obs))).ok and len(app.clicks) == n
    await d.close()


async def test_when_the_windows_cannot_be_read_nothing_is_said_to_be_gone(app, monkeypatch):
    d = driver()
    obs = await d.observe()
    await d.act(press(d, obs))
    monkeypatch.setattr(app, "windows", lambda *a, **k: 1 / 0)
    assert not await d.press_is_over(press(d, obs))
    await d.close()


class Wizard(App):
    """Pressing Next closes page n and opens page n + 1: a new window, with its own Next in the same place."""

    def __init__(self, dialog=False):
        super().__init__()
        self.page, self.dialog = 11, dialog
        self.main = dict(CHATS, hwnd=5, title="Setup")
        self.has = {5: [{"kind": "button", "name": "Help", "rect": [10, 60, 60, 30], "state": []}]}
        self._show()

    def _show(self):
        self.has[self.page] = [{"kind": "button", "name": LEAVE, "rect": list(AT), "state": []}]
        page = dict(CALL, hwnd=self.page, rect=[500, 500, 500, 300] if self.dialog else CALL["rect"])
        self.open = [page, dict(self.main)] if self.dialog else [page]

    def after_click(self):
        self.page += 1
        self._show()


@pytest.mark.parametrize("dialog", [False, True], ids=["windows", "dialogs"])
async def test_next_on_each_page_of_a_wizard(monkeypatch, dialog):
    from backend.companion import sensitive

    monkeypatch.setattr(sensitive, "classify", lambda *a, **k: None)  # its unexpected-dialog rule is tested elsewhere
    p = Wizard(dialog)
    prev = platform.install(p)
    try:
        d = DesktopDriver(Turn(), dict(p.main if dialog else CALL), poll=False, watch=False)
        d.drive = True
        d.scope.already_open.clear()
        for page in (11, 12, 13):
            obs = await d.observe()  # a look at this page: its Next is the one meant
            cmd = press(d, obs)
            assert not await d.press_is_over(cmd, obs)
            assert (await d.act(cmd)).ok and p.clicks[-1][0] == page
        assert await d.press_is_over(cmd, obs)  # the page it was on is gone: not from that look
        assert not (await d.act(cmd)).ok and len(p.clicks) == 3
        await d.observe()
        assert await d.press_is_over(cmd, obs)  # nor when the driver has looked at the new page since
        await d.close()
    finally:
        platform.install(prev)


@pytest.mark.parametrize("looks", [True, False])
async def test_a_plus_pressed_three_times(app, looks):
    d = driver()
    obs = await d.observe()
    for n in (1, 2, 3):
        cmd = press(d, obs)
        assert not await d.press_is_over(cmd, obs)
        assert (await d.act(cmd)).ok and len(app.clicks) == n
        obs = await d.observe() if looks else obs
    await d.close()


# -- 40: the engine ---------------------------------------------------------------------------------------------------------
def run_(results, replies, goal="hang up the call", confirm=True):
    allow(Mode.DRIVE)
    call = Screen("call", [FakeControl("button", "leave call"), FakeControl("button", "mute")], where="Quarkle",
                  title="Team - group video call")
    d = FakeDriver([call], lane=Lane.DESKTOP, results=results)
    e = Engine(goal=goal, driver=d, planner=ScriptedPlanner(replies), host=RecHost(confirm=confirm),
               actor=DirectActor(d), mode=Mode.DRIVE)
    return e, d


OK = ActResult(ok=True, changed=None, reason="", ms=1)


def no(why):
    return ActResult(ok=False, changed=None, reason=why, ms=1)


@pytest.mark.parametrize("why", [errors.OFF_WINDOW, errors.NO_SUCH_CONTROL])
async def test_a_press_that_worked_and_cannot_be_repeated_is_no_failure(why):
    e, d = run_([OK, no(why)], ["click @1\n", "click @1\n", 'done "ok"\n'])
    res = await e.run()
    told = e.planner.requests[2].history
    assert "DIDN'T WORK" not in told and "went through" in told and "[failed]" not in told
    assert res.outcome == DONE and e._misses == 0 and not e._failed


async def test_only_once_for_one_press():
    e, d = run_([OK, no("off_window"), no("off_window")], ["click @1\n"] * 3 + ['done "ok"\n'])
    await e.run()
    assert "DIDN'T WORK" in e.planner.requests[3].history


@pytest.mark.parametrize("results,replies", [
    ([no("off_window")], ["click @1\n"]),                                        # never went through
    ([OK, no("off_window")], ["click @1\n", "click @2\n"]),                      # another control
    ([OK, OK, no("off_window")], ["click @1\n", "click @2\n", "click @1\n"]),    # something else was done since
    ([OK, no("control_disabled")], ["click @1\n", "click @1\n"]),                # it is still there
    ([ActResult(ok=True, changed=False, reason="", ms=1), no("off_window")], ["click @1\n", "click @1\n"]),
])
async def test_any_other_refusal_is_told_as_before(results, replies):
    e, d = run_(results, [*replies, 'done "ok"\n'])
    await e.run()
    assert any("DIDN'T WORK" in r.history or "HAS ALREADY FAILED" in r.history for r in e.planner.requests)


async def test_plus_three_times_and_a_press_that_did_nothing_are_pressed_again():
    e, d = run_([OK, OK, OK], ["click @2\nclick @2\nclick @2\n", 'done "ok"\n'], goal="add three")
    real, n = d.act, []

    async def act(cmd):  # the count on the screen goes up with each press
        n.append(1)
        d.screens["call"].controls[2:] = [FakeControl("text", f"Quantity {len(n)}")]
        return await real(cmd)
    d.act = act
    await e.run()
    assert len([c for c in d.calls if c[0] == "act"]) == 3
    nothing = ActResult(ok=True, changed=False, reason="", ms=1)
    e, d = run_([nothing, OK], ["click @2\n", "click @2\n", 'done "ok"\n'], goal="mute me")
    res = await e.run()  # the window is still there: tried again, as before
    assert len([c for c in d.calls if c[0] == "act"]) == 2 and res.outcome == DONE
    assert not any("NOT PRESSED AGAIN" in r.history for r in e.planner.requests)


async def test_a_press_that_is_over_shows_no_card_and_sends_nothing():
    e, d = run_([OK, OK], ["click @1\n", "click @1\n", 'done "ok"\n'], goal=SEND_LINK)
    gone = []

    async def press_is_over(cmd, look=None):
        return bool(e._worked) and not gone.append(cmd)
    d.press_is_over = press_is_over
    res = await e.run()
    assert len(e.host.cards) == 1 and len([c for c in d.calls if c[0] == "act"]) == 1 and gone
    assert "went through" in e.planner.requests[2].history and res.outcome == DONE


# -- 41: the card's words ---------------------------------------------------------------------------------------------------
SCREENS = [("Zoom Meeting", "zoom.us", "meeting"), ("Meeting in General | Microsoft Teams", "Teams", "meeting"),
           ("Huddle with Asha", "Slack", "huddle"), ("Quarterly webinar", "Webex", "webinar"),
           ("Team - group video call", "WhatsApp.Root", "call")]


@pytest.mark.parametrize("title,where,noun", SCREENS)
@pytest.mark.parametrize("button,verb", [("Leave", "Leave"), ("End", "End"), ("Hang up", "End")])
async def test_a_bare_button_takes_the_windows_own_noun(title, where, noun, button, verb):
    o = _obs([_btn(1, button), _btn(2, "Mute")], title=title, where=where)
    want = f"{verb if noun != 'call' else 'End'} the {noun} in {commits.app_label(where)}?"
    assert commits.session_of(o) == noun
    assert tiers.check(_click(1), o, build(SEND_LINK)).card_text == want
    for use_check in (True, False):
        v = await Safety(quick.ScriptedQuick({quick.RISK: 0.0}), use_check=use_check).assess(
            _click(1), o.control(1), o, Mode.DRIVE, SEND_LINK)
        assert v.action == CONFIRM and v.card == want
    d = gate.only_commits(gate.Decision(gate.PASS, "in_scope", ""), "click", {}, label=button, app=where,
                          user_words=(SEND_LINK,), screen=gated.screen_of(_click(1), o))
    assert d.verdict == gate.ASK and d.summary == want


async def test_a_shortcut_that_closes_the_window_says_it_too():
    o = _obs([_btn(1, "Mute")], title="Zoom Meeting", where="zoom.us")
    key = Command(CommandKind.KEY, key="cmd+w")
    want = "End the meeting in Zoom?"
    assert tiers.check(key, o, build(SEND_LINK)).card_text == want
    v = await Safety(quick.ScriptedQuick({quick.RISK: 0.0})).assess(key, None, o, Mode.DRIVE, SEND_LINK)
    assert v.card == want
    d = gate.only_commits(gate.Decision(gate.PASS, "in_scope", ""), "key", {"key": "cmd+w"}, app="zoom.us",
                          control={"focus": gated.key_focus("Message", "edit", screen=o)}, user_words=(SEND_LINK,))
    assert d.summary == want


def test_a_buttons_own_noun_comes_first():
    o = _obs([_btn(1, "Leave call")], title="Zoom Meeting", where="zoom.us")
    assert tiers.check(_click(1), o, build(SEND_LINK)).card_text == "End the call in Zoom?"


def test_the_noun_comes_from_another_button_when_the_title_has_none():
    o = _obs([_btn(1, "Leave"), _btn(2, "End meeting for all")], title="Webex", where="Webex")
    assert commits.session_of(o) == "meeting"
    assert tiers.check(_click(1), o, build(SEND_LINK)).card_text == "Leave the meeting in Webex?"
    sharing = _obs([_btn(1, "Leave"), _btn(2, "Stop sharing")], title="Webex", where="Webex")
    assert commits.live_session(sharing) and commits.session_of(sharing) == "call"  # a session with no noun, as before


def test_a_live_streams_card_has_its_whole_name():
    assert commits.card_line(END, "End", "Studio", "live stream") == "End the live stream in Studio?"
    assert commits.card_line(END, "End live stream", "Studio") == "End the live stream in Studio?"


def test_a_screen_that_is_no_session_has_no_noun():
    o = _obs([_btn(1, "Leave"), _btn(2, "Cancel")], title="Leave site?", where="https://forms.example.com/apply")
    assert commits.session_of(o) == "" and not commits.live_session(o)
