"""P6 Settings and power: device settings with undo, tier-3 power actions with a 10-second countdown, the
default browser, and what Oculiz won't do. T13: no test can reach a real power action."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import files_terminal_harness as H
from backend.companion import act, intent, router_rules
from backend.companion.platform import apps, power, proc, recipes
from backend.companion.platform.files import FilesError
from backend.companion.terminal import parse, switches, words
from backend.companion.terminal.command import ASK_FIRST, CHANGE

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parent.parent
HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
REAL = (power._do, power._lock, power._open_apps)  # taken before any fake
DIALECTS = ("bash", "powershell")


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


TABLE = [
    ("oculiz setting brightness 70", "device_setting", CHANGE), ("oculiz setting brightness up", "device_setting", CHANGE),
    ("oculiz setting bluetooth off", "device_setting", CHANGE), ("oculiz setting wifi on", "device_setting", CHANGE),
    ("oculiz setting night_shift on", "device_setting", CHANGE), ("oculiz setting wifi off", "wifi_off", ASK_FIRST),
    ("oculiz keep-awake 120", "keep_awake", CHANGE), ("oculiz power lock", "lock_screen", CHANGE),
    ("oculiz power sleep", "sleep", ASK_FIRST), ("oculiz power restart", "restart", ASK_FIRST),
    ("oculiz power shutdown", "shut_down", ASK_FIRST), ("oculiz power signout", "sign_out", ASK_FIRST),
    ('oculiz default-browser "Google Chrome"', "default_browser", ASK_FIRST),
]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("line,verb,tier", TABLE)
def test_parser_and_tiers(dialect, line, verb, tier):
    (c,) = commands(line, dialect)
    assert (c.status, c.verb, c.tier) == ("ok", verb, tier), c.reason
    assert switches.pack_of(c.verb) == "P6"


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("line", [
    "oculiz power shutdown 10", "oculiz power restart --force", "oculiz power hibernate", "oculiz keep-awake forever",
    "oculiz keep-awake 100000", "oculiz setting brightness 300", "oculiz setting firewall off",
    "oculiz setting users add bob",
])
def test_things_that_are_not_supported_never_become_a_change(dialect, line):
    r = commands(line, dialect)
    assert not r or all(c.status != "ok" or c.verb == "setting" for c in r), r


@pytest.mark.parametrize("dialect,line", [
    ("bash", "shutdown -h now"), ("bash", "sudo shutdown -r now"), ("bash", "pmset sleepnow"),
    ("powershell", "Restart-Computer -Force"), ("powershell", "Stop-Computer"), ("powershell", "shutdown /s /t 0"),
])
def test_typed_power_commands_stay_never_run(dialect, line):
    (c,) = commands(line, dialect)
    assert c.status != "ok"


@pytest.fixture
def fakes(monkeypatch):
    """The recorders: power actions, the lock, the open apps and the settings."""
    done: list = []
    runner = recipes.FakeRunner()
    prev = recipes.install(runner)
    monkeypatch.setattr(power, "_do", lambda action, os_name: done.append(action))
    monkeypatch.setattr(power, "_lock", lambda os_name: done.append("lock"))
    monkeypatch.setattr(power, "_open_apps", lambda os_name: ["Safari", "Pages"])
    monkeypatch.setattr(act, "COUNTDOWN_TICK_S", 0.01)
    yield done, runner
    recipes.install(prev)


def turn(monkeypatch, text, line, dialect="bash", answers=(), setup=None, **extra):
    # The harness puts its own pretend computer in; this test's recorders go back over it.
    mine = {name: getattr(power, name) for name in ("_do", "_lock", "_open_apps")}
    runner, extra_setup = recipes._runner, setup

    def setup(mp_):
        for name, fn in mine.items():
            mp_.setattr(power, name, fn)
        mp_.setattr(recipes, "_runner", runner)
        if extra_setup:
            extra_setup(mp_)

    with monkeypatch.context() as mp:
        return H.run_one({"id": "p6", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                          "answers": list(answers), **extra}, dialect, mp, setup=setup)


def confirms(r):
    return [e for e in r.events if e.get("type") == "confirm"]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text,line,said,name,value", [
    ("make the screen brighter", "oculiz setting brightness up", "Brightness set to 65%.", "brightness", "65"),
    ("turn off bluetooth", "oculiz setting bluetooth off", "Bluetooth is off.", "bluetooth", "off"),
    ("keep my mac awake for 2 hours", "oculiz keep-awake 120", "Keeping your computer awake for 2 hours.",
     "keep_awake", "120"),
    ("turn on night shift", "oculiz setting night_shift on", None, "night_shift", "on"),
])
def test_a_named_setting_changes_without_a_card(monkeypatch, fakes, dialect, text, line, said, name, value):
    _done, runner = fakes
    r = turn(monkeypatch, text, line, dialect)
    assert r.profile == "files" and not confirms(r), r.said
    assert runner.values[name] == value
    if said is None:
        said = "Night light is on." if dialect == "powershell" else "Night Shift is on."
    assert said in r.said, r.said
    assert any(e.get("type") == "undo_ready" for e in r.events)


def test_lock_says_so_and_offers_no_undo(monkeypatch, fakes):
    _done, runner = fakes
    r = turn(monkeypatch, "lock my screen", "oculiz power lock")
    assert runner.values["lock_screen"] == "locked" and "Locked the screen." in r.said
    assert not any(e.get("type") == "undo_ready" for e in r.events)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_wifi_off_asks_unless_the_users_words_asked_for_it(monkeypatch, fakes, dialect):
    """Changed 19 Dec (user's rule: the words are the yes, as for a send they asked for). "turn on wifi" now runs on
    this computer with no network (engine/direct.py, scope._settings_said), so asking for Wi-Fi off is not a trap."""
    _done, runner = fakes
    # the AI's own idea (the words named Bluetooth): it asks
    r = turn(monkeypatch, "turn off bluetooth", "oculiz setting wifi off", dialect, answers=["cancel"])
    assert confirms(r)[0]["summary"] == "Turn Wi-Fi off? You'll be offline."
    assert "always" not in confirms(r)[0] and runner.values["wifi"] == "on"
    r = turn(monkeypatch, "turn off wifi", "oculiz setting wifi off", dialect)

    assert not confirms(r) and runner.values["wifi"] == "off"
    assert "Say \"turn on Wi-Fi\" to reconnect" in r.said


def test_the_undo_record_puts_bluetooth_back(monkeypatch, fakes):
    from backend.companion import tasks

    pushed: list = []
    monkeypatch.setattr(tasks.Store, "push_undo",
                        lambda self, u: pushed.append(u))
    turn(monkeypatch, "turn off bluetooth", "oculiz setting bluetooth off")
    assert [(u.kind, u.args) for u in pushed] == [("setting", {"name": "bluetooth", "value": "on"})]
    recipes.restore("bluetooth", pushed[0].args["value"])
    assert fakes[1].values["bluetooth"] == "on"


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text,line,action,card,after", [
    ("restart my computer", "oculiz power restart", "restart", "Restart your computer?", "Restarting your computer now."),
    ("shut down my computer", "oculiz power shutdown", "shut_down", "Shut down your computer?", "Shutting down now."),
    ("put my computer to sleep", "oculiz power sleep", "sleep", "Put your computer to sleep?",
     "Putting your computer to sleep now."),
    ("sign out", "oculiz power signout", "sign_out", "Sign out?", "Signing you out now."),
])
def test_power_asks_counts_down_then_acts_once(monkeypatch, fakes, dialect, text, line, action, card, after):
    done, _ = fakes
    r = turn(monkeypatch, text, line, dialect, answers=["confirm"])
    assert confirms(r)[0]["summary"] == f"{card} Unsaved work in open apps may be lost. Open: Pages, Safari."
    ticks = [e for e in r.events if e.get("type") == "progress"]
    assert [e["n"] for e in ticks] == [1] * 10 and all(e["stop_label"] == "Cancel" for e in ticks)
    assert ticks[0]["title"].endswith("in 10 seconds") and ticks[-1]["title"].endswith("in 1 second")
    assert done == [action] and after in r.said


def test_cancel_on_the_card_does_nothing(monkeypatch, fakes):
    done, _ = fakes
    r = turn(monkeypatch, "restart my computer", "oculiz power restart", answers=["cancel"])
    assert done == [] and not any(e.get("type") == "progress" for e in r.events)


def test_no_answer_does_nothing(monkeypatch, fakes):
    done, _ = fakes
    turn(monkeypatch, "restart my computer", "oculiz power restart", answers=[])
    assert done == []


def test_cancel_during_the_countdown_does_nothing(monkeypatch, fakes):
    done, _ = fakes

    def press_cancel(mp):
        from backend.companion import session

        real = asyncio.sleep
        ticks = []

        async def sleep(s, *a):
            if s == act.COUNTDOWN_TICK_S:
                ticks.append(1)
                if len(ticks) == 3:
                    session.STATE.stop()
            return await real(s, *a)

        mp.setattr(act.asyncio, "sleep", sleep)

    r = turn(monkeypatch, "restart my computer", "oculiz power restart", answers=["confirm"], setup=press_cancel)
    assert done == [] and "nothing happened" in r.said, r.said


async def test_a_countdown_whose_backend_goes_away_does_nothing(monkeypatch):
    """A restart of the backend (or a closed overlay) cancels the turn's task: nothing was saved to resume."""
    done: list = []
    monkeypatch.setattr(power, "_do", lambda a, o: done.append(a))
    monkeypatch.setattr(act, "COUNTDOWN_TICK_S", 0.05)

    class Turn:
        cancel = __import__("threading").Event()

        def emit(self, ev):
            pass

    t = asyncio.ensure_future(act._countdown(Turn(), "restart"))
    await asyncio.sleep(0.12)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert done == []


@pytest.mark.parametrize("text", ["shut down in 10 minutes", "restart my mac at 5pm", "sleep after 1 hour"])
def test_a_delay_is_not_supported_and_says_so(monkeypatch, fakes, text):
    done, _ = fakes
    line = "oculiz power shutdown" if "shut" in text else "oculiz power restart" if "restart" in text \
        else "oculiz power sleep"
    r = turn(monkeypatch, text, line, answers=["confirm"])
    assert done == [] and not confirms(r) and "can't schedule" in r.said, r.said


@pytest.mark.parametrize("line", ["oculiz setting do_not_disturb on", "oculiz setting firewall off"])
def test_what_needs_more_than_oculiz_has_is_explained(monkeypatch, fakes, line):
    r = turn(monkeypatch, "turn on do not disturb", line)
    assert "can't" in r.said or "administrator" in r.said, r.said


def test_default_browser_asks(monkeypatch, fakes):
    asked: list = []

    def finder(mp):
        mp.setattr(apps, "_mac_apps", lambda: {"googlechrome": "/Applications/Google Chrome.app"})
        mp.setattr(apps, "_ls_set_scheme", lambda scheme, bid: asked.append((scheme, bid)) or True)

    r = turn(monkeypatch, "make chrome my default browser", 'oculiz default-browser "Google Chrome"',
             answers=["confirm"], setup=finder)
    assert confirms(r)[0]["summary"] == "Make Google Chrome your default browser?"
    assert [s for s, _ in asked] == ["http", "https"] and "confirm" in r.said


def test_the_pack_switch(monkeypatch, fakes):
    done, _ = fakes
    r = turn(monkeypatch, "restart my computer", "oculiz power restart", answers=["confirm"], packs_off=["P6"])
    assert switches.OFF_LINE in r.said and done == []


@pytest.mark.parametrize("text", [
    "make the screen brighter", "turn off bluetooth", "turn off wifi", "keep my mac awake for 2 hours",
    "lock my screen", "restart my computer", "shut down in 10 minutes", "make chrome my default browser",
    "turn on do not disturb", "wifi band karo", "bluetooth chalu karo",
])
def test_these_route_to_files(text):
    assert words.kind(text) == "do" or intent.files_request(text), text


@pytest.mark.parametrize("text", ["how do I turn off bluetooth", "walk me through restarting my computer",
                                  "what does this restart button do", "sign out of gmail"])
def test_these_do_not(text):
    assert words.kind(text) == "" and not intent.files_request(text), text


# -- T13 -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("action", power.ACTIONS)
def test_the_real_power_actions_refuse_inside_a_test_run(monkeypatch, action):
    ran: list = []
    monkeypatch.setattr(proc, "run", lambda *a, **k: ran.append(a))
    monkeypatch.setattr(recipes, "_osa", lambda *a, **k: ran.append(a))
    for os_name in ("mac", "win"):
        with pytest.raises(FilesError, match="test"):
            REAL[0](action, os_name)
    assert ran == []


def test_the_real_lock_refuses_inside_a_test_run():
    with pytest.raises(FilesError, match="test"):
        REAL[1]("mac")


# -- the real recipes, over the fake computer ------------------------------------------------------------------------
def test_mac_wifi_and_keep_awake_use_fixed_programs(computer):
    computer.out["networksetup -listallhardwareports"] = "Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: x\n"
    computer.out["networksetup -getairportpower"] = "Wi-Fi Power (en0): On\n"
    r = recipes.MacRunner()
    assert r.read("wifi") == "on"
    r.write("wifi", "off")
    assert computer.ran[-1] == ["/usr/sbin/networksetup", "-setairportpower", "en0", "off"]
    r.write("keep_awake", "120")
    assert computer.ran[-1] == ["/usr/bin/caffeinate", "-d", "-t", "7200"]
    assert r.read("keep_awake") == "120"
    r.write("keep_awake", "0")
    assert computer.handles[-1].ended and r.read("keep_awake") == "0"


# -- frontend --------------------------------------------------------------------------------------------------------
def test_the_countdown_card_has_only_cancel_and_no_key_confirms():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "label: ev.stop_label" in js
