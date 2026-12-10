"""UIX-A: the desktop driver (UIX-D) clicks, types, selects and presses keys through escalate.run_step, which calls act()
with the kinds click and set_value. In the autopilot profile those pass the gate; anything else is refused."""

from __future__ import annotations

import asyncio

import pytest
from test_escalate_ways import DARK, EMAIL, Turn, World

from backend.companion import act, escalate, platform, profiles, session
from backend.companion.platform import fingerprint

COMBO = {"kind": "combobox", "name": "Class", "rect": [100, 400, 200, 24], "enabled": True, "path": ["window", "form"]}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))


def drive(world, kind="click", value=None, profile="autopilot"):
    prev = platform.install(world.p)
    try:
        turn = Turn(session.prepare(None, (50, 50), False))
        turn.profile = profile
        out = asyncio.run(escalate.run_step(turn, session.HOST, fingerprint.fingerprint(world.target), kind,
                                            label=world.target["name"], value=value, user_asked=True, profile=profile))
    finally:
        platform.install(prev)
    return out, turn


def test_run_step_invokes_only_click_and_set_value():
    import inspect
    src = inspect.getsource(escalate.run_step)
    assert "act_mod.Action(kind," in src
    assert {"click", "set_value"} <= profiles.tools_of("autopilot")


def test_a_click_by_accessibility_press_in_the_autopilot_profile():
    out, turn = drive(World(DARK, works={"press"}))
    assert out.result == "done" and out.attempts[0].way == "press"
    assert not [s for s in turn.steps("click") if str(s["result"]).startswith("refused")]


def test_a_type_in_the_autopilot_profile():
    w = World(EMAIL, works={"set_value"})
    out, turn = drive(w, "set_value", "a@example.com")
    assert out.status != "refused" and out.result in ("done", "failed", "unsure")
    assert w.p.performed and w.p.performed[0]["action"] == "set_value"  # it reached the platform: the gate let it


def test_a_select_in_the_autopilot_profile():
    w = World(COMBO, works={"set_value"})
    out, turn = drive(w, "set_value", "Business")
    assert out.status != "refused" and w.p.performed and w.p.performed[0]["action"] == "set_value"


def test_a_key_press_way_in_the_autopilot_profile():
    w = World(DARK, works={"key"}, supports=("focus",))
    w.focus_lands_on = DARK
    w.p.on_action = lambda kind, el, v: (w.on(kind, el, v) if kind != "click" else None)
    out, turn = drive(w)
    assert out.result == "done" and out.attempts[-1].way == "keyboard"
    assert [i for i in w.p.inputs if i["kind"] == "key"] == [{"kind": "key", "key": "space"}]


def test_the_same_steps_are_refused_in_a_profile_without_those_tools():
    out, turn = drive(World(EMAIL, works={"set_value"}), "set_value", "x", profile="look")
    assert out.status == "refused"


@pytest.mark.parametrize("kind", ["copy", "handoff", "move", "rename", "trash", "write_text", "empty_trash", "list",
                                  "term_read", "term_make", "term_ask", "setting", "files_undo"])  # (names no tool has are refused by the gate: test_uix_profile_tools)
def test_anything_else_is_refused_in_the_autopilot_profile(kind):
    turn = Turn(session.prepare(None, (50, 50), False))
    turn.profile = "autopilot"
    res = asyncio.run(act.act(turn, session.HOST, act.Action(kind, {}), profile="autopilot"))
    assert res.status == "refused" and res.detail["profile"] == "autopilot"


def test_the_profile_still_has_no_terminal_file_or_shell_like_tool():
    t = profiles.tools_of("autopilot")
    assert not t & (set(act.FILE_KINDS) | set(act.TERM_KINDS) | {"setting", "files_undo", "handoff", "copy"})
