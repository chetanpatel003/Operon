"""Chetan, 27 Dec 2026: no wait before a harmless click; the 0.6 s ring still comes before one that sends, submits,
orders, pays or deletes, and before one nobody can judge. The ring is drawn either way. What those 0.6 s used to catch by
luck has its own check: a second press right after one whose effect isn't known, and the user stopping or taking over."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_t1 import allow


class Host(RecHost):
    """`show` rings and waits; `ring` only rings. `on`: called at each, as the user's Esc would come."""

    def __init__(self, on=None, **kw):
        super().__init__(**kw)
        self.order, self.on = [], on or (lambda: None)

    async def confirm(self, card):
        self.order.append("card")
        return await super().confirm(card)

    async def show(self, target):
        self.order.append("wait")
        self.on()

    def ring(self, target):
        self.order.append("ring")
        self.on()

    def unring(self):
        self.order.append("unring")


async def run(controls, replies, goal="open the plans", host=None, changed=True):
    allow(Mode.DRIVE)
    host = host or Host()
    d = FakeDriver([Screen("s", controls, title="Shop", where="https://shop.example/")])
    real, look = d.act, d.observe

    async def act(cmd):
        host.order.append("press")
        res = await real(cmd)
        return ActResult(True, changed=changed) if res.ok else res

    async def observe(*a, **k):
        host.order.append("look")
        return await look(*a, **k)
    d.act, d.observe = act, observe
    await Engine(goal=goal, driver=d, planner=ScriptedPlanner(replies), host=host, actor=DirectActor(d),
                 mode=Mode.DRIVE).run()
    return [x for x in host.order if x not in ("look", "unring")], host


def button(name, role="button"):
    return FakeControl(role, name, box=(10, 10, 80, 24))


@pytest.mark.parametrize("name,role", [("Plans", "link"), ("Open plans", "button"), ("Details", "tab")])
async def test_a_harmless_click_is_ringed_and_pressed_at_once(name, role):
    order, _ = await run([button(name, role)], ["click @1\n", 'done "x"\n'])
    assert order[:2] == ["ring", "press"] and "wait" not in order


@pytest.mark.parametrize("name,goal", [("Send", "send the message"), ("Submit", "submit the form"),
                                       ("Place order", "order it"), ("Pay now", "pay the bill"),
                                       ("Delete account", "delete my account")])
async def test_a_press_that_cant_be_taken_back_keeps_the_wait_after_its_card(name, goal):
    order, _ = await run([button(name)], ["click @1\n", 'done "x"\n'], goal=goal)
    assert order[:3] == ["card", "wait", "press"]


async def test_a_control_with_no_name_keeps_the_wait():
    order, _ = await run([button("")], ["click @1\n", 'done "x"\n'])
    assert "press" not in order or order[:2] == ["wait", "press"]


async def test_typing_keeps_the_ring_it_had():
    order, _ = await run([button("Search", "textbox")], ['type @1 "plans"\n', 'done "x"\n'], goal='type "plans"')
    assert order[:2] == ["wait", "press"]


async def test_a_second_press_in_a_reply_goes_at_once_after_one_that_showed():
    order, _ = await run([button("Plans"), button("Details")], ["click @1\nclick @2\n", 'done "x"\n'])
    assert order == ["ring", "press"] * 2


async def test_after_a_press_nobody_saw_the_effect_of_the_screen_is_read_first():
    """The engine's own check (watch.py), not the wait: the reply's next press isn't made on a page that may be going."""
    order, host = await run([button("Plans"), button("Details")], ["click @1\nclick @2\n", 'done "x"\n'], changed=None)
    assert order == ["ring", "press"] and host.order[host.order.index("press") + 1:].count("look") > 1


async def test_after_typing_nobody_saw_land_a_harmless_click_waits():
    order, _ = await run([button("Search", "textbox"), button("Plans")], ['type @1 "plans"\nclick @2\n', 'done "x"\n'],
                         goal='type "plans" and open the plans', changed=None)
    assert order == ["wait", "press"] * 2


@pytest.mark.parametrize("rule,waits", [("no_card:not_a_commit", False), ("fast:navigation", False), ("risk_low", False),
                                        ("no_card:risk", True), ("no_card:check_failed", True)])
async def test_a_step_a_check_wanted_to_ask_about_waits(monkeypatch, rule, waits):
    from backend.companion.engine import safety

    async def assess(self, *a, **k):
        return safety.Verdict(safety.ALLOW, rule)
    monkeypatch.setattr(safety.Safety, "assess", assess)
    order, _ = await run([button("Plans")], ["click @1\n", 'done "x"\n'])
    assert order[:2] == ["wait" if waits else "ring", "press"]


@pytest.mark.parametrize("name,goal,waited", [("Plans", "open the plans", False), ("Send", "send the message", True)])
async def test_the_click_record_says_whether_it_waited(monkeypatch, name, goal, waited):
    from backend.companion.engine import click_record

    events: list = []
    monkeypatch.setattr(click_record, "codes", lambda got, window: {"task": True})
    monkeypatch.setattr(click_record, "landed", lambda told: "task")
    monkeypatch.setattr(click_record.ClickRecord, "start", lambda self: self)
    monkeypatch.setattr(click_record.ClickRecord, "_take", lambda self: {"posted": True})
    init = click_record.ClickRecord.__init__
    monkeypatch.setattr(click_record.ClickRecord, "__init__",
                        lambda self, window, event: init(self, window, lambda e, **f: events.append((e, f))))
    await run([button(name)], ["click @1\n", 'done "x"\n'], goal=goal)
    assert events[:1] == [("sent", {"task": True, "waited": waited})]


async def test_the_ring_is_gone_before_the_next_look():
    _, host = await run([button("Plans")], ["click @1\n", 'done "x"\n'])
    after = host.order[host.order.index("press") + 1:]
    assert "look" in after and after.index("unring") < after.index("look")


@pytest.mark.parametrize("how", ["escape twice", "takeover"])
async def test_a_stop_as_the_ring_is_drawn_means_no_press(how):
    allow(Mode.DRIVE)
    box: list = []

    def user():
        e = box[0]
        if how == "takeover":
            e.user_input("click")
        else:
            e.escape(at=1.0)
            e.escape(at=1.3)
    host, d = Host(on=user), FakeDriver([Screen("s", [button("Plans")], title="Shop", where="https://shop.example/")])
    actor = DirectActor(d)
    e = Engine(goal="open the plans", driver=d, planner=ScriptedPlanner(["click @1\n"]), host=host, actor=actor,
               mode=Mode.DRIVE)
    box.append(e)
    res = await e.run()
    assert res.outcome == "stopped" and actor.calls == [] and "ring" in host.order


def _driver(monkeypatch, sent, during):
    """The desktop driver's own click, with its pointer and Accessibility faked. `during`: what the user does while the
    driver makes its last checks."""
    from backend.companion import platform
    from backend.companion.autopilot.desktop.driver import DesktopDriver
    from backend.companion.autopilot.desktop.signals import Signals

    d, at = object.__new__(DesktopDriver), [5.0, 5.0]
    d.signals = Signals(lambda: tuple(at))
    d.signals._ref = (5.0, 5.0)
    d.scope, d.weighty, d._hit, d._again, d.at_point = type("S", (), {"window": {"pid": 7}})(), False, None, None, ""

    class P:
        def input(self, kind, **a):
            sent.append(a.get("what", kind))
            return True

        def hold_at(self, x, y):
            return None
    monkeypatch.setattr(platform, "get", lambda: P())

    async def reach(*a):
        during(d, at)
        return a[1], a[2]
    monkeypatch.setattr(d, "_reach", reach, raising=False)
    monkeypatch.setattr(d, "_is_gone", lambda *a: False, raising=False)
    return d, at


def _done(ok, changed=None, reason=""):
    return ActResult(ok, changed=changed, reason=reason)


@pytest.mark.parametrize("during,reason", [(lambda d, at: d.signals.stop(), "stopped"),
                                           (lambda d, at: d.signals.on_event({"kind": "key_pressed"}), "paused"),
                                           (lambda d, at: d.signals.on_event({"kind": "click", "x": 900, "y": 900}),
                                            "paused")], ids=["stop", "a key", "a click"])
async def test_the_user_during_the_last_checks_means_no_press(monkeypatch, during, reason):
    sent: list = []
    d, _ = _driver(monkeypatch, sent, during)
    res = await d._sure_click(_done, 100, 100)()
    assert not res.ok and res.reason == reason and "click" not in sent


async def test_a_mouse_moved_since_the_last_poll_means_no_press(monkeypatch):
    sent: list = []
    d, at = _driver(monkeypatch, sent, lambda d, at: None)
    at[:] = [400.0, 300.0]  # between two of the watch's 0.25 s polls
    res = await d._sure_click(_done, 100, 100)()
    assert not res.ok and res.reason == "paused" and "click" not in sent


async def test_an_undisturbed_click_goes_once_and_oculizs_own_move_is_no_takeover(monkeypatch):
    sent: list = []
    d, _ = _driver(monkeypatch, sent, lambda d, at: at.__setitem__(slice(None), [100.0, 100.0]))  # Oculiz's own move
    assert (await d._sure_click(_done, 100, 100)()).ok and sent.count("click") == 1


async def test_only_the_waiting_ring_takes_time(monkeypatch):
    from backend.companion.engine import entry

    slept, events = [], []

    async def sleep(s):
        slept.append(s)
    monkeypatch.setattr(entry.asyncio, "sleep", sleep)
    host = next(c for c in vars(entry).values() if isinstance(c, type) and "unring" in vars(c))
    h = object.__new__(host)
    h.turn = type("T", (), {"emit": lambda self, e: events.append(e["state"])})()
    h.ring({"screen": [1, 1, 5, 5], "label": "x"})
    assert events == ["show"] and slept == []
    await h.show({"screen": [1, 1, 5, 5], "label": "x"})
    assert events == ["show", "show"] and slept == [entry.SHOW_S]
