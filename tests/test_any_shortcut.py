"""Bug 106 (Chetan, 25 Dec 2026: "why we list them, shouldn't it press anything the planner asks?"). After closing his
tabs Oculiz was asked to reopen them: the planner wrote key "cmd+shift+t" three times, a list of allowed shortcuts
didn't have it, and the task ended with "The AI's plan didn't make sense". Any real shortcut is pressed now. Force quit,
log out and lock never are, and one Oculiz has no rule for asks first when it may send, submit, pay or end a call.
Scripted planner and fakes only."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.companion.autopilot import errors, keys, tiers
from backend.companion.autopilot.scope import TaskScope
from backend.companion.autopilot.types import KEY_COMBOS, Command, CommandKind, Lane, Observation, Tier
from backend.companion.engine import quick
from backend.companion.engine.loop import DONE, FAILED, OWN_KEY_LINE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import NotAttempted, is_combo
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

CASES = [row.split(" ", 1) for row in (Path(__file__).parent / "fixtures" / "shortcuts.txt").read_text("utf-8").splitlines()]
END = 'done "ok"\n'


async def run(replies, answer=False, confirm=False, mode=Mode.DRIVE, q=True, delay=0.0):
    """(the engine, its result, the keys pressed, how many times the shortcut question was asked)"""
    allow(mode)
    d, host = mail_driver(), RecHost(confirm=confirm)
    s = quick.ScriptedQuick({quick.SHORTCUT: answer, quick.STEP_DONE: True, quick.DO_IT: False, quick.RISK: 0.0}, delay)
    e = Engine(goal="reopen the rest", driver=d, planner=ScriptedPlanner(replies), host=host, actor=DirectActor(d),
               mode=mode, quick=s if q else None)
    res = await e.run()
    return e, res, [c[0].key for c in e.actor.calls], [t for k, t in s.asked if k == quick.SHORTCUT]


# -- the rule -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("want, name", CASES)
def test_the_rule_the_backend_and_the_shell_share(want, name):
    assert is_combo(name) is (want == "yes")


@pytest.mark.parametrize("written, name", [
    ("Shift+Command+T", "cmd+shift+t"), ("ctrl+shift+t", "cmd+shift+t"), ("⌘+⇧+t", ""), ("cmd+return", "cmd+enter"),
    ("cmd+option+i", "cmd+alt+i"), ("cmd+backspace", "cmd+delete"), ("cmd+shift+ArrowLeft", "cmd+shift+left"),
    ("F5", "f5"), ("?", "shift+/"), ("cmd+comma", "cmd+,"), ("alt+F4", "cmd+q")])
def test_one_name_however_it_is_written(written, name):
    assert keys.canonical(written) == name


@pytest.mark.parametrize("written", ["Cmd+Option+Esc", "option+command+shift+escape", "Control+Cmd+Q", "Shift+Cmd+Q",
                                     "cmd+opt+shift+q", "Ctrl+Alt+Del", "ctrl + alt + delete"])
def test_the_users_own_keys_are_refused_however_they_are_written(written):
    assert keys.canonical(written) == "" and keys.shell_name(written) is None


def test_every_known_combination_needs_no_question_and_the_shell_takes_it():
    assert not [c for c in KEY_COMBOS if keys.unfamiliar(c) or keys.canonical(c) != c or keys.shell_name(c) != c]
    assert not [c for c in ("cmd+alt+left", "ctrl+pagedown", "cmd+tab", "shift+a", "/", "Enter") if keys.unfamiliar(c)]


def test_the_backend_sends_no_shell_a_key_it_may_not_press(monkeypatch):
    from backend.companion.platform.shell import ShellClient

    sent = []
    s = ShellClient.__new__(ShellClient)
    monkeypatch.setattr(s, "request", lambda op, **kw: sent.append(kw["key"]) or {"ok": True})
    for want, name in CASES:
        if want == "yes":
            assert s.input("browser", what="key", key=name, pid=7)
        elif name != "t":
            with pytest.raises(NotAttempted):
                s.input("browser", what="key", key=name, pid=7)
    assert sent == [n for w, n in CASES if w == "yes"]


# -- the engine -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line", ['key "cmd+shift+t"', 'key "ctrl+shift+t"', 'key "Cmd+Shift+T"'])
async def test_closed_tabs_are_reopened_with_no_card_and_no_question(line):
    e, res, pressed, asked = await run([f"{line}\n{line}\n", END])
    assert pressed == ["cmd+shift+t"] * 2 and e.host.cards == [] and asked == [] and res.outcome == DONE


@pytest.mark.parametrize("key", ["cmd+alt+i", "cmd+shift+k", "f5", "cmd+/", "cmd+ctrl+f"])
async def test_a_shortcut_that_sends_nothing_is_pressed_with_no_card(key):
    e, res, pressed, asked = await run([f'key "{key}"\n', END])
    assert pressed == [key] and e.host.cards == [] and len(asked) == 1 and f"KEY: {key}" in asked[0]


@pytest.mark.parametrize("answer", [True, None, "no", RuntimeError("busy")])
@pytest.mark.parametrize("confirm", [True, False])
async def test_one_that_may_send_or_cant_be_told_asks(answer, confirm):
    e, res, pressed, asked = await run(['key "cmd+shift+d"\n', END], answer=answer, confirm=confirm)
    assert len(e.host.cards) == 1 and "Press cmd+shift+d in" in e.host.cards[0]
    assert pressed == (["cmd+shift+d"] if confirm else [])


async def test_with_no_decision_call_it_asks():
    e, _r, pressed, _a = await run(['key "cmd+shift+d"\n', END], q=False)
    assert len(e.host.cards) == 1 and pressed == []


async def test_the_same_shortcut_is_judged_once():
    _e, _r, pressed, asked = await run(['key "cmd+alt+i"\n', 'key "cmd+alt+i"\n', END])
    assert pressed == ["cmd+alt+i"] * 2 and len(asked) == 1


async def test_a_dry_run_presses_nothing_and_asks_no_model():
    _e, _r, pressed, asked = await run(['key "cmd+alt+i"\n', END], mode=Mode.DRY_RUN)
    assert pressed == [] and asked == []


@pytest.mark.parametrize("key", ["cmd+alt+escape", "ctrl+cmd+q", "cmd+shift+q"])
async def test_the_users_own_keys_are_never_pressed_and_the_reason_is_told(key):
    e, res, pressed, _a = await run([f'key "{key}"\n'] * 3, confirm=True)
    assert pressed == [] and res.outcome == FAILED and res.line == OWN_KEY_LINE
    assert "only the user presses that one" in e.planner.requests[1].history


async def test_a_plan_that_really_made_no_sense_still_says_so():
    _e, res, _p, _a = await run(['key "banana"\n'] * 3)
    assert res.outcome == FAILED and "didn't make sense" in res.line


# -- the drivers' rules and the older Autopilot ------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["cmd+shift+t", "cmd+alt+i", "cmd+enter", "f5", "shift+a", "/"])
def test_nothing_is_pressed_while_a_secure_box_has_the_keyboard(key):
    async def secure():
        return keys.SECURE

    async def yes(_t):
        return True
    assert asyncio.run(keys.check(key, "Notes", secure, yes)) == errors.SECURE_FIELD


@pytest.mark.parametrize("key", ["/", "shift+/", "shift+a", "."])
def test_a_key_that_types_never_goes_into_a_text_box(key):
    async def text():
        return keys.TEXT

    async def yes(_t):
        return True
    assert asyncio.run(keys.check(key, "Notes", text, yes)) == errors.NOT_SUPPORTED


@pytest.mark.parametrize("key, tier", [("cmd+alt+i", Tier.ASK), ("f5", Tier.ASK), ("cmd+shift+t", Tier.READ)])
def test_the_older_autopilot_asks_for_one_it_has_no_rule_for(key, tier):
    obs = Observation(lane=Lane.DESKTOP, controls=(), where="Notes")
    assert tiers.check(Command(CommandKind.KEY, key=key), obs, TaskScope("do it")).tier == tier
