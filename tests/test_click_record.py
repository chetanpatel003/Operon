"""The record of each click (Act and Check, step b): where the press went, who had the keyboard and when the window first
reacted, as codes and numbers only. It changes nothing Oculiz does and never holds up or breaks an action."""

from __future__ import annotations

import json
import time

import pytest

from backend.companion import platform
from backend.companion.autopilot.types import CommandKind
from backend.companion.engine import click_record
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import NoPlatform
from backend.companion.platform.shell import ShellClient
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

WINDOW = {"pid": 70, "hwnd": 7, "title": "Asha's private notes"}
RAW = {"route": "click", "own": 99, "down": [70, 7], "up": [70, 7], "keys_before": False, "keys_after": False,
       "front_before": 70, "front_after": 70, "through": True, "own_click_ms": 2300, "hush_ms": 84,
       "through_before": False, "hushed_already": True}


@pytest.mark.parametrize("change,want", [
    ({}, {"down": "task", "up": "task", "keys_before": "task_app", "through": True, "own_click_ms": 2300}),
    ({}, {"hush_ms": 84, "through_before": False, "hushed_already": True}),
    ({"hush_ms": None, "through_before": None}, {"hush_ms": None, "through_before": None}),
    ({"down": [70, 8]}, {"down": "task_app", "up": "task"}),
    ({"down": [99, 5], "keys_before": True}, {"down": "oculiz", "keys_before": "oculiz", "keys_after": "task_app"}),
    ({"up": [12, 3], "front_after": 12}, {"up": "other", "keys_after": "other"}),
    ({"down": None, "up": [0, 0], "keys_before": None, "through": None, "own_click_ms": None},
     {"down": None, "up": "nobody", "keys_before": None, "through": None, "own_click_ms": None}),
])
def test_codes_say_whose_window_never_which(change, want):
    got = click_record.codes({**RAW, **change}, WINDOW)
    assert {k: got[k] for k in want} == want
    assert set(got) == {"route", "down", "up", "keys_before", "keys_after", "through", "own_click_ms", "hush_ms",
                        "through_before", "hushed_already"}


class Screen(NoPlatform):
    """`titles`: (seconds after the press, titles by window), the press being when the receipt is there."""

    def __init__(self, receipt=RAW, titles=(), ticking=False):
        self.receipt, self.titles, self.ticking, self.at, self.reads = receipt, titles, ticking, None, 0

    def press(self):
        self.at = time.monotonic()

    def click_receipt(self):
        got = dict(self.receipt, at=self.at) if self.at and self.receipt else None
        self.receipt = None if self.at else self.receipt
        return got

    def windows_of(self, pid):
        self.reads += 1
        now = {7: "Asha's private notes"}
        for after, wins in self.titles:
            if self.at and time.monotonic() - self.at >= after:
                now = wins
        return {**now, 9: str(self.reads)} if self.ticking else now


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(click_record, "EVERY_S", 0.01)
    monkeypatch.setattr(click_record, "WATCH_S", 0.3)


def record(screen, wait=0.6):
    prev, got = platform.install(screen), []
    try:
        r = click_record.ClickRecord(WINDOW, lambda name, **f: got.append((name, f))).start()
        time.sleep(0.05)
        screen.press()
        r.sent()
        time.sleep(wait)
        return dict(got)
    finally:
        r.end()
        platform.install(prev)


@pytest.mark.parametrize("titles,kind", [([(0.1, {7: "Plans"}), (0.2, {7: "Plans, all"})], "title"),
                                         ([(0.1, {7: "Asha's private notes", 8: "Save"})], "windows")])
def test_when_the_window_first_reacts_and_goes_quiet(quick, titles, kind):
    got = record(Screen(titles=titles))["reaction"]
    assert got["kind"] == kind and 80 <= got["first_ms"] <= 190 and got["before"] is False
    assert got["changes"] == len(titles) and got["quiet_ms"] >= got["first_ms"]


def test_nothing_seen_and_what_was_moving_before(quick):
    still = record(Screen())["reaction"]
    assert still["changes"] == 0 and "first_ms" not in still and still["before"] is False
    assert record(Screen(ticking=True))["reaction"]["before"] is True


def test_no_names_titles_or_places_reach_the_trace(quick):
    text = json.dumps(record(Screen(titles=[(0.05, {7: "Ravi's payslip"})])))
    assert "Asha" not in text and "Ravi" not in text and "70" not in text.replace('"own_click_ms": 2300', "").split("ms")[0]


def test_no_click_no_record(quick):
    assert record(Screen(receipt=None)) == {}


async def test_the_engine_records_a_click_and_says_when_a_look_is_the_same(quick):
    allow(Mode.DRIVE)
    d = mail_driver()
    screen, prev = Screen(), None
    ref = next(c.ref for c, _ in d._visible() if c.role == "button")

    class Actor(DirectActor):
        async def __call__(self, cmd, ctl, obs, confirmed):
            if cmd.kind == CommandKind.CLICK:
                screen.press()
            return await super().__call__(cmd, ctl, obs, confirmed)
    d.scope = type("S", (), {"window": WINDOW})()
    prev = platform.install(screen)
    try:
        e = Engine(goal="open it", driver=d, planner=ScriptedPlanner([f"click @{ref}\n", 'done "Ok."\n']),
                   host=RecHost(), actor=Actor(d), mode=Mode.DRIVE)
        await e.run()
    finally:
        platform.install(prev)
    ev = e.trace.records
    assert [r["down"] for r in ev if r["event"] == "sent"] == ["task"]
    looks = [r for r in ev if r["event"] == "look"]
    assert "same" not in looks[0] and isinstance(looks[1]["same"], bool)


async def test_a_record_that_breaks_never_breaks_the_click(monkeypatch):
    class Broken(NoPlatform):
        def click_receipt(self):
            raise RuntimeError("no")

        def windows_of(self, pid):
            raise RuntimeError("no")
    allow(Mode.DRIVE)
    d = mail_driver()
    ref = next(c.ref for c, _ in d._visible() if c.role == "button")
    prev = platform.install(Broken())
    try:
        e = Engine(goal="open it", driver=d, planner=ScriptedPlanner([f"click @{ref}\n", 'done "Ok."\n']),
                   host=RecHost(), actor=DirectActor(d), mode=Mode.DRIVE)
        res = await e.run()
    finally:
        platform.install(prev)
    assert res.outcome == "done" and not [r for r in e.trace.records if r["event"] in ("sent", "reaction")]


@pytest.mark.parametrize("kind,args,kept", [
    ("click", {"x": 1, "y": 2}, True), ("pointer", {"what": "click", "x": 1, "y": 2, "pid": 70}, True),
    ("pointer", {"what": "move", "x": 1, "y": 2, "pid": 70}, False), ("key", {"key": "tab"}, False)])
def test_the_shells_receipt_is_kept_once_and_only_for_a_click(monkeypatch, kind, args, kept):
    s = ShellClient("nowhere", "t")
    monkeypatch.setattr(s, "request", lambda op, **a: {"ok": True, "click": dict(RAW)})
    assert s.input(kind, **args) is True
    got = s.click_receipt()
    assert bool(got) is kept and s.click_receipt() is None
    if kept:
        assert got["down"] == [70, 7] and time.monotonic() - got["at"] < 1


def test_an_older_shell_sends_none_and_the_click_is_as_before(monkeypatch):
    s = ShellClient("nowhere", "t")
    monkeypatch.setattr(s, "request", lambda op, **a: {"ok": True})
    assert s.input("click", x=1, y=2) is True and s.click_receipt() is None
